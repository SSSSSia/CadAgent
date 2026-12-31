"""CadAgent side panel checks using the isolated GUI and synthetic documents."""
from __future__ import annotations

import math
import time


def capture(panel, preview, name):
    from PySide6.QtWidgets import QApplication
    if preview:
        path = preview.with_name(preview.stem + "-" + name + ".png")
        QApplication.processEvents()
        if path.exists() or not panel.grab().save(str(path), "PNG"):
            raise OSError("Use a new destination for panel snapshots.")


def check_draft(panel, preview, name):
    from PySide6.QtCore import QUrl
    from PySide6.QtWidgets import QApplication
    from ui.strings import t
    panel.chat_display.anchorClicked.emit(QUrl("checks:" + str(len(panel._reports) - 1)))
    QApplication.processEvents()
    assert panel.pages.currentIndex() == 1
    assert panel.report_combo.currentIndex() == len(panel._reports) - 1
    assert panel.btn_request.isVisible() and panel.btn_suggest.isVisible()
    assert panel.btn_suggest.isEnabled()
    capture(panel, preview, name)
    num = panel._session.message_count()
    panel.text_input.setPlainText("Do not overwrite")
    panel.btn_suggest.click()
    assert panel.text_input.toPlainText() == "Do not overwrite"
    assert panel.draft_hint.isVisible() and t("panel_draft_busy") not in panel.chat_display.toPlainText()
    panel.text_input.clear()
    assert not panel.draft_hint.isVisible()
    panel.pages.setCurrentIndex(1)
    panel.btn_suggest.click()
    assert panel.text_input.toPlainText() in (t("panel_retry_body"), t("panel_draft_body"))
    assert panel._session.message_count() == num and panel.pages.currentIndex() == 0
    panel.text_input.clear()


def check_usage(panel, preview):
    from PySide6.QtCore import QUrl
    from PySide6.QtWidgets import QApplication
    from ui.strings import t

    journal = panel._journal
    assert journal.tools == journal.requests == 2
    assert journal.usage == {"prompt_tokens": (2, 180), "completion_tokens": (2, 20), "total_tokens": (2, 200)}
    assert [row["status"] for row in journal.entries].count("failed") == 1
    assert panel.pages.count() == 2 and not panel.btn_details.isVisible()
    assert panel.btn_activity in panel.btn_session.menu().actions()
    panel.btn_activity.trigger()
    QApplication.processEvents()
    assert not panel.pages.isVisible() and panel.steps_display.isVisible()
    assert panel.model_status.text() == t("panel_steps")
    panel.steps_display.anchorClicked.emit(QUrl("usage:toggle"))
    text = panel.steps_display.toPlainText()
    assert "target_mismatch" in text and t("panel_transport") in text and "200" in text, text[:350]
    capture(panel, preview, "activity")
    panel.steps_display.anchorClicked.emit(QUrl("step:2"))
    assert "target_mismatch" not in panel.steps_display.toPlainText()
    panel.steps_display.anchorClicked.emit(QUrl("step:2"))
    assert "target_mismatch" in panel.steps_display.toPlainText()
    panel.steps_display.anchorClicked.emit(QUrl("usage:toggle"))
    assert t("panel_transport") not in panel.steps_display.toPlainText()
    panel.btn_back.click()
    assert panel.pages.isVisible() and not panel.steps_display.isVisible()
    panel.pages.setCurrentIndex(0)
    print("PASS usage breakdown, live rejection, repair, expandable step and per-field provider counts", flush=True)


