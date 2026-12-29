"""Edit the active feature plan or replay the session's Python parameters."""
from __future__ import annotations

from html import escape
import math

from PySide6 import QtCore, QtWidgets

from core.feature_dimensions import parent_edges
from core.feature_plan import MAX_PATTERN_INSTANCES, PATTERN_OPS, compile_plan, impacted
from ui.feature_preview import ADDED, REMOVED, FeaturePreview
from ui.parameter_table import ParameterTable, tr
from ui.panel_params import feature_error_message
from ui.strings import t
from ui.theme import get_theme_colors


def _editor_style(c):
    # FreeCAD can leave native child controls on their old light palette
    # when the application switches themes. Set both sides of each contrast.
    return (
        f"QDialog, QLabel {{background:{c.chat_bg}; color:{c.text};}}"
        f"QTableWidget, QTextBrowser, QLineEdit, QComboBox QAbstractItemView {{color:{c.text};"
        f"background:{c.input_bg}; alternate-background-color:{c.preview_bg}; border:1px solid {c.border};"
        f"selection-background-color:{c.selection_bg}; selection-color:{c.selection_text};}}"
        f"QHeaderView::section {{background:{c.combo_bg}; color:{c.tool_text};"
        f"padding:4px; border:0; border-bottom:1px solid {c.border};}}"
        f"QHeaderView, QTabWidget::pane {{background:{c.chat_bg}; border:0;}}"
        f"QPushButton, QComboBox, QTabBar::tab {{color:{c.text}; background:{c.combo_bg};"
        f"border:1px solid {c.border}; border-radius:4px; padding:5px 8px;}}"
        f"QPushButton:disabled, QTabBar::tab:disabled {{color:{c.status_idle};}}"
        f"QPushButton:hover, QTabBar::tab:selected {{border-color:{c.button_primary}; color:{c.button_primary};}}"
        f"QPushButton#apply:enabled {{background:{c.button_primary}; color:{c.button_text};}}"
        f"QLineEdit {{padding:4px;}} QTableWidget QLineEdit {{padding:0;}}"
        f"QTextBrowser {{padding:4px;}}"
        f"QMenu {{color:{c.text}; background:{c.combo_bg}; border:1px solid {c.border};}}"
        f"QMenu::item {{padding:6px 14px;}}"
        f"QMenu::item:selected {{background:{c.selection_bg}; color:{c.selection_text};}}"
    )


def _parameter_refs(node):
    """Collect parameter references in validated scalars, vectors and point lists."""
    pending = list(node.values())
    names = set()
    while pending:
        value = pending.pop()
        if isinstance(value, list):
            pending.extend(value)
        elif isinstance(value, str) and value.startswith("$"):
            names.add(value)
        elif isinstance(value, dict):
            if "terms" in value:
                names.update("$" + k for k, factor in value["terms"].items() if factor and not k.startswith("@"))
            else:
                pending.extend(value.values())
    return sorted(names)


def _feature_rows(plan):
    """Topological rows with direct input IDs and parameter references."""
    originals = {node["id"]: node for node in plan["nodes"]}
    for node in compile_plan(plan):
        inputs = list(dict.fromkeys(p for _, p in parent_edges(node)))
        names = _parameter_refs(originals[node["id"]])
        yield node["id"], node["op"], ", ".join(inputs + names)


def _number(name, raw):
    try:
        value = float(raw) if "." in raw or "e" in raw.lower() else int(raw)
        if math.isfinite(value):
            return value
    except (ValueError, OverflowError):
        pass
    raise ValueError(t("invalid_value_body", raw=raw, name=name))


def _feature_changes(plan, values):
    params = plan.get("params", {})
    changes = {key: value for key, value in values.items() if value != params[key]}
    if not changes:
        return {}, set()
    # Resolve the tentative values without modifying the plan or touching FreeCAD.
    draft = {**plan, "params": {**params, **changes}}
    affected = set(impacted(draft, changes))
    if not affected:
        raise ValueError(t("feature_unused"))
    return changes, affected


def _preview_error(error):
    info = getattr(error, "diagnostic", {})
    if info.get("operation") in PATTERN_OPS and info.get("code") in ("invalid_value", "limit"):
        path = info.get("path", "")
        field = path.rpartition(".")[2]
        if field in ("count", "step", "angle"):
            return t("feature_invalid_" + field, path=path, limit=MAX_PATTERN_INSTANCES)
    return feature_error_message(error)


