"""Per-panel activity, host evidence, and local-only review actions."""
from __future__ import annotations

from html import escape
import time

import FreeCAD
from PySide6 import QtCore, QtWidgets

from ui.design_report import render_design_report
from ui.evidence_watch import EvidenceWatch, marked_request
from ui.local_reading import Reading, reading_summary
from ui.report_state import summarize_report
from ui.run_journal import Journal
from ui.strings import t
from ui.tool_feedback import tool_feedback
from ui.turn_progress import TurnProgress, document_lines, recap, recap_html, rollback_reason, step_rows


def _status(report):
    if not isinstance(report, dict) or not isinstance(report.get("_reading"), Reading):
        return summarize_report(report)
    entry = report["_reading"]
    kind, title = entry.state, entry.title
    detail = t("read_obs" if kind == "observed" else "read_only_report")
    if report.get("historical"):
        kind, title = "historical", t("design_historical")
    elif report.get("stale"):
        kind, title, detail = "stale", t("read_update"), t("gap_stale")
    return dict(state=kind, title=title, detail=detail, total=0 if entry.state == "observed" else 1)


def _detach(watch):
    try:
        FreeCAD.removeDocumentObserver(watch)
    except (RuntimeError, ReferenceError, AttributeError):
        pass


class _PanelInspectionMixin:
    def _setup_inspection(self):
        from ui.inspection_view import InspectionView
        self._locator = InspectionView()
        self.destroyed.connect(lambda *_args, loc=self._locator: loc.clear())
        self.visibilityChanged.connect(self._on_dock_visibility)
        self._watch = EvidenceWatch()
        FreeCAD.addDocumentObserver(self._watch)
        self.destroyed.connect(lambda *_args, watch=self._watch: _detach(watch))
        self._inspection_timer = QtCore.QTimer(self)
        self._inspection_timer.setInterval(350)
        self._inspection_timer.timeout.connect(self._poll_inspection)
        self._reset_inspection()
        self.pages.currentChanged.connect(self._on_page)
        self._inspection_timer.start()

    def _reset_inspection(self, historical=False):
        self._clear_location()
        self._watch.reset()
        self._watch_index = None
        self._active_doc_id = None
        self._reports = []
        self.chat_display.reset_steps()
        self._reply_notes = []
        self._retry_requests = []
        self._narration = []
        self._note_to_link = None
        self.views.setCurrentWidget(self.pages)
        self.btn_details.hide()
        self._draft_index = None
        self._request_text = ""
        self._restoring = historical
        self._direct_draft = False
        self._journal = Journal("history" if historical else "empty")
        self._failed_action = False
        self._progress = TurnProgress()
        self._step_offset = 0
        self.token_label.clear()
        self.token_label.setToolTip("")
        self._status_reset()
        self._tool_start = None
        self._turn_note = ""
        self.report_combo.clear()
        self.pages.setCurrentIndex(0)
        self.params_label.clear()
        self._finish_history_display()

    def _finish_history_display(self):
        self._update_params_label()
        self._refresh_banner()
        self._select_report(self.report_combo.currentIndex())
        self._render_activity()

    def _finish_history(self):
        self._restoring = False
        self._finish_history_display()

    def _begin_activity(self, mode="agent", limit=0):
        self._flush_narration()
        self._clear_location()
        self._poll_inspection()
        self._note_to_link = None
        self.views.setCurrentWidget(self.pages)
        self.btn_details.hide()
        self.chat_display.end_steps()
        self._journal = Journal(mode, limit)
        self._direct_draft = False
        self._failed_action = False
        self._progress = TurnProgress()
        self._step_offset = 0
        self._draft_index = None
        self.btn_suggest.hide()
        self._tool_start = None
        self._request_text = ""
        self._turn_note = ""
        self.pages.setCurrentIndex(0)
        if mode == "local":
            self.token_label.setText(t("local_usage"))
            self.token_label.setToolTip(t("panel_local"))
            self._tool_start = time.monotonic()
        self._render_activity()
        self._refresh_banner()

    def _record_tool(self, name, result, is_error, desc=""):
        feedback = tool_feedback(name, result, is_error, desc)
        elapsed = time.monotonic() - self._tool_start if self._tool_start is not None else None
        self._tool_start = None
        self._journal.tool(feedback, elapsed)
        if name == "apply_features" and not self._restoring:
            from ui.process_graph import failed_node
            self._journal.entries[-1]["feature_node"] = failed_node(result) if is_error else ""
        if not self._restoring:
            self._render_activity()
            if self._turn_active:
                self._progress.finish(name, result, feedback["status"])
                # Append completed dispatches outside the stream and transaction.
                steps = self._progress.steps[self._step_offset:]
                if name == "execute_code" and self._loop and getattr(self._loop.intent, "direct", False):
                    # A first-pass draft already has a measured caption. On a
                    # retry keep the outcome alongside the earlier failed attempt.
                    if not self._progress.retry:
                        steps = [s for s in steps if s["kind"] != "edit" or s.get("fields")]
                self._show_steps(step_rows(steps))
                self._step_offset = len(self._progress.steps)
                self._refresh_banner()
        return feedback

    def _build_event(self, stage, detail):
        self._progress.event(stage, detail)
        # OCC runs on the GUI thread. A synchronous repaint is enough here.
        # Never pump incoming GUI events inside an open document transaction.
        if self.pages.currentIndex() == 0 and self._turn_active:
            self._refresh_banner()
            self.banner.repaint()

    def _open_process(self):
        if self._turn_active or getattr(self, "_local_running", False):
            return
        from ui.process_dialog import ProcessDialog
        from agent.tools import get_feature_editor_state
        try:
            state = get_feature_editor_state()
        except (ValueError, RuntimeError, AttributeError, ReferenceError, RecursionError):
            state = None
        self._exec_dialog(ProcessDialog(self, state, self._journal))

    def _open_history(self):
        from ui.usage_dialog import UsageDialog
        self._exec_dialog(UsageDialog(self, self._session.turn_stats))

    @staticmethod
    def _exec_dialog(dialog):
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    def _open_activity(self):
        self._clear_location()
        self.views.setCurrentWidget(self.activity)
        self._refresh_banner()
        self._render_activity(top=True)
        self.btn_back.setFocus()

    def _close_activity(self):
        self.views.setCurrentWidget(self.pages)
        self._refresh_banner()
        self._poll_inspection()
        self.pages.currentWidget().setFocus()

    def _on_dock_visibility(self, visible):
        if not visible:
            self._clear_location()
        elif hasattr(self, "_restoring"):
            self._poll_inspection()

    def _on_page(self, index):
        self._refresh_banner()
        if index != 1:
            self._clear_location()
        self._poll_inspection()

    def _on_activity_link(self, url):
        if url.toString() == "usage:toggle":
            self._journal.show_usage = not self._journal.show_usage
        elif url.scheme() == "step" and url.path().isascii() and url.path().isdecimal() and len(url.path()) <= 8:
            self._journal.toggle(int(url.path()))
        else:
            return
        self._render_activity(keep=True)

    def _render_activity(self, *, top=False, keep=False):
        journal = self._journal
        if self._restoring or self.views.currentWidget() != self.activity:
            return
        bar = self.steps_display.verticalScrollBar()
        pos, follow = bar.value(), bar.maximum() - bar.value() <= 24
        self.steps_display.setHtml(journal.html(self._get_colors()))
        bar.setValue(0 if top else bar.maximum() if follow and not keep else pos)

    def _poll_inspection(self):
        if self._restoring:
            return
        doc = FreeCAD.ActiveDocument
        doc_id = (doc.Name, doc.Uid) if doc else None
        changed = doc_id != self._active_doc_id
        if changed:
            self._active_doc_id = doc_id
            if not (self._turn_active or getattr(self, "_local_running", False)):
                self._update_undo_button_state()
                self._update_params_label()
        if self._watch_index is not None and self._watch.stale(FreeCAD):
            self._invalidate_evidence()
        elif changed:
            self._refresh_banner()

    def _invalidate_evidence(self):
        self._clear_location()
        if self._watch_index is not None:
            at = self._watch_index
            self._reports[at]["stale"] = True
            if not (self._turn_active or getattr(self, "_local_running", False)):
                if not self._direct_draft:
                    self._status_finish(None, t("gap_stale"))
                self._update_params_label()
            self._watch_index = None
            self._watch.reset()
            self.report_combo.setItemText(at, self._report_title(at))
            if self.report_combo.currentIndex() == at:
                self._select_report(at)
        self._refresh_banner()

    def _banner(self, title, detail, color, label=""):
        self.model_status.setText(title)
        self.model_detail.setText(detail)
        self.model_status.setToolTip(detail)
        show_detail = self.pages.currentIndex() != 0 or (
            self._turn_active and not self.chat_display.shows_last_step(detail))
        self.model_detail.setVisible(bool(detail) and show_detail)
        self.model_label.setVisible(bool(label) and self.pages.currentIndex() != 0)
        self.model_label.setText(label if self.pages.currentIndex() != 0 else "")
        self.model_label.setToolTip(escape(label))
        c = self._get_colors()
        self.banner.setStyleSheet(
            f"QFrame#ModelState {{ background:{c.preview_bg}; border-radius:7px; }}"
            f"QLabel#StatusTitle {{color:{color};font-size:14px;font-weight:600;}}"
        )
        self.result_badge.setText(title)
        self.result_badge.setToolTip(detail)
        self.result_badge.setStyleSheet(
            f"QLabel#ResultBadge {{color:{color};font-size:12px;font-weight:600;"
            f"background:{c.preview_bg};border-radius:5px;padding:4px 8px;}}")
        self.banner.layout().activate()

    def _refresh_banner(self):
        c = self._get_colors()
        details = self.views.currentWidget() == self.activity
        # Keep navigation fixed. The single status strip belongs to the visible page.
        parent = self.activity if details else self.pages.currentWidget()
        if self.banner.parentWidget() is not parent:
            parent.layout().insertWidget(0, self.banner)
        failure = self._failed_action or self._turn_note == t("panel_failure")
        self.btn_details.setVisible(not details and failure)
        self.input_keys.setVisible(not details and not failure and not self._turn_active and
                                   not self._reports and self.chat_display.document().isEmpty())
        self.working.setVisible(self._turn_active and not details)
        if details:
            self.result_badge.hide()
            self.banner.show()
            self._banner(t("panel_steps"), "", c.status_idle)
            return
        current = FreeCAD.ActiveDocument
        checking = self.pages.currentIndex() == 1
        index = self.report_combo.currentIndex() if checking else len(self._reports)-1
        selected = self._reports[index] if 0 <= index < len(self._reports) else {}
        label = current.Label if current and selected.get("target") and not selected.get("historical") else ""
        state = _status(selected)
        kind = state["state"]
        self.pages.setTabToolTip(1, state["detail"])
        chat_idle = self.pages.currentIndex() == 0 and not self._turn_active
        self.banner.setVisible(not chat_idle)
        self.result_badge.setVisible(chat_idle and not self._direct_draft
                                     and (bool(self._turn_note) or kind != "empty"))
        if self._turn_active:
            self._banner(*self._progress.live(), c.button_primary)
            return
        if self._turn_note and kind != "restore_failed" and not checking:
            detail = ""
            color = c.status_error if self._turn_note == t("panel_failure") else c.token_warn
            self._banner(self._turn_note, detail, color, label)
            return
        if kind == "empty":
            detail = t("panel_no_evidence" if current else "panel_no_doc")
            self._banner(t("panel_none"), detail, c.status_idle, label)
            return
        color = {"verified": c.status_success, "partial": c.token_warn, "failed": c.status_error,
                 "observed": c.button_primary, "compared": c.button_primary,
                 "restored": c.status_error, "restore_failed": c.status_error}.get(kind, c.status_idle)
        detail = t("panel_history") if kind == "historical" else state["detail"]
        if self._watch_index == index and self._watch.pin and current:
            obj = current.getObject(self._watch.pin.name)
            if obj:
                label = obj.Label
                rev = self._reports[-1].get("revision")
                if type(rev) is int and rev > 0 and kind not in ("restored", "restore_failed"):
                    label = t("panel_rev", n=rev) + " · " + label
        if (self.pages.currentIndex() == 0 and self._reports[-1].get("retry_request") is True
                and kind in ("failed", "partial") and not self._reports[-1].get("target")):
            self._banner(t("panel_unpublished"), detail, c.status_error)
        elif (self.pages.currentIndex() == 0 and kind == "partial"
                and self._reports[-1].get("_draft_ready") is True):
            self._banner(t("intent_draft"), detail, c.button_primary)
        else:
            self._banner(state["title"], detail, color, label)

    def _report_title(self, index):
        report = self._reports[index]
        state = _status(report)
        revision = report.get("revision")
        title = f'{index + 1}　' + state["title"]
        if type(revision) is int and revision > 0:
            title += " · " + t("design_revision", revision=revision)
        return title

    def _publish_report(self, report):
        # Maintain display-only copies. Neither history nor the status widgets are
        # allowed to write into the agent's session or promote a previously rejected edit.
        item = dict(report)
        if self._reports and not self._reports[-1].get("historical"):
            self._reports[-1]["historical"] = True
            self.report_combo.setItemText(len(self._reports) - 1, self._report_title(len(self._reports) - 1))
        index = len(self._reports)
        self._reports.append(item)
        live = None
        self._watch.reset()
        self._watch_index = None
        self._turn_note = ""
        if item.get("historical"):
            item.pop("_request", None)
        else:
            review = self._loop.review if self._loop and self._turn_active else None
            intent = getattr(self._loop, "intent", None) if self._turn_active else None
            live = review.live if review else None
            if intent and intent.live:
                live = intent.live
            target = item.get("target")
            identity = ""
            if live and not item.get("restored"):
                identity = live.get("identity")
            if item.get("restored") and live:
                target, identity = live.get("target"), live.get("identity")
            if target and not item.get("restore_failed"):
                self._watch.bind(FreeCAD, target, identity)
                if self._watch.dirty:
                    item["stale"] = True
                else:
                    self._watch_index = index
            elif not target and _status(item)["state"] == "verified":
                item["stale"] = True
            if intent and intent.request == self._request_text:
                item["_request"] = self._request_text
            elif review and not item.get("stale") and review.text == self._request_text:
                item["_request"] = self._request_text
                self._draft_index = index
        with QtCore.QSignalBlocker(self.report_combo):
            self.report_combo.addItem(self._report_title(index))
            self.report_combo.setCurrentIndex(index)
        if not self._restoring:
            self._select_report(index)
            self._refresh_banner()

        if isinstance(item.get("_reading"), Reading):
            return
        state = _status(item)
        past = state["state"] == "historical"
        draft = state["state"] == "partial" and item.get("_draft_ready") is True
        text = "" if past else item.get("_caption", "")
        if past:
            # Keep warnings when replaying a turn without asserting that a
            # previously checked object is still valid in the active document.
            prior = summarize_report(dict(item, historical=False))
            if prior["state"] == "restored":
                text = t("design_rejected")
            elif prior["state"] in ("failed", "partial", "stale", "restore_failed"):
                text = prior["title"]
            elif item.get("host_summary") is True:
                text = prior["detail"]
        elif state["state"] in ("stale", "restore_failed"):
            text = state["title"]
        elif draft:
            text = t("intent_invite")
        elif self._note_to_link is not None and not text and state["state"] == "partial":
            text = t("intent_hypothesis" if item.get("intent") and state["state"] == "partial" else "read_partial")
        c = self._get_colors()
        link = escape(t("design_historical" if past else "chat_report"))
        style = f"color:{c.button_primary};text-decoration:none;font-weight:600"
        links = [f'<a style="{style}" href="checks:{index}">{link}</a>']
        request = item.get("_retry_text") if past else item.get("_request") if item.get("retry_request") else None
        if request and (retry := self._retry_link(request)):
            links.insert(0, retry)
        if self._note_to_link is not None:
            links.append(f'<a style="{style}" href="reply:{self._note_to_link}">'
                         f'{escape(t("intent_notes" if draft or item.get("retry_request") else "read_agent"))}</a>')
            self._note_to_link = None
        # Keep multiple actions together on narrow docks, including restored turns.
        body = (f'<tr><td style="padding:7px 0;color:{c.text}">{escape(text)}</td></tr>' if text else "")
        from ui.intent_report import concept_lines
        verdict = prior["state"] if past else state["state"]
        published = bool(item.get("target") and verdict in ("partial", "verified"))
        lines = []
        if published and not past:
            lines = concept_lines(item.get("intent")) or document_lines(live, item)
        if verdict in ("stale", "restored", "restore_failed"):
            rows = rollback_reason(item) if verdict == "restored" and not past else []
            if rows and item.get("_steps_shown") and rows[-1] in step_rows(self._progress.steps):
                rows = []
        else:
            progress = item.get("progress")
            if isinstance(progress, dict) and (past or not self._turn_active or not item.get("_steps_shown")):
                self._show_steps(step_rows(progress.get("steps")))
            rows = recap(progress, lines, past=past, published=published, steps_shown=True)
        self.chat_display.end_steps()
        if rows:
            self._insert_html(recap_html(rows, c), decoration="result")
        if body:
            self._insert_html(f'<table width="100%" cellspacing="0" cellpadding="0">{body}</table>')
        self._show_actions(links)

    def _show_actions(self, links):
        cells = "".join(f'<td valign="middle" style="padding:8px 18px 13px 10px;font-size:13px">{link}</td>'
                        for link in links)
        self._insert_html(f'<table cellspacing="0" cellpadding="0"><tr>{cells}</tr></table>',
                          decoration="actions")

    def _retry_link(self, request):
        # Transient image attachments and selections cannot be restored from text.
        if not isinstance(request, str) or not request or "[image:" in request.lower() or "[mark" in request.lower():
            return ""
        index = len(self._retry_requests)
        self._retry_requests.append(request)
        return (f'<a style="color:{self._get_colors().button_primary};text-decoration:none;font-weight:600" '
                f'href="revise:{index}">{escape(t("panel_revise"))}</a>')

    def _edit_request(self, request):
        if self._turn_active or getattr(self, "_local_running", False):
            return
        self.pages.setCurrentIndex(0)
        if self.text_input.toPlainText() or getattr(self, "_ime_preedit", False):
            self.draft_hint.show()
        else:
            self.text_input.setPlainText(request)
            cursor = self.text_input.textCursor()
            cursor.movePosition(cursor.MoveOperation.End)
            self.text_input.setTextCursor(cursor)
        self.text_input.setFocus()

    def _defer_reply(self, text):
        self._flush_narration(attach=True)
        if not text:
            return
        if self._note_to_link is None:
            self._note_to_link = len(self._reply_notes)
            self._reply_notes.append(text)
        else:
            # Keep the final reply and all accompanying notes behind one
            # link, separate from host measurements and the provider history.
            i = self._note_to_link
            self._reply_notes[i] = text + "\n\n" + self._reply_notes[i]

    def _open_note(self, text):
        dialog = QtWidgets.QDialog(self)
        dialog.setWindowTitle(t("read_agent_title"))
        layout = QtWidgets.QVBoxLayout(dialog)
        display = QtWidgets.QTextBrowser()
        display.setPlainText(text)
        layout.addWidget(display)
        dialog.resize(440, 320)
        dialog.exec()
        dialog.deleteLater()

    def _clear_location(self):
        self._locator.clear()
        restore_order = getattr(self, "_related_rows", ())
        self._related_rows = ()
        self.btn_clear_highlight.setEnabled(False)
        self.locate_hint.clear()
        self.locate_hint.hide()
        if restore_order:
            self._render_checks(self.report_combo.currentIndex())

    def _location_result(self, text, active):
        self.locate_hint.setText(text)
        self.locate_hint.setVisible(bool(text))
        self.btn_clear_highlight.setEnabled(bool(active or self._related_rows))

    def _current_check(self):
        self._poll_inspection()
        index = self.report_combo.currentIndex()
        if (self._turn_active or getattr(self, "_local_running", False)
                or self.pages.currentIndex() != 1 or self.views.currentWidget() != self.pages or not self.isVisible()
                or index != self._watch_index or index != len(self._reports) - 1):
            return None
        report = self._reports[index]
        return report if self._can_link(report, index) else None

    def _can_link(self, report, index):
        return (index == self._watch_index and _status(report)["state"] in ("verified", "failed", "partial")
                and not any(report.get(key) for key in ("_reading", "historical", "stale", "restored", "restore_failed")))

    def _on_geometry_link(self, url):
        from ui.inspection_view import linkable_rows
        action, index = url.scheme(), url.path()
        if action not in ("highlight", "locate") or not index.isascii() or not index.isdecimal() or len(index) > 6:
            return
        report = self._current_check()
        if not report or int(index) not in linkable_rows(report):
            return
        self._locator.clear()
        faces = self._locator.highlight(report, self._watch, int(index), fit=action == "locate")
        self._location_result(self._locator.message, faces)

    def _find_selected(self):
        report = self._current_check()
        if report:
            self._locator.clear()
            self._related_rows = self._locator.related(report, self._watch)
            count = len(self._related_rows)
            self._render_checks(self.report_combo.currentIndex())
            self._location_result(t("view_found", count=count) if count else self._locator.message, count)

    def _select_report(self, index):
        self._clear_location()
        self._render_checks(index)
        if self.pages.currentIndex() == 1 and not self._restoring:
            self._refresh_banner()

    def _render_checks(self, index):
        from ui.inspection_view import linkable_rows
        valid = 0 <= index < len(self._reports)
        self.report_combo.setVisible(valid and len(self._reports) > 1)
        report = self._reports[index] if valid else {}
        state = _status(report)["state"]
        self.btn_request.setVisible(bool(report.get("_request")))
        self.btn_suggest.setVisible(index == self._draft_index and state in ("partial", "restored", "failed")
                                    and bool(report.get("_request")))
        self.btn_suggest.setText(t("panel_action" if state == "partial" else "panel_correction"))
        self.btn_suggest.setEnabled(not self._turn_active)
        links = linkable_rows(report) if valid and self._can_link(report, index) else ()
        self.btn_related.setVisible(bool(links))
        self.btn_clear_highlight.setVisible(bool(links))
        entry = report.get("_reading")
        if isinstance(entry, Reading):
            html = f'<b>{escape(_status(report)["title"])}</b><p>{escape(entry.summary)}</p>'
            html += "<p>" + escape(_status(report)["detail"]) + "</p>"
            html += "<p>" + escape(entry.detail).replace("\n", "<br>") + "</p>"
        else:
            html = render_design_report(report, self._get_colors(), compact=True, links=links, related=self._related_rows)
        self.check_display.setHtml(html or escape(t("panel_no_evidence")))
        self.check_display.verticalScrollBar().setValue(0)

    def _show_original(self):
        i = self.report_combo.currentIndex()
        if not 0 <= i < len(self._reports):
            return
        report = self._reports[i]
        if not report.get("_request"):
            return
        dialog = QtWidgets.QDialog(self)
        dialog.setWindowTitle(t("panel_show_request"))
        body = QtWidgets.QVBoxLayout(dialog)
        text = QtWidgets.QTextBrowser()
        text.setOpenLinks(False)
        content, marked = marked_request(report["_request"], report, self._get_colors().token_warn)
        if marked:
            content += "<br><br>" + escape(t("panel_request_tip"))
        text.setHtml(content)
        body.addWidget(text)
        dialog.resize(440, 255)
        dialog.exec()
        dialog.deleteLater()

    def _draft_response(self):
        self._poll_inspection()
        at = self.report_combo.currentIndex()
        if self._turn_active or at != self._draft_index or not 0 <= at < len(self._reports):
            return
        report = self._reports[at]
        state = _status(report)["state"]
        if state not in ("partial", "restored", "failed") or not report.get("_request"):
            return
        self.pages.setCurrentIndex(0)
        if self.text_input.toPlainText().strip():
            self.draft_hint.show()
        else:
            self.text_input.setPlainText(t("panel_draft_body" if state == "partial" else "panel_retry_body"))
        self.text_input.setFocus()

    def _after_local(self, tool, *, error=None, cancelled=False):
        if not self._journal.tools and not cancelled:
            if tool in ("native", "assembly") and error is None:
                self._record_tool(tool, "OK", False)
            else:
                self._record_tool(tool, error or "ERROR", True)
        if (self._journal.entries and self._journal.entries[-1]["status"] == "failed"
                and not self._journal.entries[-1].get("reading")):
            self._turn_note = t("panel_failure")
        self._tool_start = None
        self._poll_inspection()
        self._refresh_banner()
        self._render_activity()

    def _show_reading(self, fields, result, mismatch=False):
        # Caller checked target, type and comparison metadata on the GUI thread.
        # Read values directly, never parse the tool's English prose or stdout.
        from agent.design_state import current_shape

        target = result.mismatch[0] if mismatch else result.target
        try:
            doc, name, shape = current_shape(target)
            if name != target or doc is not FreeCAD.ActiveDocument:
                raise ValueError()
            shown = reading_summary(shape, fields, mismatch)
        except (RuntimeError, ValueError, KeyError, TypeError, AttributeError, ReferenceError):
            self._turn_note = t("verification_incomplete")
            self._append_system_msg(self._turn_note)
            return
        title = t("read_mismatch" if mismatch else "read_matches" if fields else "panel_preview_only")
        # Preserve all precision and detailed hole/topology readings off the main chat page.
        detail = str(result).replace(target, target.partition(".")[2], 1)
        reading = Reading("failed" if mismatch else "compared" if fields else "observed", title, shown, detail)
        self._publish_report(dict(target=target, _reading=reading))
        self._journal.entries[-1]["reading"] = detail
        self._journal.expanded.add(self._journal.entries[-1]["id"])
        c = self._get_colors()
        color = c.status_error if mismatch else c.agent_bubble_text
        self._insert_html(f'<table width="100%"><tr><td style="padding:8px 6px 12px;color:{color}">'
                          f'{escape(shown)}</td></tr></table>')
        if mismatch:
            self.status_label.setToolTip(shown)

    def _measure_now(self):
        self._local_command(t("panel_meas_cmd"), keep_input=True)