def run_panel_checks(panel, counters, preview):
    import FreeCAD
    from PySide6 import QtCore, QtWidgets as W
    from agent.design_state import current_shape
    from core.session import ChatSession
    from core.design_checks import measure_requirements
    from ui.strings import t
    from ui.report_state import summarize_report

    old = FreeCAD.ActiveDocument
    num = counters()
    doc = FreeCAD.newDocument("PanelTest")
    obj = doc.addObject("Part::Box", "TestOutput")
    obj.Length, obj.Width, obj.Height = 46, 22, 17
    doc.recompute()
    target = doc.Name + "." + obj.Name
    request = "沿 XYZ 的尺寸为 46 × 22 × 17 mm"
    constraints = [dict(kind="extent", axis=axis, value=n) for axis, n in zip("XYZ", [46, 22, 17])]
    report = dict(target=target, revision=1, coverage={"complete": True})
    _, _, shape = current_shape(target)
    assert math.isclose(shape.Volume, 46*22*17, abs_tol=1e-7)
    report["rows"] = [dict(spec, source=request, **reading) for spec, reading in
                      zip(constraints, measure_requirements(shape, constraints), strict=True)]
    assert summarize_report(report)["state"] == "verified"

    def wait():
        timeout = time.monotonic() + .48
        while time.monotonic() < timeout:
            W.QApplication.processEvents()
            time.sleep(.01)

    def check(expected):
        wait()
        assert panel.model_status.text() == summarize_report(expected)["title"], (
            panel.model_status.text(), summarize_report(expected))
        assert not panel.btn_stop.isVisible()
        assert panel.pages.count() == 2
        assert [panel.pages.tabText(i) for i in range(2)] == [t("panel_chat"), t("panel_checks")]

    # Use the real ChatSession serializer. Doubled, orphan and missing replies
    # must never draw success for the request before its actual result.
    old_session = ChatSession()
    for result in ("ERROR: placeholder", "OK: confirmed", None):
        old_session.add_user_message(request)
        old_session.add_assistant_message({"tool_calls": [
            {"id": "again", "function": {"name": "execute_code", "arguments": "{}"}}]})
        if result:
            old_session.add_tool_result("again", result)
    old_session.add_assistant_message({"content": "Unverified final claim"})
    mismatch = dict(report, after=3, host_summary=True, rows=[{"status": "fail"}])
    old_session.design_reports = [mismatch,
                                  dict(report, after=old_session.message_count(), defer_reply=True,
                                       coverage={"complete": False})]
    panel._restore_chat_display(ChatSession.from_dict(old_session.to_dict()))
    check(dict(report, historical=True))
    assert [e["status"] for e in panel._journal.entries] == ["failed", "ok", "unknown"]
    assert "执行脚本" not in panel.chat_display.toPlainText()
    assert summarize_report(mismatch)["title"] in panel.chat_display.toPlainText()
    assert summarize_report(old_session.design_reports[-1])["title"] in panel.chat_display.toPlainText()
    assert summarize_report(report)["title"] not in panel.chat_display.toPlainText()
    panel.btn_activity.trigger()
    assert panel.steps_display.toPlainText().count("执行脚本") == 3
    panel.btn_back.click()
    assert panel.pages.currentIndex() == 0 and panel.chat_display.isVisible()
    assert panel._reply_notes[-1] == "Unverified final claim"
    assert "Unverified final claim" not in panel.chat_display.toPlainText()
    assert t("design_covered") not in panel.check_display.toPlainText()
    assert not panel.btn_suggest.isVisible()
    print("PASS restored call pairs, unavailable results, historical evidence", flush=True)
    panel._reset_inspection()
    panel.chat_display.clear()
    panel._append_user_msg(request)
    panel._append_design_report(report)
    check(report)
    assert t("design_covered") in panel.check_display.toPlainText()
    panel.text_input.setPlainText("preserved draft")
    panel.btn_measure.click()
    wait()
    assert not panel._turn_active and panel.text_input.toPlainText() == "preserved draft"
    assert panel.model_status.text() == t("panel_preview_only")
    assert "46 × 22 × 17" in panel.chat_display.toPlainText()
    assert t("panel_meas_cmd") not in panel.chat_display.toPlainText()
    assert t("local_measure") not in panel.chat_display.toPlainText()
    assert panel._journal.requests == 0 and panel._journal.tools == 1
    panel.text_input.clear()
    panel._append_design_report(report)
    check(report)
    obj.Label = "Current title"
    check(report)
    panel.pages.setCurrentIndex(1)
    last = panel.report_combo.currentIndex()
    assert panel.report_combo.isVisible() and last > 0
    panel.report_combo.setCurrentIndex(0)
    assert panel.model_status.text() == t("design_historical") and not panel.model_label.text()
    assert t("design_covered") not in panel.check_display.toPlainText()
    panel.report_combo.setCurrentIndex(last)
    check(report)
    obj.Width = 23
    doc.recompute()
    check(dict(report, stale=True))
    assert t("design_covered") not in panel.check_display.toPlainText()
    assert "历史" in panel.check_display.toPlainText()
    assert obj.Shape.Volume != shape.Volume
    assert panel.status_label.text() == t("gap_stale")
    capture(panel, preview, "expired")
    obj.Width = 22
    doc.recompute()
    check(dict(report, stale=True))
    panel._append_design_report(report)
    check(report)
    obj.Placement = FreeCAD.Placement(FreeCAD.Vector(11, 4, 3), FreeCAD.Rotation())
    doc.recompute()
    check(dict(report, stale=True))
    panel._append_design_report(report)
    check(report)
    other = FreeCAD.newDocument("OtherPanel")
    check(dict(report, stale=True))
    FreeCAD.closeDocument(other.Name)
    FreeCAD.setActiveDocument(doc.Name)
    check(dict(report, stale=True))
    panel._restore_chat_display(old_session)
    assert counters() == num
    print("PASS native measure button, typed draft, edit/revert, placement and document switch expire evidence",
          flush=True)
    FreeCAD.closeDocument(doc.Name)
    if old:
        FreeCAD.setActiveDocument(old.Name)
    panel._reset_inspection()
    panel.chat_display.clear()
    check_chat_flow(panel)
    panel._on_activity_link(QtCore.QUrl("step:99999"))
    assert counters() == num


def _click_chat(panel, label, offset=3):
    """Send a mouse click through Qt rather than calling an anchor handler."""
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication
    chat = panel.chat_display
    view = chat.viewport()
    cursor = chat.document().find(label)
    assert not cursor.isNull(), label
    cursor.setPosition(cursor.selectionStart())
    chat.setTextCursor(cursor)
    chat.ensureCursorVisible()
    QApplication.processEvents()
    pos = chat.cursorRect(cursor).center()
    pos.setX(pos.x() + offset)
    assert view.rect().contains(pos)
    for kind, buttons in ((QEvent.MouseButtonPress, Qt.LeftButton), (QEvent.MouseButtonRelease, Qt.NoButton)):
        event = QMouseEvent(kind, QPointF(pos), QPointF(view.mapToGlobal(pos)),
                            Qt.LeftButton, buttons, Qt.NoModifier)
        QApplication.sendEvent(view, event)
    QApplication.processEvents()


