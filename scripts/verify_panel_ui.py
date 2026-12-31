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
    panel._on_activity_link(QtCore.QUrl("step:99999"))
    assert counters() == num
