"""Streaming display and chat bubble helpers for AgentPanel."""
from __future__ import annotations

from PySide6 import QtCore
from PySide6.QtGui import QTextCursor

from ui.chat_renderer import esc, markdown_to_html
from ui.report_state import summarize_report
from ui.strings import t


class _PanelStreamMixin:
    """Chat display helpers and streaming bubble management."""

    # ---- Chat display helpers ----

    def _append_user_msg(self, text):
        c = self._get_colors()
        text = text.strip()
        self._insert_html(
            f'<table width="100%" cellspacing="0" cellpadding="0"><tr>'
            f'<td style="background-color:{c.user_bubble_bg}; padding:8px 12px;">'
            f'<b style="color:{c.user_bubble_text};">{t("panel_user")}</b>&nbsp;&nbsp;{esc(text)}'
            f'</td></tr></table>'
        )
        self._scroll_bottom()

    def _append_agent_msg(self, text):
        c = self._get_colors()
        html = markdown_to_html(text, colors={"code_bg": c.code_bg, "code_border": c.code_border})
        self._insert_html(
            f'<table width="100%" cellspacing="0" cellpadding="0"><tr>'
            f'<td style="background-color:{c.agent_bubble_bg}; padding:8px 12px; '
            f'border-left:3px solid {c.agent_bubble_border};">'
            f'<b style="color:{c.agent_bubble_text};">CadAgent</b><br>'
            f'{html}'
            f'</td></tr></table>'
        )
        self._scroll_bottom()

    def _append_tool_msg(self, iteration, name, desc, _full_result, is_error):
        info = self._record_tool(name, _full_result, is_error, desc)
        status = info["status"]
        if not self._restoring and status not in ("failed", "unknown", "observed"):
            return
        c = self._get_colors()
        color = c.status_error if status == "failed" else c.status_idle
        status_key = {"failed": "panel_bad", "unknown": "panel_unknown", "observed": "panel_observed",
                      "checked": "panel_checked"}.get(status, "panel_done")
        text = " · ".join((info["label"], t(status_key)))
        if status in ("failed", "unknown", "observed") and info["detail"]:
            text += "　" + info["detail"]
        self._insert_html(f'<div style="font-size:12px;color:{color};">{esc(text)}</div>')

    def _append_design_report(self, report: dict):
        if summarize_report(report)["state"] != "empty":
            self._publish_report(report)

    def _append_system_msg(self, text):
        c = self._get_colors()
        self._insert_html(
            f'<div style="margin:4px 0; color:{c.system_text}; font-style:italic; '
            f'font-size:12px; text-align:center;">{esc(text)}</div>'
        )
        self._scroll_bottom()

    def _insert_html(self, html):
        """Insert HTML at the end of the document with compact block margins."""
        follow = self._near_bottom()
        doc = self.chat_display.document()
        cursor = QTextCursor(doc)
        cursor.movePosition(QTextCursor.MoveOperation.End)
        start = cursor.position()
        # Qt merges adjacent standalone HTML fragments into the same last
        # paragraph. A table already supplies its own block boundaries.
        if not cursor.atBlockStart() and not html.lstrip().startswith("<table"):
            from PySide6.QtGui import QTextBlockFormat, QTextCharFormat
            cursor.insertBlock(QTextBlockFormat(), QTextCharFormat())
        cursor.insertHtml(f'<div style="margin:0; padding:0;">{html}</div>')
        self._compact_blocks_from(start)
        self._scroll_bottom(follow)

    def _compact_blocks_from(self, start_pos):
        """Set block top/bottom margins to 0 from start_pos to document end."""
        doc = self.chat_display.document()
        cur = QTextCursor(doc)
        pos = min(start_pos, max(0, doc.characterCount() - 1))
        cur.setPosition(pos)
        cur.beginEditBlock()
        while True:
            fmt = cur.blockFormat()
            if fmt.bottomMargin() > 0 or fmt.topMargin() > 0:
                fmt.setBottomMargin(0)
                fmt.setTopMargin(0)
                cur.setBlockFormat(fmt)
            if not cur.movePosition(QTextCursor.MoveOperation.NextBlock):
                break
        cur.endEditBlock()

    def _near_bottom(self):
        sb = self.chat_display.verticalScrollBar()
        return sb.maximum() - sb.value() <= 50

    def _scroll_bottom(self, follow=None):
        # Sample before the edit. An incoming report may itself be far
        # taller than the threshold for a deliberate upward scroll.
        if follow is None:
            follow = self._near_bottom()
        if follow:
            sb = self.chat_display.verticalScrollBar()
            sb.setValue(sb.maximum())

    # ---- Streaming display helpers ----

    def _start_streaming_bubble(self):
        """Create an empty agent bubble and record cursor position for replacement."""
        self._streaming_text = ""
        cursor = self.chat_display.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        self._stream_replace_start = cursor.position()
        self._append_agent_msg("")
        cursor = self.chat_display.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        self._stream_replace_end = cursor.position()
        self._bubble_active = True

    def _on_stream_chunk(self, delta_text, thread=None):
        """Accumulate streaming text and schedule a batched UI update."""
        if thread is not None and getattr(thread, "llm_seq", None) != self._llm_seq:
            return  # late event from an abandoned call (S11-R2)
        if self._loop.mode == "react" if self._loop else False:
            return
        self._streaming_text += delta_text
        if self._stream_timer is None:
            self._stream_timer = QtCore.QTimer(self)
            self._stream_timer.setSingleShot(True)
            self._stream_timer.setInterval(80)
            self._stream_timer.timeout.connect(self._update_streaming_display)
        if not self._stream_timer.isActive():
            self._stream_timer.start()

    def _update_streaming_display(self):
        """Replace the streaming bubble with current accumulated text.

        The replacement spans exactly [start, end] of the bubble. Rewriting
        to document-end used to swallow steering messages appended after the
        bubble while a turn was running (S11-R2).
        """
        if not self._streaming_text:
            return
        follow = self._near_bottom()
        doc = self.chat_display.document()
        max_pos = doc.characterCount() - 1
        start = min(self._stream_replace_start, max(0, max_pos))
        end = min(self._stream_replace_end, max(0, max_pos))
        if end < start:
            end = start
        c = self._get_colors()
        html = markdown_to_html(
            self._streaming_text,
            colors={"code_bg": c.code_bg, "code_border": c.code_border},
        )
        bubble = (
            f'<table width="100%" cellspacing="0" cellpadding="0"><tr>'
            f'<td style="background-color:{c.agent_bubble_bg}; padding:8px 12px; '
            f'border-left:3px solid {c.agent_bubble_border};">'
            f'<b style="color:{c.agent_bubble_text};">CadAgent</b><br>'
            f'{html}'
            f'</td></tr></table>'
        )
        cursor = QTextCursor(doc)
        cursor.setPosition(start)
        cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        cursor.removeSelectedText()
        cursor.insertHtml(bubble)
        self._stream_replace_end = cursor.position()
        self._compact_blocks_from(start)
        self._scroll_bottom(follow)

    def _finalize_streaming_bubble(self):
        """Final re-render of the streaming bubble after stream ends."""
        if not getattr(self, "_bubble_active", False):
            return
        if self._stream_timer and self._stream_timer.isActive():
            self._stream_timer.stop()
        if self._streaming_text:
            self._update_streaming_display()
        self._bubble_active = False

    def _remove_streaming_bubble(self):
        """Remove the streaming placeholder bubble (for tool_calls with no text)."""
        if not getattr(self, "_bubble_active", False):
            # No bubble was started for this round (ReAct mode) — removing
            # from a stale cursor position used to wipe chat history (S11-R2)
            return
        if self._stream_timer and self._stream_timer.isActive():
            self._stream_timer.stop()
        doc = self.chat_display.document()
        max_pos = doc.characterCount() - 1
        start = min(self._stream_replace_start, max(0, max_pos))
        end = min(self._stream_replace_end, max(0, max_pos))
        if end < start:
            end = start
        cursor = QTextCursor(doc)
        cursor.setPosition(start)
        cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        cursor.removeSelectedText()
        self._streaming_text = ""
        self._stream_replace_start = 0
        self._stream_replace_end = 0
        self._bubble_active = False