def check_disclosure(panel, preview):
    """Disclosure, card and page navigation must not invoke the model or alter its session."""
    from PySide6.QtCore import QUrl
    from PySide6.QtWidgets import QApplication
    from ui.strings import t
    display = panel.chat_display
    text = display.toPlainText()
    before = panel._session.to_dict()
    num = panel._loop.budget.calls
    assert len(display.trails) == 1 and text.count(t("chat_trail")) == 1
    assert not panel.working.isVisible() and not panel.report_combo.isVisible()
    # Exercise the drawn chevron, its text link and a click inside a button's padding.
    _click_chat(panel, t("chat_trail"), -14)
    collapsed = display.toPlainText()
    assert "4 → 3 mm" not in collapsed and t("chat_unfold") in collapsed, collapsed
    assert all(s in collapsed for s in ("帮我设计一个小物件", "余料 1 mm", t("intent_invite"), t("chat_report")))
    capture(panel, preview, "collapsed")
    _click_chat(panel, t("chat_unfold"))
    assert display.toPlainText() == text
    for invalid in ["trail:99999", "trail:-1", "trail:０", "trail:0?x", "trail:00" + "0"*20]:
        display.anchorClicked.emit(QUrl(invalid))
    assert display.toPlainText() == text
    _click_chat(panel, t("chat_report"), -5)
    assert panel.pages.currentIndex() == 1 and not panel.report_combo.isVisible()
    checks = panel.check_display.toPlainText()
    assert checks.index(t("intent_live")) < checks.index(t("intent_technical"))
    assert not panel.check_display.horizontalScrollBar().maximum()
    capture(panel, preview, "open-checks")
    panel.pages.setCurrentIndex(0)
    QApplication.processEvents()
    assert display.toPlainText() == text and panel._session.to_dict() == before and panel._loop.budget.calls == num
    print("PASS native disclosure and action mouse clicks, persistent outcome, no traffic or session changes", flush=True)


def check_chat_flow(panel):
    """Scrollback, streaming and a queued message share a single QTextDocument."""
    from PySide6.QtCore import QUrl
    from PySide6.QtWidgets import QApplication
    from ui.strings import t

    chat = panel.chat_display
    assert chat.document().isEmpty()
    panel._append_user_msg("第一轮")
    panel._show_steps([("计划", "检查尺寸")])
    panel._show_steps([("建模", "试建实体")])
    panel._append_agent_msg("第一轮的结果")
    panel._append_user_msg("第二轮")
    panel._show_steps([("检查", "读取原值")])
    QApplication.processEvents()
    assert len(chat.trails) == 2 and chat.trails[0].collapsed and not chat.trails[1].collapsed
    assert "检查尺寸" not in chat.toPlainText() and "读取原值" in chat.toPlainText()
    panel._start_streaming_bubble()
    panel._streaming_text = "临时流式片段"
    panel._update_streaming_display()
    panel._append_user_msg("追加文字")
    chat.anchorClicked.emit(QUrl("trail:0"))
    chat.anchorClicked.emit(QUrl("trail:1"))
    panel._streaming_text = "修改后的回复"
    panel._finalize_streaming_bubble()
    panel._append_user_msg("下一轮要求")
    text = chat.toPlainText()
    wanted = ("第一轮的结果", "第二轮", "修改后的回复", "追加文字", "下一轮要求")
    assert all(text.count(w) == 1 for w in wanted) and "临时流式片段" not in text
    assert [text.index(w) for w in wanted] == sorted(text.index(w) for w in wanted)
    assert "检查尺寸" in text and "读取原值" not in text
    for i in range(14):
        panel._append_agent_msg(f"后续消息 {i}")
    QApplication.processEvents()
    bar = chat.verticalScrollBar()
    assert bar.maximum() > 55
    bar.setValue(0)
    panel._show_steps([("检查", "另一次测量")])
    panel._append_agent_msg("末尾消息")
    QApplication.processEvents()
    assert bar.value() == 0 and panel.latest.isVisible()
    panel.latest.click()
    QApplication.processEvents()
    assert bar.maximum() == bar.value() and not panel.latest.isVisible()
    panel.text_input.setPlainText("1\n2\n3\n4\n5")
    QApplication.processEvents()
    assert bar.maximum() == bar.value()
    panel.text_input.clear()
    chat.clear()
    chat.anchorClicked.emit(QUrl("trail:0"))
    QApplication.processEvents()
    assert not chat.trails and chat.document().isEmpty() and panel.welcome.isVisible()
    assert not chat.document().find(t("chat_trail")).hasSelection()
    print("PASS grouped steps, auto-collapse, manual disclosure during streaming, steering, scroll and reset", flush=True)