class ParamsDialog(QtWidgets.QDialog):
    """Edit named parameters and trigger a deterministic model rebuild."""

    _review = None
    accepted_review = None

    def __init__(self, parent, params: dict, can_rebuild: bool, *, feature_state=None):
        super().__init__(parent)
        self.setWindowTitle(t("params_title"))
        self.setMinimumWidth(480)
        self.setStyleSheet(_editor_style(get_theme_colors(self.palette())))
        self._params = dict(params)
        self._can_rebuild = can_rebuild
        self._accepted_params: dict | None = None
        self._plan = feature_state["plan"] if feature_state else None

        layout = QtWidgets.QVBoxLayout(self)

        if self._plan is not None:
            self.setWindowTitle(f'{t("params_title")} · {feature_state["target"]}')
            self.resize(650, 555)
        elif not can_rebuild:
            note = QtWidgets.QLabel(t("params_no_history"))
            note.setWordWrap(True)
            layout.addWidget(note)
        elif not params:
            note = QtWidgets.QLabel(t("params_none"))
            note.setWordWrap(True)
            layout.addWidget(note)

        self.editor = None
        if params:
            self.editor = ParameterTable(self, self._params, feature_state, layout)
            self.table = self.editor.table
            self.editor.reset.clicked.connect(self._reset_values)
            if self._plan is None:
                self.resize(520, 360)
        else:
            self.table = QtWidgets.QTableWidget(0, 2, self)
            self.table.hide()

        if self._plan is not None:
            self.feature_table = self._make_feature_table()
            self.details = QtWidgets.QTabWidget(self)
            self.details.addTab(self.feature_table, tr("重建范围", "Rebuild scope"))
            layout.addWidget(self.details, 4)

        self.hint = QtWidgets.QLabel(t("params_hint"))
        self.hint.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        if self._plan is not None:
            self._overlay = FeaturePreview(feature_state)
            self._preview_provider = None
            self._watch = QtCore.QTimer(self)
            self._watch.setInterval(200)
            self._watch.timeout.connect(self._check_preview)
            self._preview_button = buttons.addButton(
                t("feature_preview"), QtWidgets.QDialogButtonBox.ButtonRole.ActionRole
            )
            self._preview_button.setAutoDefault(False)
            self._preview_button.setEnabled(False)
            self._preview_button.clicked.connect(self._show_preview)
            self._legend = QtWidgets.QLabel(self)
            self._legend.setTextFormat(QtCore.Qt.TextFormat.RichText)
            self._legend.setWordWrap(True)
            self._legend.hide()
            layout.addWidget(self._legend)
            self._report = QtWidgets.QTextBrowser(self)
            self._report.setOpenLinks(False)
            self._report.setMinimumHeight(120)
            self.details.addTab(self._report, tr("预览核对", "Preview checks"))
            if params:
                from ui.parameter_review import ReviewControls
                self._review = ReviewControls(self, feature_state, buttons, layout)
            self.finished.connect(self.clear_preview)
        self._ok_button = buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Ok)
        self._ok_button.setObjectName("apply")
        self._ok_button.setText(t("rebuild"))
        buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Cancel).setText(t("cancel"))
        self._ok_button.setEnabled(can_rebuild and bool(params))
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.table.itemChanged.connect(self._edit_changed)
        self._edit_changed()

    def keyPressEvent(self, event):
        # Qt forwards Return from a search field to the default dialog button.
        # Filtering must never apply a hidden pending edit.
        if (self.editor and self.focusWidget() is self.editor.search
                and event.key() in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter)):
            event.accept()
            return
        super().keyPressEvent(event)

    def _reset_values(self):
        self.editor.restore()
        self._edit_changed()

    def set_preview_provider(self, provider):
        self._preview_provider = provider
        self._edit_changed()

    def _edit_changed(self, _item=None):
        if self.editor:
            self.editor.refresh(_number)
        if self._plan is None:
            return
        self.clear_preview()
        self._preview_button.setEnabled(bool(self._preview()) and self._preview_provider is not None)

    def clear_preview(self):
        """Remove the exact old scene node before editing, cancelling or committing."""
        self._watch.stop()
        if self._review:
            self._review.invalidate()
        self._overlay.clear()
        self._legend.hide()
        self._report.clear()
        self._report.hide()
        if hasattr(self, "details"):
            self.details.setCurrentIndex(0)
            self.details.setTabEnabled(1, False)
            if self.editor:
                self.editor.remind()

    def _check_preview(self):
        if not self._overlay.current():
            self.clear_preview()
            self.hint.setText(t("feature_preview_stale"))
            self._ok_button.setEnabled(False)

    def _show_preview(self):
        self.clear_preview()
        changes = self._preview()
        if not changes or not self._preview_provider:
            return
        try:
            from ui.design_report import render_design_report

            result = self._preview_provider(changes)
            self._overlay.show(result)
            added = t("feature_added", volume=f"{result['added_volume']:.6g}")
            removed = t("feature_removed", volume=f"{result['removed_volume']:.6g}")
            self._legend.setText(
                f'<span style="color:{ADDED}">■</span> {escape(added)} &nbsp; '
                f'<span style="color:{REMOVED}">■</span> {escape(removed)}'
            )
            self._legend.show()
            colors = get_theme_colors(self.palette())
            report = render_design_report(result.get("report"), colors)
            review = self._review.check(result, changes, colors) if self._review else ""
            if getattr(self, "editor", None):
                self.editor.remind(preview=True, report=result.get("report"))
            if report or review:
                prior = f'<b>{escape(t("feature_preview_report"))}</b>' + report if report else ""
                self._report.setHtml(review + ("<hr>" if review and prior else "") + prior)
                if hasattr(self, "details"):
                    self.details.setTabEnabled(1, True)
                    self.details.setCurrentIndex(1)
                self._report.show()
            self._watch.start()
            self._move_beside_preview()
        except Exception as exc:
            self.clear_preview()
            self.hint.setText(t("feature_preview_failed", detail=_preview_error(exc)))

    def _move_beside_preview(self):
        """Leave the model visible without moving or fitting the user's 3D camera."""
        parent = self.parentWidget()
        if not parent or not self.screen():
            return
        frame = self.frameGeometry()
        area = self.screen().availableGeometry().intersected(parent.window().frameGeometry())
        if not area.contains(frame.center()) or not frame.contains(area.center()):
            return
        right = parent.mapToGlobal(parent.rect().center()).x() >= area.center().x()
        self.move(max(area.left(), area.right() - frame.width()) if right else area.left(), frame.y())

    def _make_feature_table(self):
        table = QtWidgets.QTableWidget(len(self._plan["nodes"]), 4, self)
        table.setHorizontalHeaderLabels([
            t("feature_col"), t("operation_col"), t("dependencies_col"), t("impact_col"),
        ])
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeMode.Stretch)
        table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        table.setAlternatingRowColors(True)
        for row, (name, op, deps) in enumerate(_feature_rows(self._plan)):
            for col, text in enumerate((name, t("feature_op_" + op), deps or "—", "—")):
                item = QtWidgets.QTableWidgetItem(text)
                if col == 1 and (op in PATTERN_OPS or op == "attach"):
                    item.setToolTip(t("feature_hint_" + op))
                else:
                    item.setToolTip(text)
                table.setItem(row, col, item)
        return table

    def _values(self):
        result = {}
        for row in range(self.table.rowCount()):
            name = self.table.item(row, 0).text()
            item = self.table.item(row, 1)
            result[name] = _number(name, item.text().strip() if item else "")
        return result

    def _preview(self, _item=None):
        """Update only the impact column. Leave the original values editable."""
        changes, affected = {}, set()
        try:
            changes, affected = _feature_changes(self._plan, self._values())
            if changes:
                message = t("feature_impact", count=len(affected), total=self.feature_table.rowCount())
            else:
                message = t("feature_hint" if self._params else "feature_none")
        except ValueError as exc:
            message = _preview_error(exc)
        actions = (t("feature_unchanged"), t("rebuild")) if changes else ("—", "—")
        for row in range(self.feature_table.rowCount()):
            rebuild = self.feature_table.item(row, 0).text() in affected
            cell = self.feature_table.item(row, 3)
            cell.setText(actions[rebuild])
            cell.setToolTip(cell.text())
            font = cell.font()
            font.setBold(rebuild)
            cell.setFont(font)
        self.hint.setText(message)
        ready = self._can_rebuild and bool(changes)
        self._ok_button.setEnabled(ready and (self._review is None or self._review.acceptable(changes)))
        return changes

    def _on_accept(self):
        if not self._can_rebuild:
            return
        if self._plan is not None:
            result = self._preview()
            if not result or (self._review and not self._review.acceptable(result)):
                return
            if self._review is not None:
                self.accepted_review = self._review.approval
        else:
            try:
                result = self._values()
            except ValueError as exc:
                QtWidgets.QMessageBox.warning(self, t("invalid_value_title"), str(exc))
                return
        self._accepted_params = result
        self.accept()

    def result_params(self) -> dict | None:
        """Only changed values for a plan, all values for Python replay."""
        return self._accepted_params
