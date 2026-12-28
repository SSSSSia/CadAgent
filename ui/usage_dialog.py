"""Read-only session usage review. Rates exist only for the lifetime of this dialog."""
from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets as W

from core.turn_stats import MAX_TURNS, METRICS, clean_history, estimate_cost, timestamp, totals
from ui.strings import current_lang, t
from ui.theme import get_theme_colors


def _text(zh, en):
    return zh if current_lang() == "zh" else en


def _label(text, *, wrap=False):
    widget = W.QLabel(text)
    widget.setTextFormat(QtCore.Qt.TextFormat.PlainText)
    widget.setWordWrap(wrap)
    return widget


def _tokens(data, key):
    if not data["requests"]:
        return "—"
    n, value = data["usage"].get(key, (0, None))
    amount = "—" if value is None else f"{value:,}"
    return f"{amount}  ({n}/{data['requests']})"


def _rate_field(name):
    field = W.QLineEdit()
    field.setAccessibleName(name)
    field.setMaximumWidth(105)
    field.setPlaceholderText(_text("未填写", "Not set"))
    field.setClearButtonEnabled(True)
    # Do not silently round, accept negative rates or parse a grouping separator
    # as a decimal separator. User-entered zero is distinct from a blank field.
    pattern = QtCore.QRegularExpression(r"(?:[0-9]{1,10}(?:[.][0-9]{0,9})?|[.][0-9]{1,9})")
    field.setValidator(QtGui.QRegularExpressionValidator(pattern, field))
    return field


