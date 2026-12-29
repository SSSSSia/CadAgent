"""Panel actions for the active object's parameters and legacy Python replay."""
from __future__ import annotations

from html import escape
import json

from ui.strings import t


def feature_error_message(error) -> str:
    """Show the same diagnostic in a draft, a saved model and a rejected edit."""
    info = getattr(error, "diagnostic", {})
    path = info.get("path", "")
    if info.get("code") == "invalid_profile":
        if info.get("operation") == "revolve":
            return t("feature_revolve_profile", path=path, detail=error)
        return t("feature_invalid_profile", path=path, detail=error)
    if info.get("code") == "invalid_value" and info.get("operation") == "revolve" and path.endswith(".angle"):
        return t("feature_invalid_angle", path=path)
    if info.get("code") == "invalid_value" and info.get("operation") == "extrude" and path.endswith(".distance"):
        return t("feature_invalid_distance", path=path)
    if info.get("code") in ("missing_reference", "ambiguous_reference"):
        return t("feature_" + info["code"], path=path, detail=error)
    return str(error)


def sync_model_history(session):
    """Keep Python parameters separate from the feature plans in code history."""
    from agent.tools import get_code_history, get_param_store, get_persistent_vars
    session.parameters = get_param_store()
    session.code_history = get_code_history()
    session.persistent_vars = get_persistent_vars()


def _active_target():
    """Never substitute an old session target or a different model tab."""
    import FreeCAD
    import FreeCADGui

    doc = FreeCAD.ActiveDocument
    gui = FreeCADGui.activeDocument()
    if not doc or not gui:
        raise ValueError(t("local_no_document"))
    if (doc.Name, doc.Uid) != (gui.Document.Name, gui.Document.Uid):
        raise ValueError(t("local_target_changed"))
    return doc.Name, doc.Uid


