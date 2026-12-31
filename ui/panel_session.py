"""Session management mixin for AgentPanel — load, switch, save, delete."""
from __future__ import annotations

from PySide6 import QtWidgets

from ui.history_events import tool_steps
from ui.strings import t

from core.token_budget import token_summary


class _PanelSessionMixin:
    """Session history management — list, switch, restore display."""

    def _refresh_session_list(self):
        sessions = self._store.list_sessions()
        combo = self.session_combo
        blocked = combo.blockSignals(True)
        try:
            combo.clear()
            combo.addItem(t("current_session"))
            idx = 0
            for s in sessions:
                session_id = s.get("session_id")
                if not isinstance(session_id, str) or not session_id:
                    continue
                summary = s.get("summary")
                created = s.get("created_at")
                title = " ".join(summary.split()) if isinstance(summary, str) else ""
                title = title[:29] + "…" if len(title) > 30 else title or t("no_summary")
                date = created[:10] if isinstance(created, str) else ""
                combo.addItem(f"{title} | {date}", session_id)
                if session_id == self._current_session_id:
                    idx = combo.count() - 1
            combo.setCurrentIndex(idx)
            self.btn_delete_session.setEnabled(idx > 0 and not self._turn_active)
        finally:
            combo.blockSignals(blocked)

    def _save_before_switch(self):
        """Keep the current history and undo stack if the store is unwritable."""
        if self._session.user_turn_count():
            saved = self._store.save_if_not_empty(self._session)
        elif self._session.code_history or self._session.parameters:
            # A manual parameter edit may precede the first chat turn.
            saved = self._store.save(self._session)
        else:
            return True
        if saved:
            return True
        self._append_system_msg(t("session_save_failed"))
        self._refresh_session_list()
        return False

    def _on_session_selected(self, index):
        if self._turn_active or self._live_threads():
            self._append_system_msg(t("cannot_switch"))
            self._refresh_session_list()
            return
        self.btn_delete_session.setEnabled(index > 0)
        if index <= 0:
            # Use the same confirmation and UI reset as the New action.
            previous = self._session
            if index == 0 and previous.user_turn_count():
                self._on_new_session()
            if self._session is previous:
                self._refresh_session_list()
            return
        session_id = self.session_combo.itemData(index)
        if not session_id or session_id == self._current_session_id:
            return
        if not self._save_before_switch():
            return

        # Loading the target can fail, e.g. a stale list entry. Do not clear
        # active parameters, snapshots or verification until it is available.
        loaded = self._store.load(session_id)
        if (loaded is None or loaded.session_id != session_id
                or not isinstance(loaded.messages, list)
                or not all(isinstance(msg, dict) for msg in loaded.messages)):
            self._append_system_msg(t("load_failed"))
            self._refresh_session_list()
            return
        self._sync_all_state(new_session_id=loaded.session_id)
        self._session = loaded
        self._current_session_id = loaded.session_id
        self._mode = loaded.last_mode

        # Sync parameters and code history from loaded session to tool stores.
        # Unconditional: a session may have code history without parameters
        # (successful code with no top-of-code definitions) — the rebuild
        # engine needs the history either way (P12.2).
        try:
            from agent.tools import set_code_history, set_param_store
            set_param_store(loaded.parameters)
            set_code_history(loaded.code_history)
        except Exception:
            pass
        if loaded.persistent_vars:
            try:
                from agent.tools import set_persistent_vars
                set_persistent_vars(loaded.persistent_vars)
            except Exception:
                pass

        self._reset_turn_state()
        self._update_undo_button_state()
        self._restore_chat_display(loaded)
        c = self._get_colors()
        turns = loaded.user_turn_count()
        msgs = loaded.message_count()
        self.status_label.setText(t("session_loaded", turns=turns, msgs=msgs))
        self.status_label.setToolTip(self.status_label.text())
        self.status_label.setStyleSheet(
            f"color:{c.status_idle}; font-size:11px; font-family:'Segoe UI', sans-serif;"
        )
        used, budget = token_summary(loaded.get_messages())
        self._update_token_label(used, budget)
        self.token_label.setToolTip("")
        self._refresh_session_list()

    def _restore_chat_display(self, session):
        self._reset_inspection(historical=True)
        self.chat_display.clear()
        reports = {}
        for report in session.design_reports:
            reports.setdefault(report["after"], []).append(report)
        rejected = {}
        for pos, text in session.rejected_replies:
            rejected.setdefault(pos, []).append(text)
        try:
            steps = tool_steps(session.messages, session.feedback)
            user_text = ""
            for index, msg in enumerate(session.messages, 1):
                role = msg.get("role")
                content = msg.get("content")
                if not isinstance(content, str):
                    content = ""
                if role == "user" and index not in session.feedback:
                    user_text = content
                    if content:
                        self._append_user_msg(content)
                elif role == "assistant" and content and (msg.get("tool_calls") or session.feedback.get(index + 1)):
                    self._record_narration(content)
                elif role == "assistant" and content:
                    batch = reports.get(index, ())
                    self._flush_narration(attach=bool(batch))
                    if any(r.get("defer_reply") is True for r in batch):
                        self._defer_reply(content)
                    elif not any(r.get("host_summary") is True for r in batch):
                        if "<tool" in content.lower():
                            from agent.react_parser import strip_tool_tags
                            content = strip_tool_tags(content)
                        if content.strip():
                            self._append_agent_msg(content)
                for step in steps.get(index, ()):
                    self._append_tool_msg(*step)
                for text in rejected.get(index, ()):
                    self._record_narration(text, rejected=True)
                for report in reports.get(index, ()):
                    self._flush_narration(attach=True)
                    historical = {**report, "historical": True}
                    historical.pop("_retry_text", None)
                    intent = report.get("intent")
                    if (user_text and report.get("host_summary") is True and not report.get("target")
                            and isinstance(intent, dict) and intent.get("stage") == "candidate"):
                        # Older sessions have no retry flag. Only copy visible
                        # user text, never a saved report field or tool message.
                        historical["_retry_text"] = user_text
                    self._append_design_report(historical)
            self._flush_narration()
        finally:
            self._finish_history()
        if self.chat_display.document().isEmpty():
            self._append_system_msg(t("history_restored"))

    def _on_delete_session(self):
        index = self.session_combo.currentIndex()
        if index <= 0:
            return

        session_id = self.session_combo.itemData(index)
        if not session_id:
            return

        if self._turn_active or self._live_threads():
            self._append_system_msg(t("cannot_delete_running"))
            return

        display_text = self.session_combo.itemText(index)
        reply = QtWidgets.QMessageBox.question(
            self, t("delete_title"),
            t("delete_body", name=display_text),
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
            QtWidgets.QMessageBox.No,
        )
        if reply != QtWidgets.QMessageBox.Yes:
            return

        is_active = session_id == self._current_session_id
        success = self._store.delete(session_id)
        if not success:
            self._append_system_msg(t("delete_failed"))
            return

        # Bug 8 fix: clean up snapshots associated with deleted session
        from core.snapshot import cleanup_session_snapshots
        cleanup_session_snapshots(session_id)

        if is_active:
            from core.session import ChatSession
            self._session = ChatSession()
            self._current_session_id = self._session.session_id
            self._sync_all_state(new_session_id=self._session.session_id)
            self._mode = "auto"
            self._reset_turn_state()
            self.chat_display.clear()
            self._reset_inspection()
            self._status_reset()
            self._update_token_label(0, 0)
            self.token_label.setToolTip("")
            self._update_undo_button_state()
            self._append_system_msg(t("session_deleted"))

        self._refresh_session_list()