class UsageDialog(W.QDialog):
    def __init__(self, parent, records):
        super().__init__(parent)
        self.setWindowTitle(t("usage_history"))
        self.colors = get_theme_colors(self.palette())
        rows = clean_history(records)
        self.summary = totals(rows)
        self._complete = all(
            not row["requests"] or (
                row["usage"].get("prompt_tokens", [0, 0])[1] > 0
                and all(row["usage"].get(k, [0])[0] == row["requests"] for k in METRICS[:2])
            ) for row in rows
        )
        size = self.screen().availableGeometry() if self.screen() else None
        self.resize(min(1040, size.width() - 40) if size else 980,
                    min(625, size.height() - 80) if size else 580)
        layout = W.QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)
        heading = _label(_text(f"本会话 · {len(rows)} 个已结束的 Agent 回合",
                               f"This session · {len(rows)} closed Agent turns"))
        heading.setStyleSheet("font-size:17px;font-weight:600;")
        layout.addWidget(heading)
        note = _label(_text(
            f"最多保留最近 {MAX_TURNS} 轮。含自动本地编辑，不含独立本地操作。提取计入文本请求，视觉请求和 HTTP 重试除外。",
            f"Up to {MAX_TURNS} turns, including automatic local edits. Standalone local actions are excluded. "
            "Text requests include extractions and exclude vision calls and HTTP retries."), wrap=True)
        note.setStyleSheet(f"color:{self.colors.tool_text};")
        layout.addWidget(note)
        self.table = self._table(rows)
        if rows:
            layout.addWidget(self.table, 1)
            layout.addWidget(_label(_text(
                "Token 数后为有读数的请求数 / 文本请求数。总量可由同次输入和输出相加。— 表示无读数。耗时含调度和等待。",
                "Token counts show calls with data / text requests. Totals can be derived from both fields "
                "of a single call. A dash means no data. Times include dispatch and waiting."), wrap=True))
        else:
            self.table.hide()
            empty = _label(_text("未保存用量记录。旧会话不会根据对话内容推算用量。",
                                 "No usage records. Earlier conversations are not estimated from chat text."), wrap=True)
            empty.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(empty, 1)
        self._cost_controls(layout)
        buttons = W.QDialogButtonBox(W.QDialogButtonBox.StandardButton.Close)
        buttons.button(W.QDialogButtonBox.StandardButton.Close).setText(_text("关闭", "Close"))
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _table(self, rows):
        labels = _text(
            ["结束时间", "回合", "文本请求", "提取", "工具", "工具失败", "输入 Token", "输出 Token",
             "总 Token", "总耗时 (s)", "模型 (s)", "工具 (s)"],
            ["Ended", "Result", "Text", "Extract", "Tools", "Tool errors", "Input tokens", "Output tokens",
             "Total tokens", "Time (s)", "Model (s)", "Tools (s)"])
        statuses = {
            "finished": _text("已结束", "Finished"), "incomplete": _text("未核完", "Incomplete"),
            "failed": _text("失败", "Failed"), "cancelled": _text("中断", "Stopped"),
        }
        table = W.QTableWidget(len(rows) + 1 if rows else 0, len(labels), self)
        table.setAccessibleName(t("usage_history"))
        table.setHorizontalHeaderLabels(labels)
        table.verticalHeader().hide()
        table.setShowGrid(False)
        table.setAlternatingRowColors(True)
        table.setSelectionBehavior(W.QAbstractItemView.SelectionBehavior.SelectRows)
        table.setEditTriggers(W.QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setHorizontalScrollMode(W.QAbstractItemView.ScrollMode.ScrollPerPixel)
        table.setStyleSheet(f"QTableWidget {{border:1px solid {self.colors.border};}}"
                            "QHeaderView::section {padding:5px 4px;}")
        if not rows:
            return table
        for i, row in enumerate((self.summary, *reversed(rows))):
            result = row.get("result")
            stamp = timestamp(row) if i else _text("合计", "Totals")
            values = [
                stamp[5:] if len(stamp) == 19 else stamp, statuses.get(result, "—"),
                *(f"{row[k]:,}" for k in ("requests", "extractions", "tools", "failures")),
                *(_tokens(row, key) for key in METRICS),
                *(f"{row[k] / 1000:,.3f}" for k in ("wall_ms", "model_ms", "tool_ms")),
            ]
            for j, text in enumerate(values):
                item = W.QTableWidgetItem(text)
                item.setToolTip(stamp if j == 0 else labels[j] + " · " + text)
                align = QtCore.Qt.AlignmentFlag
                item.setTextAlignment(align.AlignVCenter | (align.AlignLeft if j < 2 else align.AlignRight))
                if not i:
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                    item.setBackground(QtGui.QColor(self.colors.user_bubble_bg))
                    item.setForeground(QtGui.QColor(self.colors.user_bubble_text))
                elif j == 1 and result in ("failed", "incomplete"):
                    item.setForeground(QtGui.QColor(self.colors.status_error if result == "failed"
                                                     else self.colors.token_warn))
                table.setItem(i, j, item)
        table.resizeColumnsToContents()
        for col in range(table.columnCount()):
            table.setColumnWidth(col, table.columnWidth(col) + (14 if col in (0, 6, 7, 8) else 10))
        table.horizontalHeader().setStretchLastSection(True)
        return table

    def _cost_controls(self, layout):
        title = _label(_text("文本费用试算 · 每百万 Token 单价", "Text cost estimate · rate per million tokens"))
        title.setStyleSheet("font-weight:600;")
        layout.addWidget(title)
        rates = W.QHBoxLayout()
        self.input_rate = _rate_field(t("panel_in"))
        self.output_rate = _rate_field(t("panel_out"))
        for field in (self.input_rate, self.output_rate):
            rates.addWidget(_label(field.accessibleName()))
            rates.addWidget(field)
            field.textChanged.connect(self._update_cost)
            field.setEnabled(bool(self.summary["requests"]))
            self.finished.connect(field.clear)
        self.cost = _label("", wrap=True)
        self.cost.setStyleSheet(f"color:{self.colors.button_primary};font-weight:600;")
        rates.addSpacing(8)
        rates.addWidget(self.cost, 1)
        layout.addLayout(rates)
        info = _label(_text(
            "两项单价使用相同币种，关闭后清除。按统一单价估算，未考虑缓存或分档优惠，实际费用以服务账单为准。",
            "Use one currency. Rates are discarded on close. This flat-rate estimate excludes cached and tiered "
            "pricing. Check the provider bill for actual charges."), wrap=True)
        info.setStyleSheet(f"color:{self.colors.tool_text};")
        layout.addWidget(info)
        self._update_cost()

    def _update_cost(self):
        def price(field):
            return float(field.text()) if field.hasAcceptableInput() and field.text() else None

        data = self.summary
        a, b = price(self.input_rate), price(self.output_rate)
        if not data["requests"]:
            text = _text("无文本请求记录", "No text requests recorded")
        elif not self._complete:
            text = _text("输入或输出用量缺失，无法试算", "Missing input or output usage")
        elif a is None or b is None:
            text = _text("请填写两项单价", "Enter both rates")
        else:
            value = estimate_cost(data, a, b)
            text = _text("预估费用", "Estimated cost") + (f"   {value:,.9g}" if value is not None else "   —")
        self.cost.setText(text)
