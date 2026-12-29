"""Independent, read-only checks for one snapshot of the selected output."""
from __future__ import annotations

from html import escape
import json
from pathlib import Path

from PySide6 import QtCore as C, QtWidgets as W

from core.contract_files import InputError, Target, write_new
from ui.intent_report import _actual, _number, _point, _target
from ui.strings import t
from ui.theme import get_theme_colors


def _reading(row):
    kind = row["kind"]
    if kind == "reference":
        return t("contract_reference"), t("contract_diff", missing=_number(row["missing_mm3"]),
            extra=_number(row["extra_mm3"]), count=row["expected_solids"])
    if kind == "change":
        detail = t("contract_outside") if row.get("reason") == "outside_regions" else t(
            "contract_delta", add=_number(row["added_mm3"]), remove=_number(row["removed_mm3"]))
        return t("contract_change"), detail
    spec = row["spec"]
    if isinstance(row["measured"], dict):
        return _target(spec), _actual(row["measured"])
    parts = [t("design_" + kind)]
    if axis := spec.get("axis"):
        parts.append(axis)
    if "value" in spec:
        parts.append(_number(spec["value"]))
    if kind == "bore_group":
        if "count" in spec:
            parts.append("×" + _number(spec["count"]))
        if "diameter" in spec:
            parts.append("Ø" + _number(spec["diameter"]))
        if "depth" in spec:
            parts.append(t("contract_depth", n=_number(spec["depth"])))
        if "through" in spec:
            parts.append(t("contract_through" if spec["through"] else "contract_blind"))
        if "pcd" in spec:
            parts.append("PCD " + _number(spec["pcd"]))
        if "center" in spec:
            parts.append(_point(spec["center"]))
        if "positions" in spec:
            for pos in spec["positions"]:
                parts.append("(" + ", ".join(k + "=" + _number(pos[k]) for k in sorted(pos)) + ")")
    if kind == "relation":
        parts.append(t("intent_" + spec["relation"]))
    if kind == "end_centers":
        parts.append(" → ".join(map(_point, spec["points"])))
    if kind == "face_span":
        parts.extend((_point(spec["point"]), _number(spec["distance"]), "mm"))
    return " ".join(parts), row["measured"]


def _check_html(result, c):
    colors = {"pass": c.status_success, "fail": c.status_error, "unknown": c.status_idle}
    priority = {"fail": 0, "unknown": 1, "pass": 2}
    html = []
    for row in sorted(result["rows"], key=lambda row: priority[row["status"]]):
        status = row["status"]
        label, value = _reading(row)
        locations = []
        if status == "fail":
            if item := row.get("affected_component"):
                locations.append(t("contract_component_" + item["direction"],
                                   lo=_point(item["min_mm"]), hi=_point(item["max_mm"])))
            for key in ("missing", "extra", "added", "removed"):
                if items := row.get("largest_" + key):
                    item = items[0]
                    locations.append(t("contract_" + key, lo=_point(item["min_mm"]), hi=_point(item["max_mm"])))
        details = "<br>".join(map(escape, (value, *locations)))
        html.append(f'<p><b style="color:{colors[status]}">{escape(t("design_" + status))}</b>'
                    f' &nbsp; <b>{escape(label)}</b><br>{details}</p>')
    return "".join(html)