class _PanelParamsMixin:
    _journal = None  # Available when hosted by the workbench activity page.

    def _recheck_manual_edit(self, state):
        """Compare the published result to prior requirements without reviving them."""
        from agent.feature_model import reassess_change
        previous = self._session.design_state
        try:
            report = reassess_change(state, previous)
        except Exception:
            # The geometry was already committed. Its history must still advance.
            report = None
        if report and report.get("rows"):
            self._append_design_report(dict(report, _caption=t("feature_recheck_report")))
        elif previous.get("constraints"):
            self._append_system_msg(t("feature_recheck_failed"))

    def _save_manual_edit(self):
        """Save actual tool history, including edits made before the first chat turn."""
        from ui.panel_document import document_context
        sync_model_history(self._session)
        self._session.update_document_state(document_context())
        if not self._store.save(self._session):
            self._append_system_msg(t("feature_save_failed"))
        else:
            self._refresh_session_list()

    def _on_undo(self):
        """Use the tool's undo path so its replay history follows the document."""
        from agent.tools import dispatch_tool
        from core.snapshot import has_snapshot, snapshot_count
        from ui.panel_document import design_target_is_open

        if self._live_threads() or self._turn_active:
            self._append_system_msg(t("cannot_undo_running"))
            return
        if not has_snapshot():
            self._append_system_msg(t("nothing_to_undo"))
            self._update_undo_button_state()
            return

        if self._journal is not None:
            self._begin_activity("local")
        state = self._session.design_state
        tracked = design_target_is_open(state)
        result = dispatch_tool("undo_last", "{}")
        failed = not result.startswith("SUCCESS")
        self._append_tool_msg(
            self._loop.iteration if self._loop else 0, "undo_last (user)", "", result, failed,
        )
        if failed:
            self._append_system_msg(t("undo_failed", detail=result))
        else:
            if tracked and not design_target_is_open(state):
                self._session.design_state = {}
            self._review_receipt = None
            self._append_system_msg(t("undo_ok", count=snapshot_count()))
            self._save_manual_edit()
            self._update_params_label()
        self._update_undo_button_state()
        if self._journal is not None:
            self._after_local("undo_last (user)")

    def _update_params_label(self):
        from agent.document_edit import active_kind
        from agent.tools import format_params_label, get_feature_editor_state, get_param_store
        if active_kind():
            self.params_label.setVisible(False)
            return
        try:
            state = get_feature_editor_state()
        except (ValueError, ReferenceError, RuntimeError, RecursionError):
            # An ambiguous model must never show parameters from an unrelated session.
            self.params_label.setVisible(False)
            return
        if state is None:
            text = format_params_label(get_param_store())
            tip = t("params_label_tip")
        else:
            params = state["plan"].get("params", {})
            text = format_params_label(params)
            tip = "\n".join((t("feature_label_tip", target=state["target"]),
                             t("local_syntax"), t("local_feature_syntax")))
            if len(text) > 42:
                text = text[:41] + "…"
        text = text.removeprefix("Params: ")
        self.params_label.setToolTip(tip)
        self.params_label.setText(text)
        self.params_label.setVisible(bool(text))

    def _on_params_button(self):
        """Open Parameters without replaying Python over a feature-based model."""
        if self._live_threads() or self._turn_active:
            self._append_system_msg(t("cannot_rebuild_running"))
            return

        from agent.document_edit import active_kind
        from agent.tools import get_code_history, get_feature_editor_state, get_param_store
        from ui.params_dialog import ParamsDialog

        if kind := active_kind():
            self._append_system_msg(t(kind + "_inputs"))
            return
        try:
            state = get_feature_editor_state()
        except (ValueError, ReferenceError, RuntimeError, RecursionError) as exc:
            self._append_system_msg(t("feature_unavailable", detail=feature_error_message(exc)))
            return
        if state is None:
            dialog = ParamsDialog(self, get_param_store(), can_rebuild=bool(get_code_history()))
        else:
            dialog = ParamsDialog(self, state["plan"].get("params", {}), can_rebuild=True, feature_state=state)
            from ui.panel_document import preview_panel_features
            dialog.set_preview_provider(
                lambda changes: preview_panel_features(state, changes, self._session.design_state)
            )
        try:
            if dialog.exec() != ParamsDialog.DialogCode.Accepted:
                return
            params = dialog.result_params()
            approval = vars(dialog).get("accepted_review") if state else None
        finally:
            if state:
                dialog.clear_preview()
            dialog.deleteLater()
        if not params:
            return
        self._apply_manual_edit(state, params, approval=approval)

    def _local_command(self, text, *, keep_input=False):
        """Handle a whole offline command or leave the input to normal turn handling."""
        from agent.local_actions import local_action
        if getattr(self, "_local_running", False):
            self._append_system_msg(t("local_busy"))
            return True
        action = local_action(text)
        if action is None:
            return False
        if self._turn_active or self._live_threads():
            self._append_system_msg(t("local_busy"))
            return True
        self._reset_turn_state()
        if self._journal is not None:
            self._begin_activity("local")
        if not keep_input:
            self.text_input.clear()
            self._append_user_msg("/assembly" if action.tool == "assembly" and action.args.get("text") else text)
        title = t({"set_view": "local_view", "verify_geometry": "local_measure",
                   "apply_features": "local_command", "native": "local_native",
                   "assembly": "local_assembly"}[action.tool])
        self.token_label.setText(t("local_usage"))
        self.token_label.setToolTip(title)
        self.token_label.setStyleSheet(f"color:{self._get_colors().token_ok}; font-size:10px;")
        self._local_running = True
        error, cancelled = None, False
        try:
            if action.tool == "apply_features":
                self._local_edit(action)
            elif action.tool in ("native", "assembly"):
                from ui.panel_models import run_model_command
                cancelled = run_model_command(self, action) is False
            else:
                self._local_read(action)
        except Exception as exc:
            error = exc
            self._append_system_msg(t("local_failed", detail=str(exc) or type(exc).__name__))
        finally:
            self._local_running = False
            self._status_reset()
            if self._journal is not None:
                self._after_local(action.tool, error=error, cancelled=cancelled)
        return True

    def _local_read(self, action):
        """Use only the camera or fresh kernel evidence from the active document."""
        from agent.tools import dispatch_tool
        from agent.verification import GeometryResult

        self._status_set("executing_tool", action.tool)
        name, uid = _active_target()
        measuring = action.tool == "verify_geometry"
        args = dict(action.args)
        if measuring:
            args["document"] = name
        result = dispatch_tool(action.tool, json.dumps(args, allow_nan=False))
        failed = not result.startswith("OK:") or getattr(result, "failed", False)
        if measuring and _active_target() != (name, uid):
            self._append_system_msg(t("local_target_changed"))
            return
        if not failed and measuring:
            expected = (action.args,) if action.args else ()
            if (not isinstance(result, GeometryResult) or result.edited
                    or not result.target.startswith(name + ".") or result.checked != expected):
                self._append_system_msg(t("verification_incomplete"))
                return
        if measuring and self._journal is not None:
            self._record_tool(action.tool, result, failed)
        if not measuring:
            self._append_tool_msg(0, action.tool, "", result, failed)
        if (measuring and isinstance(result, GeometryResult) and result.failed and result.mismatch
                and result.mismatch[0].startswith(name + ".") and result.mismatch[1] in action.args):
            # A trusted comparison produced a discrepancy. The text is for
            # display only. A read failure has no mismatch metadata.
            if self._journal is not None:
                self._show_reading(action.args, result, mismatch=True)
                return
            color = self._get_colors().status_error
            detail = result.removeprefix("ERROR: Geometry unverified. ")
            self._insert_html(f'<b style="color:{color}">{escape(t("design_discrepancy"))}</b>'
                              f'<br>{escape(detail)}')
            self._scroll_bottom()
        elif failed:
            self._append_system_msg(t("local_failed", detail=result))
        elif measuring:
            if self._journal is not None:
                self._show_reading(action.args, result)
                return
            # Keep the exact measured values, without interpreting text as Markdown.
            self._insert_html(escape(result).replace("\n", "<br>"))
            self._scroll_bottom()
        else:
            self._append_system_msg(t("local_view_done"))

    def _local_edit(self, action):
        from agent.tools import get_feature_editor_state
        params = action.args.get("changes")
        feature = action.args.get("feature")
        if not params and not feature:
            self._append_system_msg(t("local_feature_syntax" if "feature" in action.args else "local_syntax"))
            return
        name, uid = _active_target()
        state = get_feature_editor_state()
        if not state:
            self._append_system_msg(t("local_requires_plan"))
            return
        if state["target"].partition(".")[0] != name or state["identity"].rpartition(":")[0] != uid:
            self._append_system_msg(t("local_target_changed"))
            return
        if feature:
            from core.feature_bindings import solve_binding
            try:
                params = solve_binding(state["plan"], **feature, isolated=True)
            except ValueError as exc:
                code = getattr(exc, "diagnostic", {}).get("code")
                key = {"unknown_field": "local_feature_syntax", "shared_driver": "local_feature_shared",
                       "ambiguous_binding": "local_feature_unbound", "constant_field": "local_feature_unbound"}
                self._append_system_msg(t(key.get(code, "local_feature_invalid")))
                return
        unknown = params.keys() - state["plan"].get("params", {}).keys()
        if unknown:
            self._append_system_msg(t("local_unknown", names=", ".join(sorted(unknown))))
            return
        self._apply_manual_edit(state, params, action.regions)

    def _apply_manual_edit(self, state, params, regions=None, *, approval=None):
        from agent.tools import rebuild_with_params
        local = self._journal is not None and not getattr(self, "_local_running", False)
        if local:
            self._begin_activity("local")
        self._status_set("executing_tool", "apply_features" if state else "rebuild")
        try:
            if state is None:
                result = rebuild_with_params(params)
            else:
                from ui.panel_document import update_panel_features
                options = {}
                if regions is not None:
                    options["regions"] = regions
                if approval is not None:
                    options["approval"] = approval
                result = update_panel_features(state, params, **options)
        except (RuntimeError, ValueError) as exc:
            result = f"ERROR: {exc}"
        finally:
            self._status_reset()

        failed = result.startswith(("ERROR", "FAIL"))
        if state is not None:
            failed = not result.startswith("OK:") or not getattr(result, "edited", True)
        self._append_tool_msg(
            self._loop.iteration if self._loop else 0,
            "rebuild (user)", ", ".join(f"{k}={v}" for k, v in params.items()),
            result, failed,
        )
        if failed:
            self._append_system_msg(t("feature_rebuild_failed", detail=feature_error_message(result)))
        else:
            if approval is not None and (receipt := getattr(result, "receipt", None)):
                self._review_receipt = receipt
                checks = receipt["checks"]
                self._append_system_msg(t("review_done" if checks else "review_done_preview",
                    count=len(checks["rows"]) if checks else 0,
                    add=f"{receipt['added_mm3']:.6f}", remove=f"{receipt['removed_mm3']:.6f}"))
            else:
                self._append_system_msg(t("rebuild_ok"))
            if state is None:
                sync_model_history(self._session)
            else:
                if self._session.design_state.get("identity") == state["identity"]:
                    self._recheck_manual_edit(state)
                    self._session.design_state = {}
                self._save_manual_edit()
        if local:
            self._after_local("rebuild (user)")
        self._update_params_label()
        self._update_undo_button_state()
