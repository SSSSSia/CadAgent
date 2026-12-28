"""Parameter filters and comparisons. The full draft always belongs to the dialog."""
from __future__ import annotations

from html import escape

from PySide6 import QtCore, QtWidgets as W

from ui.parameter_info import parameter_index, prior_sources
from ui.strings import current_lang, t
from ui.theme import get_theme_colors


def tr(zh, en):
    return zh if current_lang() == "zh" else en


def _label():
    label = W.QLabel()
    label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return label


def _tooltip(lines):
    return "<qt>" + "<br>".join(escape(s) for s in lines) + "</qt>"


class ParameterTable:
    def __init__(self, dialog, params, state, layout):
        self.original = params
        self.entries = parameter_index(params, state["plan"] if state else None)
        self.changed = set()
        self.colors = get_theme_colors(dialog.palette())
        self.names = sorted(params)
        self.table = W.QTableWidget(len(params), 5, dialog)
        self._filters(layout)
        self._populate()
        layout.addWidget(self.table, 3)
        self.summary = _label()
        layout.addWidget(self.summary)
        self.prior = _label()
        self.sources = prior_sources(state, getattr(getattr(dialog.parent(), "_session", None), "design_state", None))
        if self.sources:
            self.prior.setToolTip(_tooltip(self.sources))
            layout.addWidget(self.prior)
        self.prior.hide()
        self._filter()

    def _filters(self, layout):
        bar = W.QHBoxLayout()
        self.search = W.QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText(tr("搜索参数或特征输入…", "Find a parameter or input…"))
        self.search.setAccessibleName(self.search.placeholderText())
        self.group = W.QComboBox()
        self.group.setAccessibleName(tr("参数分组", "Group parameters"))
        self.group.setSizeAdjustPolicy(W.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.group.setMinimumContentsLength(14)
        self.group.addItem(tr("全部参数", "All parameters"), "all")
        self.group.addItem(tr("已编辑", "Edited"), "changed")
        entries = self.entries.values()
        if any(len(info.fields) > 1 for info in entries):
            self.group.addItem(tr("共用参数", "Shared drivers"), "shared")
        dimensions = {info.dimension for info in entries}
        for key, zh, en in (("length", "长度", "Length"), ("angle", "角度", "Angle"),
                            ("count", "数量", "Count"), ("unknown", "单位未确定", "Units unknown")):
            if key in dimensions and len(dimensions) > 1:
                self.group.addItem(tr(zh, en), key)
        nodes = sorted({f.partition(".")[0] for info in entries for f in info.fields})
        if nodes:
            self.group.insertSeparator(self.group.count())
            for name in nodes:
                self.group.addItem(t("feature_col") + " · " + name, "node:" + name)
        self.reset = W.QPushButton(tr("还原全部", "Reset all"))
        self.reset.setToolTip(tr("将所有草稿值还原为打开对话框时的值，包括隐藏项。", "Reset all draft values, including hidden rows."))
        self.reset.setAutoDefault(False)
        bar.addWidget(self.search, 1)
        bar.addWidget(self.group)
        bar.addWidget(self.reset)
        layout.addLayout(bar)
        self.search.textChanged.connect(self._filter)
        self.group.currentIndexChanged.connect(self._filter)

    def _populate(self):
        table = self.table
        table.setHorizontalHeaderLabels([
            t("param_col"), tr("新值", "New value"), tr("原值", "Original"),
            tr("单位", "Unit"), tr("直接驱动", "Drives"),
        ])
        # Preserve logical columns 0/1 for the public editor and show original first.
        table.horizontalHeader().moveSection(2, 1)
        table.setColumnWidth(0, 120)
        table.setColumnWidth(1, 98)
        table.setColumnWidth(2, 90)
        table.setColumnWidth(3, 62)
        table.horizontalHeader().setStretchLastSection(True)
        table.verticalHeader().hide()
        table.setAlternatingRowColors(True)
        table.setShowGrid(False)
        table.setMinimumHeight(105)
        table.setSelectionBehavior(W.QAbstractItemView.SelectionBehavior.SelectRows)
        table.setEditTriggers(W.QAbstractItemView.EditTrigger.DoubleClicked
                              | W.QAbstractItemView.EditTrigger.SelectedClicked
                              | W.QAbstractItemView.EditTrigger.EditKeyPressed)
        units = {"angle": "°", "length": "mm", "count": tr("个", "count"), "unknown": "—"}
        for row, key in enumerate(self.names):
            entry = self.entries[key]
            before = str(self.original[key])
            for col, value in enumerate((key, before, before, units[entry.dimension], ", ".join(entry.fields) or "—")):
                item = W.QTableWidgetItem(value)
                if col != 1:
                    item.setFlags(item.flags() & ~QtCore.Qt.ItemFlag.ItemIsEditable)
                    item.setToolTip(_tooltip([value]))
                if col == 3 and entry.dimension == "unknown":
                    item.setToolTip(tr("没有一致的直接单位依据。按原始数值编辑。", "No consistent direct unit. Edit raw numbers."))
                if col == 4 and entry.fields:
                    item.setToolTip(_tooltip([*entry.fields,
                                             tr("重建范围", "Rebuild scope") + " · " + ", ".join(entry.affected)]))
                if col in (1, 2):
                    item.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
                table.setItem(row, col, item)
        if not any(info.fields for info in self.entries.values()):
            table.hideColumn(4)

    def restore(self):
        with QtCore.QSignalBlocker(self.table):
            for row, name in enumerate(self.names):
                self.table.item(row, 1).setText(str(self.original[name]))

    def refresh(self, number):
        from PySide6.QtGui import QColor
        self.changed.clear()
        with QtCore.QSignalBlocker(self.table):
            for row, name in enumerate(self.names):
                cell = self.table.item(row, 1)
                color = self.colors.button_primary
                try:
                    edited = number(name, cell.text().strip()) != self.original[name]
                except ValueError:
                    edited, color = True, self.colors.status_error
                if edited:
                    self.changed.add(name)
                font = cell.font()
                font.setBold(edited)
                cell.setFont(font)
                cell.setForeground(QColor(color))
        self._filter()
        self.remind()

    def _filter(self):
        hidden_changes = visible = 0
        details = []
        for row, key in enumerate(self.names):
            changed = key in self.changed
            shown = self.entries[key].matches(self.group.currentData(), self.search.text(), changed=changed)
            self.table.setRowHidden(row, not shown)
            visible += shown
            if changed:
                hidden_changes += not shown
                details.append(f"{key}   {self.original[key]} → {self.table.item(row, 1).text()}")
        count = len(details)
        text = tr(f"显示 {visible}/{len(self.names)}    已编辑 {count}",
                  f"Showing {visible}/{len(self.names)}    Edited {count}")
        if hidden_changes:
            text += tr(f"    含 {hidden_changes} 个隐藏改动，重建时一并提交",
                       f"    Includes {hidden_changes} hidden edits that will also apply")
        self.summary.setText(text)
        self.summary.setToolTip(_tooltip(details) if details else "")
        self.reset.setEnabled(bool(count))

    def remind(self, *, preview=False, report=None):
        """Manual edits may intentionally supersede old targets. Show what would change."""
        from ui.report_state import summarize_report
        if not self.sources or not self.changed:
            self.prior.hide()
            return
        n = len(self.sources)
        text = tr(f"上次有 {n} 项要求。若需保持，请先预览核对。", f"{n} previous targets. Preview to check what will change.")
        color = self.colors.token_warn
        if preview:
            summary = summarize_report(report)
            if summary["total"] != n:
                text = tr("未能复核全部旧要求。请确认后再重建。", "Some earlier targets could not be checked. Review before rebuilding.")
            else:
                text = tr("与上次要求比对", "Against earlier targets") + " · " + summary["detail"]
                if summary["failed"]:
                    color = self.colors.status_error
                elif not summary["unknown"]:
                    color = self.colors.status_idle
        self.prior.setStyleSheet(f"color:{color}")
        self.prior.setText(text)
        self.prior.show()
