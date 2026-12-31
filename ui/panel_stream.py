"""Streaming display and chat bubble helpers for AgentPanel."""
from __future__ import annotations

import re

from PySide6 import QtCore
from PySide6.QtGui import QTextCursor

from ui.chat_renderer import esc, markdown_to_html
from ui.report_state import summarize_report
from ui.strings import t


_TOOL_MARKUP = re.compile(
    r"<(?P<tag>tools?|tool_calls?|tool_results?|function_call|arguments|parameters)\b"
    r"(?:[^<>]*?/\s*>|[^<>]*>.*?(?:</(?P=tag)\s*>|\Z)|[^<>]*\Z)",
    re.IGNORECASE | re.DOTALL,
)


def _display_prose(text):
    """Display only assistant prose. Never read tool arguments or result messages."""
    if not isinstance(text, str):
        return ""
    if "<" in text:
        from agent.react_parser import strip_tool_tags
        text = _TOOL_MARKUP.sub("", strip_tool_tags(text))
    return text.strip()


class _PanelStreamMixin:
    """Chat display helpers and streaming bubble management."""

    # ---- Chat display helpers ----

    def _record_narration(self, text, *, rejected=False):
        """Preserve text accompanying a tool call, without treating it as a verdict."""
        prose = _display_prose(text)
        if not prose:
            return
        if rejected:
            self._narration.append(t("chat_rejected") + "\n" + prose)
            return  # Only inside the explicitly opened transcript, never an inline claim.
        self._narration.append(prose)
        if (getattr(self, "_restoring", False) is True or
                getattr(self, "_turn_active", False) is True and self._loop
                and (self._loop.intent or self._loop.review)):
            return  # Plans may contain unverified claims. Keep the full text one click away.
        # Keep an initial plan or assumptions visible. Brief transitions and
        # later attempts share a single full-text link at the end of the turn.
        if len(self._narration) != 1 or not ("\n" in prose or any(c.isdigit() for c in prose) or len(prose) > 80):
            return
        preview = "\n".join(prose.splitlines()[:10])[:400]
        if len(preview) < len(prose):
            preview += "…"
        c = self._get_colors()
        self._insert_html(
            f'<table width="100%" cellspacing="0" cellpadding="0"><tr>'
            f'<td style="padding:8px 6px;color:{c.text}">'
            f'<span style="color:{c.status_idle};font-size:12px">{esc(t("chat_process"))}</span><br>'
            f'{esc(preview)}</td></tr></table>')

    def _flush_narration(self, *, attach=False):
        """Publish one immutable snapshot, independent of any deferred final reply."""
        if not self._narration:
            return
        count = len(self._narration)
        index = len(self._reply_notes)
        lines = [f"{i}. {text}" for i, text in enumerate(self._narration, 1)]
        self._reply_notes.append(t("chat_process") + "\n\n" + "\n\n".join(lines))
        self._narration.clear()
        if attach and self._note_to_link is None:
            self._note_to_link = index
            return
        c = self._get_colors()
        self._insert_html(
            f'<table width="100%" cellspacing="0" cellpadding="0"><tr>'
            f'<td style="padding:4px 6px;font-size:13px">'
            f'<a style="color:{c.button_primary}" href="reply:{index}">'
            f'{esc(t("chat_full_reply", count=count))} ›</a></td></tr></table>')

    def _append_user_msg(self, text):
        self._flush_narration()
        self.chat_display.next_request(compact=not getattr(self, "_bubble_active", False))
        c = self._get_colors()
        body = esc(text.strip())
        width = self.chat_display.fontMetrics().horizontalAdvance(text.strip())
        compact = width <= 200 and "\n" not in text
        padding = "" if compact else ' width="12%"'
        size = f' width="{width + 28}"' if compact else ""
        self._insert_html(
            f'<table width="100%" cellspacing="0" cellpadding="0"><tr><td{padding}></td>'
            f'<td{size} style="padding:12px 12px;color:{c.text}">{body}</td>'
            '</tr></table>', decoration="user"
        )

    def _agent_html(self, text):
        c = self._get_colors()
        body = markdown_to_html(text, colors={"code_bg": c.code_bg, "code_border": c.code_border})
        return (f'<table width="100%" cellspacing="0" cellpadding="0"><tr>'
                f'<td style="padding:10px 6px;color:{c.text}">{body}</td></tr></table>')

    def _append_agent_msg(self, text):
        if text:
            self._insert_html(self._agent_html(text))

    def _append_tool_msg(self, iteration, name, desc, _full_result, is_error):
        # Keep all tool attempts in Activity. The host verdict remains in chat.
        self._record_tool(name, _full_result, is_error, desc)

    def _append_design_report(self, report: dict):
        if summarize_report(report)["state"] != "empty":
            self._publish_report(report)

    def _append_system_msg(self, text):
        c = self._get_colors()
        self._insert_html(
            f'<div style="margin:4px 0; color:{c.system_text}; '
            f'font-size:12px; text-align:center;">{esc(text)}</div>'
        )
        self._scroll_bottom()

    def _show_steps(self, rows):
        if rows:
            follow = self._near_bottom()
            self.chat_display.append_steps(rows)
            self._scroll_bottom(follow)

    def _toggle_steps(self, index):
        change = self.chat_display.toggle_steps(index)
        if change and self._turn_active:
            self._refresh_banner()
        if change and getattr(self, "_bubble_active", False):
            # An earlier turn changed length while the latest reply was streaming.
            end, delta = change
            if end <= self._stream_replace_start:
                self._stream_replace_start += delta
                self._stream_replace_end += delta

    def _insert_html(self, html, *, decoration=None):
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
        if decoration:
            self.chat_display.decorate(start, decoration)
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
        # Insert only on the first text chunk, never an empty bubble.
        self._stream_replace_end = self._stream_replace_start
        self._bubble_active = True

    def _on_stream_chunk(self, delta_text, thread=None):
        """Accumulate streaming text and schedule a batched UI update."""
        if thread is not None and getattr(thread, "llm_seq", None) != self._llm_seq:
            return  # late event from an abandoned call (S11-R2)
        if self._loop.mode == "react" if self._loop else False:
            return
        self._streaming_text += delta_text
        if self._loop and self._loop.intent:
            # Keep the stream for the final response, but never flash a claim
            # of success before the host has accepted the design.
            return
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
        prose = _display_prose(self._streaming_text)
        bubble = self._agent_html(prose) if prose else ""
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