class ContractDialog(W.QDialog):
    def __init__(self, parent, target):
        super().__init__(parent)
        self.target = target
        self.result = None
        self.setWindowTitle(t("contract_title"))
        self.resize(610, 455)
        self.colors = c = get_theme_colors()
        self.setStyleSheet(
            f"QDialog {{background:{c.chat_bg}; color:{c.text};}}"
            f"QLabel {{color:{c.text};}}"
            f"QTextBrowser {{background:{c.chat_bg}; color:{c.text}; padding:2px; border:0;}}"
            f"QPushButton {{background:{c.combo_bg}; color:{c.text}; border:1px solid {c.border};"
            f"border-radius:4px; padding:6px 11px;}}"
            f"QPushButton:hover {{border-color:{c.button_primary};}}"
            f"QPushButton:disabled {{color:{c.button_disabled};}}")
        layout = W.QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(9)

        def line(text=""):
            label = W.QLabel(text)
            label.setTextFormat(C.Qt.PlainText)
            label.setWordWrap(True)
            label.setTextInteractionFlags(C.Qt.TextSelectableByMouse)
            layout.addWidget(label)
            return label

        def button(row, key, slot):
            b = W.QPushButton(t("contract_" + key))
            b.setAutoDefault(False)
            row.addWidget(b)
            b.clicked.connect(slot)
            return b

        line(target.identity[2]).setStyleSheet("font-size:17px; font-weight:600")
        info = target.info
        lo, hi = info["min_mm"], info["max_mm"]
        size = " × ".join(_number(b-a) for a, b in zip(lo, hi))
        line(t("contract_info", count=info["solids"], size=size, volume=f"{info['volume_mm3']:.6f}"))
        line(t("contract_bounds", lo=_point(list(lo)), hi=_point(list(hi)))).setStyleSheet(f"color:{c.tool_text}")
        choices = W.QHBoxLayout()
        layout.addLayout(choices)
        self.load = button(choices, "load", self._load)
        self.load.setStyleSheet(f"background:{c.button_primary}; color:{c.button_text}")
        self.text = button(choices, "text", self._request)
        choices.addStretch()
        layout.addSpacing(6)
        self.status = line(t("contract_intro"))
        self.status.setStyleSheet("font-weight:600")
        self.detail = W.QTextBrowser()
        self.detail.setOpenLinks(False)
        self.detail.setPlainText(t("contract_help"))
        layout.addWidget(self.detail, 1)
        self.note = line("")
        self.note.setStyleSheet(f"color:{c.tool_text}")
        footer = W.QHBoxLayout()
        layout.addLayout(footer)
        self.export = button(footer, "export", lambda: self._save(False))
        self.save = button(footer, "save", lambda: self._save(True))
        self.save.setEnabled(False)
        footer.addStretch()
        button(footer, "close", self.accept)

    def _clear(self, reason):
        self.result = None
        self.save.setEnabled(False)
        self.status.setText(t("contract_unconfirmed"))
        self.detail.setPlainText(t("contract_" + reason))
        self.note.clear()

    def _live(self):
        try:
            self.target.confirm()
            return True
        except Exception:
            self._clear("changed")
            for button in (self.load, self.text, self.export):
                button.setEnabled(False)
            return False

    def _load(self):
        name, _ = W.QFileDialog.getOpenFileName(self, t("contract_load"), "", "JSON / BREP (*.json *.brep *.brp)")
        if not self._live() or not name:
            return
        path = Path(name)
        try:
            source = Target.specification(path) if path.suffix.lower() == ".json" else Target.from_brep(path)
        except InputError:
            self._clear("bad_file")
            return
        if source.source == "reference" and source.checksum == self.target.checksum:
            self._clear("self")
            return
        before = None
        if source.needs_before:
            self._clear("before")
            before, _ = W.QFileDialog.getOpenFileName(self, t("contract_before"), "", "BREP (*.brep *.brp)")
            if not self._live() or not before:
                return
        self._check(source, before)

    def _request(self):
        text, accepted = W.QInputDialog.getMultiLineText(self, t("contract_text"), t("contract_prompt"))
        if not self._live() or not accepted:
            return
        try:
            source = Target.request(text)
        except (ValueError, RecursionError):
            self._clear("bad_request")
            return
        self._check(source)

    def _check(self, source, before=None):
        from ui.contract_worker import verify_external

        self._clear("running")
        for button in (self.load, self.text, self.export):
            button.setEnabled(False)
        try:
            report = verify_external(self, self.target, source, before)
            html = _check_html(report, self.colors)
        except Exception as exc:
            known = ("timeout", "cancelled", "kernel_unavailable")
            reason = str(exc) if isinstance(exc, InputError) and str(exc) in known else "bad_file"
            self._clear(reason)
            return
        finally:
            if self._live():
                for button in (self.load, self.text, self.export):
                    button.setEnabled(True)
        if not self.load.isEnabled():
            return
        self.result = report
        self.status.setText(t("contract_" + report["status"]) + "   ·   " + t("contract_" + source.source))
        self.detail.setHtml(html)
        self.note.setText(t("contract_scope"))
        self.save.setEnabled(True)

    def _save(self, report):
        ext, key = (".json", "contract_save") if report else (".brep", "contract_export")
        name, _ = W.QFileDialog.getSaveFileName(self, t(key), "", f"{ext[1:].upper()} (*{ext})",
                                                options=W.QFileDialog.DontConfirmOverwrite)
        if not self._live() or not name:
            return
        try:
            data = (json.dumps(self.result, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode(
                "utf8") if report else self.target.brep
            write_new(name, ext, data)
            self.note.setText(t("contract_saved"))
        except Exception:
            self.note.setText(t("contract_save_error"))
