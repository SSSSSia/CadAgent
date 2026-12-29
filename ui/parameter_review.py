"""Optional, explicit proposal review in the existing parameter editor."""
from __future__ import annotations

from html import escape
import json

from PySide6 import QtCore as C, QtWidgets as W

from core.contract_files import Target, read_local, write_new
from core.parameter_proposal import LIMIT, StaleProposal, export_template, read_proposal, revision
from ui.strings import t


class ReviewControls:
    def __init__(self, dialog, state, buttons, layout):
        self.dialog, self.state = dialog, state
        self.goal = self.approval = None
        self.imported = {}
        self.errors = {}
        self.required = False
        self.message = W.QLabel()
        self.message.setTextFormat(C.Qt.PlainText)
        self.message.setWordWrap(True)
        self.message.hide()
        layout.addWidget(self.message)
        menu = W.QMenu(dialog)
        for key, slot in (("export", self.export), ("import", self.load), ("", None),
                          ("text", self.text), ("spec", self.spec), ("", None), ("receipt", self.receipt)):
            if not slot:
                menu.addSeparator()
                continue
            action = menu.addAction(t("review_" + key))
            action.setData(key)
            action.triggered.connect(slot)
        self.button = buttons.addButton(t("review_menu"), W.QDialogButtonBox.ActionRole)
        self.button.setAutoDefault(False)
        self.button.setMenu(menu)

    def _show(self, msg):
        self.message.setText(msg)
        self.message.setVisible(bool(msg))

    def _save(self, data):
        name, _ = W.QFileDialog.getSaveFileName(self.dialog, t("review_save"), "", "JSON (*.json)",
                                                options=W.QFileDialog.DontConfirmOverwrite)
        if not name:
            return False
        try:
            write_new(name, ".json", data)
        except (ValueError, OSError):
            self._show(t("contract_save_error"))
            return False
        return True

    def export(self):
        try:
            raw = export_template(self.state)
        except ValueError:
            self._show(t("review_bad"))
            return
        if self._save(raw):
            self._show(t("review_template"))

    def receipt(self):
        item = getattr(self.dialog.parent(), "_review_receipt", None)
        state = self.state
        if (not item or item.get("after_revision") != revision(state["target"], state["identity"], state["record"])):
            self._show(t("review_no_receipt"))
            return
        if self._save((json.dumps(item, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode("utf8")):
            self._show(t("contract_saved"))

    def _reset(self, field, error=None):
        self.required = True
        if error:
            self.errors[field] = error
        else:
            self.errors.pop(field, None)
        self.dialog._ok_button.setText(t("review_apply"))
        self.dialog._edit_changed()

    def load(self):
        d = self.dialog
        name, _ = W.QFileDialog.getOpenFileName(d, t("review_import"), "", "JSON (*.json)")
        if not name:
            return
        try:
            raw = read_local(name, (".json",), LIMIT)
            changes = read_proposal(self.state, raw)
        except StaleProposal:
            self._reset("proposal", "review_stale")
            return
        except Exception:
            self._reset("proposal", "review_bad")
            return
        # Import is atomic. Never silently overwrite a hand-edited table.
        if d.editor.changed and any(d.table.item(row, 1).text() != str(self.imported.get(k, d._params[k]))
                                    for row, k in enumerate(d.editor.names)):
            self._reset("proposal", "review_existing")
            return
        with C.QSignalBlocker(d.table):
            for row, key in enumerate(d.editor.names):
                d.table.item(row, 1).setText(str(changes.get(key, d._params[key])))
        self.imported = changes
        d.editor.search.clear()
        d.editor.group.setCurrentIndex(0)
        self._reset("proposal")

    def text(self):
        raw, ok = W.QInputDialog.getMultiLineText(self.dialog, t("review_text"), t("contract_prompt"))
        if not ok:
            return
        try:
            self.goal = Target.request(raw)
        except (ValueError, RecursionError):
            self._reset("goal", "contract_bad_request")
            return
        self._reset("goal")

    def spec(self):
        name, _ = W.QFileDialog.getOpenFileName(self.dialog, t("review_spec"), "", "JSON (*.json)")
        if not name:
            return
        try:
            self.goal = Target.specification(name)
        except ValueError:
            self._reset("goal", "contract_bad_file")
            return
        self._reset("goal")

    def invalidate(self):
        self.approval = None
        if not self.required:
            return
        self.dialog._ok_button.setEnabled(False)
        if self.errors:
            self._show(t(next(iter(self.errors.values()))) + " " + t("review_retry"))
        elif self.goal:
            self._show(t("review_goal", source=t("contract_" + self.goal.source)))
        else:
            self._show(t("review_required"))

    def check(self, result, changes, colors):
        if not self.required or self.errors:
            return ""
        from ui.contract_dialog import _check_html

        approval, report = result["draft"].review(self.goal)
        content = [f'<b>{escape(t("review_draft"))}</b>']
        for key, value in sorted(changes.items()):
            content.append(f"{escape(key)} &nbsp; {self.dialog._params[key]} → {value}")
        if report:
            content.append(_check_html(report, colors))
            self._show(t("review_scope") if approval else t("review_off"))
        else:
            self._show(t("review_visual"))
        self.approval = approval
        self.dialog._ok_button.setEnabled(self.acceptable(changes))
        return "<br>".join(content)

    def acceptable(self, changes):
        return not self.required or (not self.errors and self.approval is not None
               and self.approval.matches(changes) and self.dialog._overlay.current())
