"""
AgentPanel — chat-style dock panel for CadAgent.

Thread safety model:
  - LLM API calls run in a background QThread (slow, network I/O)
  - Tool execution (exec(), FreeCAD API) runs in the main thread
  - State machine alternates between: call_llm (background) -> execute_tools (main) -> repeat
"""
from __future__ import annotations

import json
import os
import time
import traceback

import FreeCAD

from PySide6 import QtCore, QtWidgets

from agent.build_events import observing
from agent.controller import AgentController
from agent.loop import AgentLoop, LoopAction, LoopActionKind, ToolExecution
from agent.tool_defs import edit_description
from core.session import ChatSession
from core.doc_analyzer import analyze_document
from core.session_store import SessionStore
from core.llm_client import (
    LlmCancelled, call_llm_streaming, clear_llm_cancel, interrupted_result,
    request_llm_cancel,
)
from core.logger import log_info, log_warning, log_error

from ui.panel_inspection import _PanelInspectionMixin
from ui.panel_ui import _PanelUIMixin
from ui.report_state import summarize_report
from ui.panel_document import dispatch_panel_tool, document_context
from ui.panel_params import _PanelParamsMixin, feature_error_message, sync_model_history
from ui.panel_stream import _PanelStreamMixin
from ui.panel_session import _PanelSessionMixin
from ui.panel_status import _PanelStatusMixin
from ui.strings import t


class _LlmCallThread(QtCore.QThread):
    """Background thread: streams LLM API response, emits incremental chunks."""
    chunkReady = QtCore.Signal(str)
    preparing = QtCore.Signal(str)
    streamDone = QtCore.Signal(dict)
    error = QtCore.Signal(str)

    def __init__(self, messages, tools, parent=None):
        super().__init__(parent)
        self.messages = messages
        self.tools = tools
        self.usage = {}

    def run(self):
        try:
            content = ""
            tc_map = {}  # index -> {id, function: {name, arguments}}
            finish_reason = None
            announced = False

            from core.turn_stats import METRICS
            for chunk in call_llm_streaming(self.messages, tools=self.tools):
                # Providers can report cumulative fields in separate chunks.
                # Keep the latest valid value per field even on interruption.
                reported = chunk.get("usage")
                if isinstance(reported, dict):
                    for key in METRICS:
                        n = reported.get(key)
                        if type(n) is int and 0 <= n < 10**9 and (n or key == "completion_tokens"):
                            self.usage[key] = n
                if self.isInterruptionRequested():
                    raise LlmCancelled()

                choices = chunk.get("choices", [])
                if not choices:
                    continue
                choice = choices[0]
                delta = choice.get("delta", {})
                fr = choice.get("finish_reason")
                if fr:
                    finish_reason = fr

                # Text streaming
                c = delta.get("content")
                if c:
                    content += c
                    self.chunkReady.emit(c)

                # Tool calls accumulation
                for tc in (delta.get("tool_calls") or []):
                    idx = tc.get("index", 0)
                    if idx not in tc_map:
                        tc_map[idx] = {
                            "id": "",
                            "type": "function",
                            "function": {"name": "", "arguments": ""},
                        }
                    entry = tc_map[idx]
                    if tc.get("id"):
                        entry["id"] = tc["id"]
                    fn = tc.get("function", {})
                    if fn.get("name"):
                        entry["function"]["name"] += fn["name"]
                    if fn.get("arguments"):
                        entry["function"]["arguments"] += fn["arguments"]
                        name = entry["function"]["name"]
                        if not announced and name in ("apply_features", "execute_code", "verify_geometry"):
                            self.preparing.emit(name)
                            announced = True

            # Assemble final message (same format as non-streaming response)
            tool_calls = [tc_map[i] for i in sorted(tc_map)] if tc_map else []

            # Validate tool_calls arguments — truncated SSE streams leave
            # incomplete JSON that would crash in dispatch_tool().
            for tc in tool_calls:
                try:
                    json.loads(tc["function"]["arguments"])
                except (json.JSONDecodeError, KeyError):
                    self.error.emit("incomplete")
                    return

            msg: dict = {"content": content or ""}
            if tool_calls:
                msg["tool_calls"] = tool_calls
            if finish_reason is None:
                finish_reason = "tool_calls" if tool_calls else "stop"

            self.streamDone.emit({
                "choices": [{"message": msg, "finish_reason": finish_reason}], "usage": self.usage,
            })

        except LlmCancelled:
            tool_calls = [tc_map[i] for i in sorted(tc_map)] if tc_map else []
            self.streamDone.emit({**interrupted_result(content, tool_calls or None), "usage": self.usage})
        except Exception as e:
            # Transport messages can contain provider responses and URLs.
            # Only a closed category crosses the Qt signal boundary.
            if isinstance(e, TimeoutError):
                category = "timeout"
            elif isinstance(e, ConnectionError):
                category = "incomplete"
            elif getattr(e, "code", None) in (401, 403):
                category = "denied"
            elif getattr(e, "code", None) == 429:
                category = "busy"
            else:
                category = "service"
            self.error.emit(category)


