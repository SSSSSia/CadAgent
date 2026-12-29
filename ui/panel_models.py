"""Explicit local CAD commands. This module never passes a plan to a provider."""
from __future__ import annotations

from html import escape

from ui.strings import t


def _show(panel, message):
    panel._insert_html(escape(message).replace("\n", "<br>"))
    panel._scroll_bottom()


def model_menu(panel):
    from PySide6.QtWidgets import QMenu

    menu = QMenu(panel)
    for key, command in (
        ("make_native", "/native"), ("check_native", "/native verify"),
        ("make_graph", "/graph"), ("", ""),
        ("make_assembly", "/assembly"), ("check_assembly", "/assembly verify"),
        ("refresh_assembly", "/assembly update"),
    ):
        if not key:
            menu.addSeparator()
            continue
        item = menu.addAction(t(key))
        item.setData(command)
        item.setToolTip(command)
        item.triggered.connect(lambda checked=False, cmd=command: panel._local_command(cmd, keep_input=True))
    save = menu.addAction(t("assembly_copy"))
    save.setData("assembly_copy")
    save.triggered.connect(lambda: _copy_assembly(panel))
    menu.addSeparator()
    check = menu.addAction(t("contract_title") + "…")
    check.setData("contract_check")
    check.triggered.connect(lambda: _open_check(panel))
    return menu


def _open_check(panel):
    if getattr(panel, "_local_running", False) or panel._turn_active or panel._live_threads():
        panel._append_system_msg(t("local_busy"))
        return
    from agent.inspection_target import InspectionTarget
    from ui.contract_dialog import ContractDialog

    panel._local_running = True
    try:
        try:
            target = InspectionTarget.capture()
        except Exception:
            panel._append_system_msg(t("contract_select"))
            return
        panel._exec_dialog(ContractDialog(panel, target))
    finally:
        panel._local_running = False


def _copy_assembly(panel):
    import FreeCAD
    from PySide6.QtWidgets import QFileDialog
    from agent.assembly_copy import save_assembly_copy
    from agent.document_edit import active_kind
    from ui.panel_params import _active_target

    if getattr(panel, "_local_running", False) or panel._turn_active or panel._live_threads():
        panel._append_system_msg(t("local_busy"))
        return
    panel._local_running = True
    started = False
    try:
        if active_kind() != "assembly":
            raise ValueError(t("assembly_select"))
        target = _active_target()
        source = FreeCAD.ActiveDocument
        parent = QFileDialog.getExistingDirectory(panel, t("assembly_directory"))
        if not parent:
            return
        panel._begin_activity("local")
        started = True
        if target != _active_target() or source is not FreeCAD.ActiveDocument:
            raise ValueError(t("local_target_changed"))
        result = save_assembly_copy(source, parent)
        panel.token_label.setText(t("local_usage"))
        panel.token_label.setToolTip(t("local_assembly"))
        _fit(panel, result)
        _show(panel, t("assembly_copied", path=result.FileName))
        panel._update_params_label()
        panel._update_undo_button_state()
        panel._after_local("assembly")
    except Exception as exc:
        if not started:
            panel._begin_activity("local")
        panel._after_local("assembly", error=exc)
        _show(panel, t("local_failed", detail=str(exc) or type(exc).__name__))
    finally:
        panel._local_running = False


def _fit(panel, doc):
    import FreeCADGui
    try:
        view = FreeCADGui.getDocument(doc.Name).activeView()
        view.viewAxonometric()
        view.fitAll()
    except Exception:
        panel._append_system_msg(t("model_fit_failed"))


def run_model_command(panel, action):
    import FreeCAD as app
    from ui.panel_params import _active_target

    mode = action.args["mode"]
    if mode == "invalid":
        raise ValueError(t("model_syntax"))
    target = _active_target()
    doc = app.ActiveDocument
    if isinstance(app.getActiveTransaction(), tuple):
        raise ValueError(t("model_edit_active"))
    if action.tool == "native":
        from agent.native_features import native_model, to_graph, to_native

        if mode == "verify":
            model = native_model(doc)
            _show(panel, t("native_check_ok", count=len(model.shapes), volume=f"{model.shape.Volume:.6f}"))
            return
        result = to_native(doc) if mode == "create" else to_graph(doc)
        key = "native_ok" if mode == "create" else "graph_ok"
        _show(panel, t(key, name=result.Name))
    else:
        from agent.assembly_constraints import create_assembly, update_assembly, verify_assembly
        from core.assembly_plan import read_assembly

        if mode in ("verify", "update"):
            report = verify_assembly(doc, interference=True) if mode == "verify" else update_assembly(doc)
            _show(panel, t("assembly_check_ok", count=report.links, mates=report.mates,
                           error=f"{report.max_error_mm:.3g}"))
            if mode == "update":
                _show(panel, t("assembly_save"))
            else:
                _show(panel, t("assembly_interference", checked=report.pairs_checked,
                               pending=report.pairs_unchecked, overlaps=len(report.overlaps)))
                for a, b, volume in report.overlaps[:8]:
                    _show(panel, f"{a} × {b} · {volume:.6g} mm³")
            return
        if mode == "dialog":
            from ui.assembly_dialog import AssemblyDialog
            dialog = AssemblyDialog(panel)
            try:
                if not dialog.exec():
                    _show(panel, t("assembly_cancelled"))
                    return False
                plan = dialog.plan
            finally:
                dialog.deleteLater()
        else:
            plan = read_assembly(action.args["text"])
        if _active_target() != target:
            raise ValueError(t("local_target_changed"))
        result = create_assembly(plan)
        _show(panel, t("assembly_ok", name=result.Name, count=len(plan["links"]), path=result.FileName))
    _fit(panel, result)
    # The original session's graph and undo history still belong to its
    # source. No replay or past measurements are applied to the new output.
    panel._update_params_label()
    panel._update_undo_button_state()