class AgentPanel(QtWidgets.QDockWidget, _PanelInspectionMixin, _PanelUIMixin, _PanelStreamMixin, _PanelSessionMixin,
                 _PanelStatusMixin, _PanelParamsMixin):
    """Chat-style dock panel for CadAgent."""

    def __init__(self, parent=None):
        super().__init__("CadAgent", parent)
        self._session = ChatSession()
        self._current_session_id = self._session.session_id
        self._sync_all_state(new_session_id=self._session.session_id)
        self._controller = None
        self._loop: AgentLoop | None = None
        self._mode = "auto"
        # True between _on_send and finish/recover — gates the steering path
        self._turn_active = False
        # True while an IME composition (preedit) is active in the input box
        self._ime_preedit = False
        # All live LLM threads. The list keeps the ONLY Python references so
        # a still-running thread is never garbage-collected (Qt fatal:
        # "Destroyed while thread is still running") — S1-D1/D2.
        self._llm_threads: list = []
        # Monotonic id of the current LLM call. Events emitted by an older
        # call's thread (Stop pressed mid-stream, then send again) carry a
        # stale id and are dropped instead of polluting the new turn (S11-R2).
        self._llm_seq = 0
        self._streaming_text = ""
        self._stream_replace_start = 0
        self._stream_replace_end = 0
        self._bubble_active = False
        self._stream_timer = None
        self._theme_colors = None
        self._store = SessionStore()
        self._setup_ui()
        self._update_params_label()

    # ---- Theme ----

    def _get_colors(self):
        if self._theme_colors is None:
            from ui.theme import get_theme_colors
            self._theme_colors = get_theme_colors()
        return self._theme_colors

    def _reset_turn_state(self):
        """Reset per-turn loop and streaming state.

        Single source of truth (S3-D18): this block was copy-pasted in four
        places, and the missing per-turn reset on send caused the ReAct
        display wipe (S3-D6) — a stale _stream_replace_start deleted live
        chat content when the next turn finalized.
        """
        self._controller = None
        self._loop = None
        self._turn_active = False
        self._streaming_text = ""
        self._stream_replace_start = 0
        self._stream_replace_end = 0
        self._bubble_active = False
        if self._stream_timer and self._stream_timer.isActive():
            self._stream_timer.stop()

    # ---- Session lifecycle: unified state synchronization ----

    def _sync_all_state(self, new_session_id=None):
        """Synchronize all three state layers for a session transition.

        Clears persistent vars, param store, and snapshots in one place.
        Every lifecycle method (new, switch, delete, close) should call
        this instead of doing partial cleanup.
        """
        from agent.tools import clear_persistent_vars, set_code_history, set_param_store
        from core.snapshot import cleanup_all_snapshots, set_snapshot_session_id
        from core.token_budget import reset_provider_usage
        reset_provider_usage()
        self._review_receipt = None
        clear_persistent_vars()
        set_param_store({})
        set_code_history([])
        cleanup_all_snapshots()
        if new_session_id:
            set_snapshot_session_id(new_session_id)

    # ---- Event filter for multi-line input ----

    def eventFilter(self, obj, event):
        if obj is self.text_input:
            if event.type() in (QtCore.QEvent.Type.FocusIn, QtCore.QEvent.Type.FocusOut):
                self._focus_composer(event.type() == QtCore.QEvent.Type.FocusIn)
            if event.type() == event.Type.InputMethod:
                # Track IME composition (S3-D11): Enter while a preedit is
                # active must commit the composition, not send the message.
                self._ime_preedit = bool(event.preeditString())
                return False
            if event.type() == event.Type.KeyPress:
                if event.key() in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter):
                    if event.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier:
                        return False  # default newline behavior
                    if self._ime_preedit:
                        return False  # composing — let the IME handle the key
                    self._on_send()
                    return True  # event consumed
        return super().eventFilter(obj, event)

    # ---- State machine: send -> call LLM (bg) -> execute tools (main) -> repeat ----

    def _set_running(self, running):
        # Both click and Enter must follow the same steering queue while a
        # request is in flight. Stop disables submission until cleanup.
        self.btn_send.setEnabled(True)
        self.btn_send.setText(t("send_update" if running else "send"))
        self._update_input_hint(running)
        self.btn_stop.setEnabled(running)
        self.btn_stop.setVisible(running)
        for button in (self.btn_params, self.btn_measure, self.btn_models, self.btn_settings, self.precise_mode):
            button.setEnabled(not running)
        self.btn_suggest.setEnabled(not running)
        self.btn_process.setEnabled(not running)
        self.btn_related.setEnabled(not running)
        if running:
            self.btn_undo.setEnabled(False)
        self.btn_new_session.setEnabled(not running)
        self.session_combo.setEnabled(not running)
        self.btn_delete_session.setEnabled(not running and self.session_combo.currentIndex() > 0)
        if running:
            # Remember focus ownership so finishing a turn never steals
            # focus from elsewhere in FreeCAD (S3-D15)
            self._had_input_focus = self.text_input.hasFocus()
        else:
            if getattr(self, "_had_input_focus", False):
                self.text_input.setFocus()
            self._update_undo_button_state()

    def _on_send(self):
        text = self.text_input.toPlainText().strip()
        if not text:
            return

        # A recognized offline command must never enter the network steering queue.
        if self._local_command(text):
            return

        # Steering (S3-D7): input during a running turn is queued and
        # injected at the next LLM call boundary — not a second turn.
        if self._turn_active:
            if self._loop is not None and self._loop.queue_steering(text):
                from agent.request_scope import continued_request
                self._request_text = continued_request(self._request_text, text)
                if self._request_text == text:
                    # A replacement has no causal link to a rejected prior proposal.
                    from ui.turn_progress import TurnProgress
                    self._progress = TurnProgress()
                    self._step_offset = 0
                    self._refresh_banner()
                self._append_user_msg(text)
                self.text_input.clear()
                self._append_system_msg(t("queued"))
                self._scroll_bottom(True)
            return

        # Per-turn reset FIRST — stale streaming cursor state from a previous
        # turn (ReAct mode especially) used to delete live content (S3-D6).
        self._reset_turn_state()
        from core import config
        self._begin_activity("agent", config.MAX_ITERATIONS)
        self._request_text = text
        self._append_user_msg(text)
        self.text_input.clear()
        self._set_running(True)
        self._scroll_bottom(True)

        # Everything past this point must never leave the panel stuck with
        # all controls disabled (S1-D5): no signal would ever fire to
        # restore them.
        try:
            # Initialize controller and loop
            self._controller = AgentController(self._session)

            self._loop = AgentLoop(self._controller, document_context(), self._session.last_mode,
                                   direct=not self.precise_mode.isChecked())
            self._mode = self._session.last_mode

            self._store.save_if_not_empty(self._session)

            action = self._loop.start(text)
            self._turn_active = True
            if self._loop.local_edit:
                self._journal.mode = "local"
            self._refresh_banner()
            self._execute_action(action)
        except Exception as e:
            self._recover_after_internal_error(e)

    def _recover_after_internal_error(self, exc: Exception):
        """Restore the panel after an unexpected error inside the agent turn.

        Deliberately does NOT touch the streaming bubble via stale cursor
        state (that hazard is fixed separately in S3); it only neutralizes
        the streaming state so later finalize/remove calls are inert.
        """
        log_error(
            f"Internal error in agent turn: {type(exc).__name__}: {exc}\n"
            f"{traceback.format_exc()}"
        )
        self._turn_active = False
        self._streaming_text = ""
        self._bubble_active = False
        if self._stream_timer and self._stream_timer.isActive():
            self._stream_timer.stop()
        if self._controller is not None and self._loop is not None:
            try:
                self._finish_from_action(self._loop.abort(f"Internal error: {type(exc).__name__}: {exc}"))
                return
            except Exception:
                log_error("Recovery via _finish_from_action failed; "
                          "falling back to direct UI restore")
        try:
            self._flush_narration()
            self._append_system_msg(t("chat_internal_error"))
        except Exception:
            pass
        self._journal.finish_request("failed")
        self._turn_note = t("panel_failure")
        self._set_running(False)
        self._refresh_banner()
        self._render_activity()
        try:
            self._status_reset()
        except Exception:
            pass

    def _update_token_label(self, used: int, budget: int, trimmed: bool = False):
        """Update the token budget status label with color coding."""
        c = self._get_colors()
        ratio = used / budget if budget else 0
        if ratio > 0.9:
            color = c.token_danger
        elif ratio > 0.7:
            color = c.token_warn
        else:
            color = c.token_ok
        tag = " [trimmed]" if trimmed else ""
        self.token_label.setText(t("panel_est", used=used, budget=budget, tag=tag) if budget else "")
        self.token_label.setStyleSheet(f"color:{color}; font-size:11px;")

    def _show_turn_usage(self):
        counts = self._loop.budget
        if self._loop.local_edit:
            self.token_label.setText(t("local_usage"))
            self.token_label.setStyleSheet(f"color:{self._get_colors().token_ok}; font-size:10px;")
        reported, total = self._journal.usage.get("total_tokens", (0, 0))
        usage = t(
            "turn_usage", calls=counts.calls, extra=counts.extractions,
            reported=reported, total=f"{total:,}" if reported else "—",
        )
        layers = counts.last_layers
        self.token_label.setToolTip(usage + "\n" + t(
            "turn_layers", estimate=sum(layers.values()), **layers,
        ))

    def _execute_action(self, action: LoopAction):
        if action.kind == LoopActionKind.CALL_LLM:
            self._start_llm_call(action)
        elif action.kind == LoopActionKind.EXECUTE_TOOLS:
            if action.system_message and self._journal.entries:
                self._journal.entries[-1]["advice"] = t("chat_mode_fallback")
            self._mode = self._loop.mode
            self._run_tool_calls(action)
        elif action.kind == LoopActionKind.FINISH:
            self._finish_from_action(action)

    def _start_llm_call(self, action: LoopAction):
        """Kick off a background streaming LLM API call."""
        self._progress.request(design=bool(self._loop.intent and self._loop.intent.concept),
                               replan=bool(self._loop.intent and self._loop.intent.replanning),
                               dimensions=bool(action.extracting or self._loop.review))
        self._journal.begin_request(action.extracting, self._loop.budget.last_layers)
        self._render_activity()
        self._refresh_banner()
        self._status_set(action.status_state)
        self._mode = self._loop.mode

        # Start streaming bubble (skip for react — needs full text before display)
        if not action.extracting and self._mode != "react":
            self._start_streaming_bubble()

        self._update_token_label(action.token_used, action.token_budget, action.token_trimmed)
        self._show_turn_usage()
        clear_llm_cancel()
        thread = _LlmCallThread(action.messages, action.tools, parent=self)
        # Tag the thread with this call's sequence number; the handlers drop
        # events from any older thread (S11-R2).
        self._llm_seq += 1
        thread.llm_seq = self._llm_seq
        if not action.extracting:
            thread.preparing.connect(lambda name, t=thread: self._on_preparing(name, t))
            thread.chunkReady.connect(
                lambda delta, t=thread: self._on_stream_chunk(delta, t),
            )
        thread.streamDone.connect(
            lambda data, t=thread: self._on_stream_done(data, t),
        )
        thread.error.connect(
            lambda msg, t=thread: self._on_llm_error(msg, t),
        )
        thread.finished.connect(lambda t=thread: self._forget_thread(t))
        self._llm_threads.append(thread)
        thread.start()

    def _on_preparing(self, name, thread):
        if (self._turn_active and thread.llm_seq == self._llm_seq and self._loop
                and not self._loop.stopped):
            self._progress.preparing(name)
            self._refresh_banner()

    # ---- LLM thread lifecycle (S1-D1/D2) ----

    def _live_threads(self) -> list:
        """Threads that are still running."""
        return [thread for thread in self._llm_threads if thread.isRunning()]

    def _forget_thread(self, thread) -> None:
        """Drop a finished thread's reference (connected to finished)."""
        try:
            self._llm_threads.remove(thread)
        except ValueError:
            pass

    def _shutdown_threads(self, wait_ms: int) -> None:
        """Interrupt all live threads and wait (bounded) for them to end.

        A thread blocked inside urllib wakes on the next one-second read
        slice after the cancel flag is set (S9-B).
        """
        request_llm_cancel()
        live = self._live_threads()
        for thread in live:
            thread.requestInterruption()
        for thread in live:
            if not thread.wait(wait_ms):
                log_warning(
                    "LLM thread did not stop within "
                    f"{wait_ms}ms; it will finish in the background"
                )
                # Detach from the panel before it dies: Qt destroys parented
                # children with the parent, which would hard-abort on a
                # still-running thread (S11-R2). The filter below keeps the
                # Python reference alive until the thread ends by itself.
                thread.setParent(None)
        self._llm_threads = [
            thread for thread in self._llm_threads if thread.isRunning()
        ]

    def _on_stream_done(self, data, thread=None):
        """Streaming complete — finalize display, then route response."""
        if thread is not None and getattr(thread, "llm_seq", None) != self._llm_seq:
            return  # late event from an abandoned call (S11-R2)
        if self._controller is None:
            self._remove_streaming_bubble()
            return
        try:
            choices = data.get("choices", [])
            interrupted = data.get("interrupted") or (self._loop and self._loop.stopped)
            status = "cancel" if interrupted else "ok" if choices else "failed"
            self._journal.finish_request(status, data.get("usage"))
            self._render_activity()
            if not choices:
                self._remove_streaming_bubble()
                self._finish_from_action(LoopAction(
                    kind=LoopActionKind.FINISH, success=False,
                    summary="API returned empty response.",
                ))
                return
            # ReAct rounds stream raw <tool> XML as plain text — strip the
            # blocks so the bubble shows only prose (S3-D15)
            if self._streaming_text and "<tool" in self._streaming_text:
                from agent.react_parser import strip_tool_tags
                self._streaming_text = strip_tool_tags(self._streaming_text)

            # A completion rejected by the quality gate must not remain in
            # the chat as a final success message while the agent retries.
            has_streaming_text = bool(self._streaming_text and self._streaming_text.strip())
            previous_replies = len(self._session.rejected_replies)
            action = self._loop.handle_stream_done(data, has_streaming_text)
            rejected = (action.kind != LoopActionKind.FINISH or
                        (action.kind == LoopActionKind.FINISH and not action.success
                         and not self._loop.stopped))
            report = self._loop.design_report
            if (has_streaming_text and action.kind == LoopActionKind.FINISH and action.success and report
                    and summarize_report(report)["state"] != "verified" and action.from_stream):
                reply = self._streaming_text
                self._remove_streaming_bubble()
                self._defer_reply(reply)
            elif has_streaming_text and not rejected:
                self._finalize_streaming_bubble()
            else:
                self._remove_streaming_bubble()

            if action.kind == LoopActionKind.EXECUTE_TOOLS:
                message = choices[0].get("message") or {}
                self._record_narration(message.get("content"))
            for _, text in self._session.rejected_replies[previous_replies:]:
                self._record_narration(text, rejected=True)
            self._execute_action(action)
        except Exception as e:
            log_warning(f"Error in stream handler: {e}")
            self._remove_streaming_bubble()
            self._finish_from_action(LoopAction(
                kind=LoopActionKind.FINISH, success=False,
                summary=f"Internal error: {e}",
            ))

    def _on_llm_error(self, msg, thread=None):
        if thread is not None and getattr(thread, "llm_seq", None) != self._llm_seq:
            return  # late event from an abandoned call (S11-R2)
        self._journal.finish_request("cancel" if self._loop and self._loop.stopped else "failed",
                                     getattr(thread, "usage", None))
        self._render_activity()
        category = msg if msg in ("timeout", "incomplete", "denied", "busy") else "service"
        log_warning(f"Model request failed ({category})")
        self._remove_streaming_bubble()
        if self._controller is None:
            return
        action = self._loop.handle_error(category)
        self._execute_action(action)

    def _run_tool_calls(self, action: LoopAction):
        """Execute tools in the MAIN thread (safe for FreeCAD)."""
        try:
            executions = []
            for tc in action.tool_calls:
                if self._loop.stopped:
                    break

                fn = tc.get("function", {})
                tool_name = fn.get("name", "")
                tool_args = fn.get("arguments", "{}")
                tool_id = tc.get("id", "")

                self._tool_start = time.monotonic()
                self._progress.start(tool_name)
                self._refresh_banner()
                self.banner.repaint()
                self._status_set("executing_tool")

                desc = edit_description(tool_name, tool_args)
                if getattr(self._loop, "local_creation", False) is True:
                    desc = t("local_construction")
                elif self._loop.local_edit:
                    changes = self._loop.review.local_changes
                    fields = ", ".join(f"{k}={v:.10g}" for k, v in list(changes.items())[:4])
                    desc = fields + (" …" if len(changes) > 4 else "")
                # Keep geometry reads and camera updates on the GUI thread,
                # before the next tool or model request.
                tool_result = self._loop.tool_restriction(tool_name, tool_args)
                if tool_result:
                    self._progress.event("restricted", None)
                else:
                    track = tool_name == "apply_features" or (tool_name == "execute_code" and self._loop.intent)
                    with observing(self._build_event if track else None):
                        tool_result = dispatch_panel_tool(self._loop, tool_name, tool_args)
                is_error = tool_result.startswith("ERROR") or tool_result.startswith("FAIL")
                if is_error:
                    log_warning(f"Tool failed at iteration {self._loop.iteration}")

                # Both geometry tools can create an undo snapshot.
                self._update_undo_button_state()

                self._append_tool_msg(
                    self._loop.iteration, tool_name, desc,
                    tool_result, is_error,
                )
                if self._loop.local_edit and is_error:
                    self._append_system_msg(t("local_failed", detail=feature_error_message(tool_result)))

                executions.append(ToolExecution(
                    tool_name=tool_name, tool_args=tool_args, tool_id=tool_id,
                    description=desc, result=tool_result, is_error=is_error,
                ))

            # Sync parameters, code history and persistent vars to session
            try:
                sync_model_history(self._controller.session)
            except Exception:
                pass
            self._update_params_label()  # params changed with this tool run

            next_action = self._loop.handle_tool_results(executions)
            self._execute_action(next_action)
        except Exception as e:
            self._recover_after_internal_error(e)

    def _finish_from_action(self, action: LoopAction):
        """Agent loop complete — show results."""
        latest = self._loop.design_report if self._loop else None
        intent = (latest or {}).get("intent") or {}
        draft = bool(action.success and action.planned_count and intent.get("graph_checks") is True
                     and intent.get("stage") == "document" and latest.get("target")
                     and summarize_report(latest)["state"] == "partial")
        self._direct_draft = bool(action.success and action.draft_size)
        retry_request = not action.success and action.summary in ("intent_limit", "preflight_limit", "draft_failed")
        self._flush_narration(attach=bool(latest and summarize_report(latest)["state"] != "empty"))
        log_info(f"Agent finished: success={action.success}, iterations={action.iterations}")
        shown = t("stopped_by_user") if action.summary == "Stopped by user." else action.summary
        design_status = {
            "context_limit": "context_limit",
            "local_syntax": "local_syntax", "local_requires_plan": "local_requires_plan",
            "local_restate": "local_restate",
            "section_scope": "section_scope", "section_driver": "section_driver",
            "section_anchor": "section_anchor", "section_satisfied": "section_satisfied",
            "Max iterations reached.": "request_limit",
            "design_stalled": "design_stalled", "intent_limit": "intent_limit",
            "preflight_limit": "preflight_limit",
            "draft_failed": "draft_failed",
            "design_unconfirmed_check": "design_unconfirmed_check",
            "design_local_unconfirmed": "design_local_unconfirmed",
            "design_unknown": "design_unresolved", "design_fail": "design_discrepancy",
            "design_restored": "design_restored", "design_restore_failed": "design_restore_failed",
            "design_conflict": "design_conflict", "design_superseded": "design_superseded",
        }
        if not action.success:
            if shown.startswith("API error:"):
                key = {"API error: timeout": "chat_timeout", "API error: incomplete": "chat_incomplete",
                       "API error: denied": "chat_denied", "API error: busy": "chat_busy"}.get(shown)
                shown = t(key or "chat_service_error")
            elif shown in ("API returned a malformed or empty response.", "API returned empty response."):
                shown = t("chat_service_error")
            elif shown in ("Malformed tool batch.", "Incomplete model response.", "Incomplete tool batch."):
                shown = t("chat_incomplete")
            elif shown.startswith("Internal error:"):
                shown = t("chat_internal_error")
        progress = self._progress.report_progress()
        if latest and action.success and action.verified_count and self._loop.local_edit:
            from ui.turn_progress import section_progress
            if delta := section_progress(self._loop.review):
                progress["section_delta"] = delta
        if not latest and progress.get("finding") and not action.success and not self._step_offset:
            from ui.turn_progress import recap, recap_html
            self._insert_html(recap_html(recap(progress), self._get_colors()))
        if self._direct_draft:
            size = " × ".join(f"{dimension:.6g}" for dimension in action.draft_size)
            shown = t("draft_ready", size=size)
            if action.draft_warning:
                shown += " " + t("draft_warning")
            self._controller.session.add_assistant_message({"content": shown})
        elif action.success and (action.verified_count or action.planned_count):
            shown = (t("intent_measured", count=action.planned_count) if action.planned_count
                     else t("design_measured_complete", count=action.verified_count))
            self._controller.session.add_assistant_message({"content": shown})
        elif not action.success and action.summary in design_status:
            shown = t(design_status[action.summary])
            if action.summary == "intent_limit" and latest:
                from ui.intent_report import stopped_caption
                shown = stopped_caption(latest.get("intent"))
            self._controller.session.add_assistant_message({"content": shown})
        # One host summary per report. Keep model context unchanged.
        concise = bool(latest and (action.verified_count or action.planned_count or action.summary in (
            "design_unknown", "design_fail", "design_restored", "design_restore_failed", "intent_limit",
            "preflight_limit")))
        if not action.from_stream and not concise:
            if action.success and latest and summarize_report(latest)["state"] != "verified":
                self._defer_reply(shown)
            else:
                self._append_agent_msg(shown)
        report = None
        if latest:
            report = dict(latest, progress=progress) if progress else latest
            if retry_request:
                report = dict(report, retry_request=True)
            display = dict(report, _draft_ready=draft, _steps_shown=bool(self._step_offset))
            self._append_design_report(dict(display, _caption=shown) if concise else display)
            persisted = {**report, "after": self._session.message_count()}
            if concise:
                persisted["host_summary"] = True
            if action.success and not concise and summarize_report(report)["state"] != "verified":
                persisted["defer_reply"] = True
            self._session.design_reports.append(persisted)
        elif retry_request and (link := self._retry_link(self._request_text)):
            self._show_actions([link])
        if (not self._direct_draft and self._loop and self._loop.verification_notice
                and action.summary != "design_unconfirmed_check"):
            key, values = self._loop.verification_notice
            self._append_system_msg(t(key, **values))

        # A failed first attempt still needs a recognizable entry in the session
        # list. Avoid storing errors or internal repair feedback as its label.
        if action.success or not self._session.summary:
            first = next((m["content"] for i, m in enumerate(self._session.messages, 1)
                          if m.get("role") == "user" and i not in self._session.feedback
                          and isinstance(m.get("content"), str)), "")
            label = first.split("[image:", 1)[0].strip()[:72]
            if label or action.success:
                self._controller.session.update_summary(label or shown)

        if action.success:
            self._controller.result.success = True
            self._controller.result.summary = shown

            # The tool already framed the geometry. Leave any subsequent
            # manual camera changes alone while the model finishes.
            try:
                doc = FreeCAD.ActiveDocument
                if doc:
                    self._controller.session.update_document_state(analyze_document(doc))
            except Exception as e:
                log_warning(f"Failed to save document state: {e}")

        self._journal.finish_request("unknown")
        outcome = "finished" if action.success else "failed"
        if action.summary == "Stopped by user.":
            outcome = "cancelled"
        elif action.summary in ("design_unknown", "design_stalled", "design_unconfirmed_check") or (
                action.success and report and summarize_report(report)["state"] != "verified"):
            outcome = "incomplete"
        if any("feature_node" in entry for entry in self._journal.entries):
            from agent.tools import get_feature_editor_state
            from ui.process_graph import graph_key
            try:
                self._journal.graph_key = graph_key(get_feature_editor_state())
            except (ValueError, RuntimeError, AttributeError, ReferenceError, RecursionError):
                self._journal.graph_key = None
        self._journal.archive(self._session, outcome)
        if not self._store.save_if_not_empty(self._session) and self._session.user_turn_count():
            self._append_system_msg(t("session_save_failed"))

        self._status_timer.stop()
        total_elapsed = time.time() - self._loop.start_time if self._loop else 0
        elapsed_str = self._format_elapsed(total_elapsed)
        if self._loop:
            self._show_turn_usage()
        if action.summary == "Stopped by user.":
            self._status_finish(False, t("status_interrupted", elapsed=elapsed_str))
        elif retry_request:
            self._status_finish(None, t("chat_elapsed", elapsed=elapsed_str))
        elif outcome == "incomplete":
            self._status_finish(None, t("chat_elapsed" if draft else "status_unverified", elapsed=elapsed_str))
        elif action.success:
            self._status_finish(True, t("status_done", elapsed=elapsed_str))
        else:
            self._status_finish(False, t("status_failed", elapsed=elapsed_str))

        self._turn_active = False
        self._set_running(False)
        self._failed_action = outcome == "failed" and bool(self._journal.entries)
        self._update_params_label()
        if action.summary == "Stopped by user.":
            self._turn_note = t("panel_cancel")
        elif not report:
            if outcome == "incomplete":
                self._turn_note = t("panel_no_pass")
            elif not action.success:
                self._turn_note = t("panel_failure")
            elif not self._direct_draft and any(entry["status"] == "failed" for entry in self._journal.entries):
                self._turn_note = t("panel_no_pass")
        self._poll_inspection()
        self._refresh_banner()
        self._render_activity()
        self._refresh_session_list()

    def _on_chat_anchor(self, url):
        """Open http/https chat links in the system browser (S3-D15).

        Other schemes (file:, javascript:...) are ignored — links were
        previously rendered blue but did nothing on click.
        """
        from PySide6.QtGui import QDesktopServices
        url_str = url.toString() if hasattr(url, "toString") else str(url)
        if url_str.startswith("reply:"):
            key = url_str[6:]
            if key.isascii() and key.isdecimal() and len(key) < 10 and int(key) < len(self._reply_notes):
                self._open_note(self._reply_notes[int(key)])
        elif url_str.startswith("trail:"):
            key = url_str[6:]
            if key.isascii() and key.isdecimal() and len(key) < 10:
                self._toggle_steps(int(key))
        elif url_str.startswith("revise:"):
            key = url_str[7:]
            if key.isascii() and key.isdecimal() and len(key) < 10 and int(key) < len(self._retry_requests):
                self._edit_request(self._retry_requests[int(key)])
        elif url_str.startswith("checks:"):
            key = url_str[7:]
            if key.isascii() and key.isdecimal() and len(key) < 10 and int(key) < len(self._reports):
                self.pages.setCurrentIndex(1)
                self.report_combo.setCurrentIndex(int(key))
        elif url_str.startswith(("http://", "https://")):
            QDesktopServices.openUrl(url)

    # ---- Event handlers ----

    def _on_stop(self):
        self.btn_send.setEnabled(False)
        self.btn_stop.setEnabled(False)
        request_llm_cancel()
        if self._loop:
            self._loop.request_stop()
        self._progress.phase = "stop"
        self._refresh_banner()
        for thread in self._live_threads():
            thread.requestInterruption()
        self._status_set("stopping")

    def _on_new_session(self):
        if self._turn_active or self._live_threads() or getattr(self, "_local_running", False):
            self._append_system_msg(t("panel_busy_doc"))
            return
        # Confirm before discarding the view of a session with real turns
        # (it is saved and stays in the session list) — S3-D14
        if self._session.user_turn_count() > 0:
            from PySide6 import QtWidgets
            reply = QtWidgets.QMessageBox.question(
                self, t("new_session_title"),
                t("new_session_body"),
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
                QtWidgets.QMessageBox.No,
            )
            if reply != QtWidgets.QMessageBox.Yes:
                return
        if not self._save_before_switch():
            return
        # Stop the running threads. Stale streamDone / chunkReady events
        # from those threads are dropped by the per-call sequence guard
        # (S11-R2); a bound-method disconnect no longer matches the lambda
        # connections used since then.
        if self._loop:
            self._loop.request_stop()
        request_llm_cancel()
        self._llm_seq += 1
        self._shutdown_threads(3000)
        self._session = ChatSession()
        self._current_session_id = self._session.session_id
        self._sync_all_state(new_session_id=self._session.session_id)
        self._reset_turn_state()
        self.chat_display.clear()
        self._reset_inspection()
        self._update_token_label(0, 0)
        self.token_label.setToolTip("")
        self._status_reset()
        self._set_running(False)
        self._refresh_session_list()

    def _on_attach_image(self):
        """Open file dialog to select an image, copy to uploads, insert reference."""
        from PySide6 import QtWidgets
        import shutil
        from datetime import datetime

        file_path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            t("select_image"),
            "",
            t("image_filter")
        )
        if not file_path:
            return

        from core.paths import subdir
        uploads_dir = subdir("uploads")

        ext = os.path.splitext(file_path)[1]
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        dest_name = f"{timestamp}{ext}"
        dest_path = os.path.join(uploads_dir, dest_name)
        shutil.copy2(file_path, dest_path)

        current_text = self.text_input.toPlainText()
        marker = f" [image: {dest_path}]"
        self.text_input.setPlainText(current_text + marker)

        self._append_system_msg(t("attached", name=dest_name))

    def _on_mark(self):
        """Insert the current 3D selection into the input (Phase 8.2)."""
        from agent.annotate import read_selection_marks
        text = read_selection_marks()
        if not text:
            self._append_system_msg(t("mark_empty"))
            return
        current = self.text_input.toPlainText().rstrip()
        merged = f"{current}\n{text}" if current else text
        self.text_input.setPlainText(merged)
        from PySide6.QtGui import QTextCursor
        self.text_input.moveCursor(QTextCursor.End)

    def _update_undo_button_state(self):
        """Enable/disable undo button based on snapshot availability."""
        from agent.document_edit import active_kind
        from core.snapshot import has_snapshot
        self.btn_undo.setEnabled(not self._turn_active and has_snapshot() and not active_kind())

    def _on_settings(self):
        from ui.settings_dialog import SettingsDialog
        SettingsDialog(parent=self).exec()

    def closeEvent(self, event):
        # Interrupt and (bounded) wait for LLM threads first — destroying a
        # running QThread is a hard Qt abort (S1-D1).
        self._shutdown_threads(5000)
        self._store.save_if_not_empty(self._session)
        from core.snapshot import cleanup_all_snapshots
        cleanup_all_snapshots()
        super().closeEvent(event)
