"""Offline GUI smoke test. Run from a new FreeCAD bin/python.exe -I process.

Uses the real workbench, send button, Qt threads, SSE decoder, Part kernel,
document, viewer and PNG capture. Both provider transports are local fixtures.
No installed .env, user document, session, undo stack or network is needed.
Optionally pass --preview FILE.png to save the isolated test panel, sibling
FILE-protected and FILE-rejected panels and FILE-model.png from FreeCAD's
native renderer. No desktop capture is used.
"""
from __future__ import annotations

import base64
import io
import json
import logging
import math
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import threading
import time
import urllib.error


def _isolated_home(root):
    os.environ["CADAGENT_LANG"] = "zh"
    for key in ("FREECAD_USER_HOME", "FREECAD_USER_DATA", "FREECAD_USER_TEMP", "CADAGENT_DATA_DIR"):
        os.environ[key] = str(root)
    for prefix in ("", "VISION_"):
        os.environ[prefix + "API_BASE_URL"] = "https://offline.invalid/v1"
        os.environ[prefix + "API_KEY"] = "offline-placeholder"
        os.environ[prefix + "MODEL_NAME"] = "fixture"
    source = Path(__file__).resolve().parents[1]
    for pkg in ("agent", "ui", "core"):
        dest = root / "src" / pkg
        dest.mkdir(parents=True)
        for path in (source / pkg).glob("*.py"):
            shutil.copyfile(path, dest / path.name)
    shutil.copytree(source / "resources", root / "src" / "resources")
    (root / "src" / "scripts").mkdir()
    shutil.copyfile(source / "scripts" / "check_cad_contract.py", root / "src" / "scripts" / "check_cad_contract.py")
    sys.path.insert(0, str(root / "src"))


def run(root, preview=None, editor_preview=None, models_only=False, examples=None, panel_only=False, dark=False,
        intent_only=False):
    # FreeCAD adds the installed Mod directories to sys.path when imported.
    # Pin the isolated packages first.
    import agent
    import ui
    from core import llm_client, vision_client
    for mod in (agent, ui, llm_client):
        assert Path(mod.__file__).resolve().is_relative_to(root.resolve()), mod.__file__

    import FreeCAD
    import FreeCADGui
    if (FreeCAD.GuiUp or FreeCAD.listDocuments()
            or not Path(FreeCAD.getUserAppDataDir()).resolve().is_relative_to(root.resolve())):
        raise SystemExit("Use a new FreeCAD Python process with isolated application data.")

    steps = []
    requests = []
    captures = []
    extractions = []
    waiting = threading.Event()
    resume = threading.Event()

    def simulated_sse(request, deadline, cancel_event):
        payload = json.loads(request.data)
        step = steps.pop(0)
        if callable(step):
            step = step(payload)
        if step == "steering":
            resume.clear()
            waiting.set()
            if not resume.wait(10):
                raise TimeoutError("Steering message did not reach the panel")
            step = None
        if isinstance(step, list):
            assert not payload.get("tools") and len(payload["messages"]) == 2
            extractions.append(payload["messages"][-1]["content"])
            delta, reason = {"content": json.dumps(step, ensure_ascii=False)}, "stop"
        elif step is None:
            delta, reason = {"content": "Finished."}, "stop"
        elif isinstance(step, str) and "<tool name=" in step:
            # The service can return only textual ReAct instructions. The
            # production parser must handle the fallback and the next repair.
            delta, reason = {"content": step}, "stop"
        else:
            name, args = step
            delta = {"tool_calls": [{
                "id": f"call{len(requests)}", "index": 0, "type": "function",
                "function": {"name": name, "arguments": json.dumps(args)},
            }]}
            if name == "capture_view":
                delta["content"] = "Transient tool narration"
            reason = "tool_calls"
        if not isinstance(step, list):
            requests.append(payload)
        event = {"choices": [{"delta": delta, "finish_reason": reason}],
                 "usage": {"prompt_tokens": 90, "completion_tokens": 10, "total_tokens": 100}}
        return io.BytesIO(("data: " + json.dumps(event) + "\n\ndata: [DONE]\n\n").encode())

    def disabled_vision(request, timeout):
        url = json.loads(request.data)["messages"][0]["content"][1]["image_url"]["url"]
        captures.append(base64.b64decode(url.split(",", 1)[1]))
        body = io.BytesIO(b'{"code":30003,"message":"Model disabled."}')
        raise urllib.error.HTTPError("https://offline.invalid", 403, "Forbidden", {}, body)

    llm_client._open_cancellable = simulated_sse
    vision_client._urlopen_with_retry = disabled_vision

    print("Starting isolated GUI", FreeCAD.Version()[:3], flush=True)
    FreeCADGui.showMainWindow()
    from PySide6.QtWidgets import QApplication
    from PySide6.QtGui import QImage
    from PySide6.QtCore import QThread
    from core.snapshot import snapshot_count
    from ui import panel as panel_module

    if dark:
        from PySide6.QtGui import QPalette, QColor
        palette = QApplication.palette()
        for role, color in (("Window", "#202328"), ("Base", "#171b20"), ("Button", "#2b3037"),
                            ("AlternateBase", "#272d34"), ("WindowText", "#eceff1"),
                            ("Text", "#eceff1"), ("ButtonText", "#eceff1")):
            palette.setColor(getattr(QPalette.ColorRole, role), QColor(color))
        QApplication.setPalette(palette)

    FreeCADGui.activateWorkbench("CadAgentWorkbench")
    panel = FreeCADGui._cadagent_panel
    win = FreeCADGui.getMainWindow()
    win.resize(1100, 980 if preview else 760)
    if preview:
        preview = Path(preview)
        model, rejected_path, approved_path, local_path = [
            preview.with_name(preview.stem + suffix + ".png")
            for suffix in ("-model", "-rejected", "-protected", "-local")
        ]
        if preview.suffix.lower() != ".png" or any(
                p.exists() for p in (preview, model, rejected_path, approved_path, local_path)):
            raise ValueError("Choose new PNG preview files.")

    def capture_panel(path):
        scrollbar = panel.chat_display.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())
        QApplication.processEvents()
        if not panel.grab().save(str(path), "PNG"):
            raise OSError("Cannot save panel preview.")

    QApplication.processEvents()
    assert panel.isVisible() and panel.btn_send.isEnabled()
    print("PASS workbench activated, panel visible", flush=True)
    from PySide6.QtCore import Qt
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from verify_panel_ui import run_panel_checks, check_draft, check_usage, capture
    if dark:
        from ui.theme import _DARK_COLORS
        assert panel._get_colors() == _DARK_COLORS
    win.resizeDocks([panel], [356 if dark else 392], Qt.Horizontal)
    QApplication.processEvents()
    if dark:
        assert panel.width() <= 360
        for widget, role in ((panel.check_display, QPalette.Text), (panel.text_input, QPalette.Text),
                             (panel.btn_measure, QPalette.ButtonText), (panel.session_combo, QPalette.ButtonText)):
            assert widget.palette().color(role).lightness() > 160, widget
    print("PASS dock width", panel.width(), "minimum", panel.minimumSizeHint().width(), flush=True)
    from verify_usage_dialog import verify_usage_chunks
    verify_usage_chunks()

    def verify_request_failure():
        from ui.strings import t

        def interrupted(payload):
            raise TimeoutError("Fixture transport detail must stay private")

        assert not steps
        steps.append(interrupted)
        panel.text_input.setPlainText("请介绍常用的测量方法")
        panel.btn_send.click()
        timeout = time.monotonic() + 12
        while panel._turn_active or panel._live_threads():
            QApplication.processEvents()
            if time.monotonic() >= timeout:
                raise TimeoutError("The simulated request failed to close")
            time.sleep(.01)
        QApplication.processEvents()
        assert not steps and panel._journal.tools == 0
        assert t("chat_timeout") in panel.chat_display.toPlainText()
        assert panel.btn_details.isVisible() and panel.pages.count() == 2
        panel.btn_details.click()
        assert panel.steps_display.isVisible() and not panel.btn_details.isVisible()
        for widget in (panel.chat_display, panel.steps_display):
            assert "Fixture transport" not in widget.toPlainText()
        assert "Fixture transport" not in str(panel._session.to_dict())
        panel.btn_back.click()
        assert panel.chat_display.isVisible()
        print("PASS request timeout shown without raw transport text, details available on demand", flush=True)

    def verify_stop():
        from ui.strings import t

        assert not steps
        waiting.clear()
        resume.clear()
        steps.append("steering")
        panel.text_input.setPlainText("请介绍建模流程")
        panel.btn_send.click()
        timeout = time.monotonic() + 12
        try:
            while not waiting.is_set() and time.monotonic() < timeout:
                QApplication.processEvents()
                time.sleep(.01)
            assert waiting.is_set() and panel._turn_active and panel.btn_stop.isVisible()
            assert panel.btn_send.isEnabled() and not panel.session_combo.isEnabled()
            assert not panel.btn_undo.isEnabled()
            assert panel.btn_session.isEnabled() and panel.btn_activity.isEnabled()
            assert not panel.btn_details.isVisible()
            panel.pages.setCurrentIndex(1)
            panel._status_tick()
            assert "已用时" in panel.status_label.text() and "[" not in panel.status_label.text()
            assert panel.model_status.text() == panel._progress.live()[0]
            panel.pages.setCurrentIndex(0)
            assert not any(action.isEnabled() for action in (
                panel.btn_settings, panel.btn_delete_session, panel.btn_new_session))
            panel.btn_activity.trigger()
            assert panel.steps_display.isVisible() and panel.btn_stop.isVisible()
            assert not panel.btn_process.isEnabled() and not panel.chat_display.isVisible()
            panel.btn_back.click()
            assert panel.chat_display.isVisible() and panel.btn_stop.isEnabled()
            capture(panel, preview, "running")
            bar = panel.chat_display.verticalScrollBar()
            assert bar.maximum() == bar.value() and not panel.latest.isVisible()
            panel.btn_stop.click()
            assert not panel.btn_stop.isEnabled() and not panel.btn_send.isEnabled()
        finally:
            resume.set()
            waiting.clear()
        while panel._turn_active or panel._live_threads():
            QApplication.processEvents()
            if time.monotonic() >= timeout:
                raise TimeoutError("The workbench did not stop the interrupted request")
            time.sleep(.01)
        QApplication.processEvents()
        assert panel.btn_send.isEnabled() and panel.session_combo.isEnabled() and not panel.btn_stop.isVisible()
        assert panel.model_status.text() == t("panel_cancel"), panel.model_status.text()
        assert panel._journal.requests == 1 and panel._journal.tools == 0
        assert panel._journal.entries[-1]["status"] == "cancel"
        assert panel._session.turn_stats[-1]["result"] == "cancelled"
        assert not steps
        print("PASS stop during pending SSE, status and controls restored without running a tool", flush=True)

    if panel_only:
        verify_request_failure()
        verify_stop()
        run_panel_checks(panel, lambda: (len(requests), len(extractions), len(captures)), preview)
        from verify_inspection_view import verify_inspection_view
        return verify_inspection_view(panel, preview)

    def verify_models():
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from verify_model_ui import run_model_ui
        run_model_ui(root, panel, lambda: (len(requests), len(extractions), len(captures)), preview, examples)

    if models_only:
        return verify_models()
    original_dispatch = panel_module.dispatch_panel_tool
    observations = []

    def inspect_dispatch(loop, name, args):
        assert QThread.currentThread() is QApplication.instance().thread()
        result = original_dispatch(loop, name, args)
        view = FreeCADGui.activeDocument().activeView()
        doc = FreeCAD.ActiveDocument
        shape = doc.Objects[0].Shape
        observations.append((name, result, view.getCameraOrientation().Q, shape.Volume))
        print(name, result.splitlines()[0][:120], flush=True)
        if name in ("execute_code", "apply_features") and result.startswith("OK:"):
            # At this point the next API request and final response have NOT run.
            # Wait for the camera animation, then project actual surface
            # vertices, not empty corners of an enclosing box.
            for _ in range(20):
                QApplication.processEvents()
                time.sleep(.025)
            w, h = view.getSize()
            vertices, _ = shape.tessellate(0.05)
            points = [view.getPointOnScreen(v) for v in vertices]
            print("projected bounds", (w, h), [(min(c), max(c)) for c in zip(*points)], flush=True)
            assert all(0 <= x < w and 0 <= y < h for x, y in points)
            assert max(p[0] for p in points) - min(p[0] for p in points) > 0.1 * w
        elif name == "execute_code" and result.startswith("FAIL: Protected"):
            assert loop.review.report["restored"]
            assert len(doc.Objects) == 1 and math.isclose(shape.Volume, 36 * 14 * 6)
        elif name == "execute_code":
            # The failed edit had already replaced the object via cq_show.
            # Inspect the live document before the model has a chance to retry.
            from agent.tools import get_code_history
            assert result.startswith("ERROR: ValueError: World bounding box size")
            assert len(doc.Objects) == 1 and doc.Objects[0].Label == "Result"
            assert math.isclose(shape.Volume, 20000 * math.pi)
            assert before[1:] == (snapshot_count(), get_code_history())
        return result

    panel_module.dispatch_panel_tool = inspect_dispatch

    def send(request, actions, *, success=True, steer="", measured=False, stalled=False, local_edit=False,
             planned=False):
        # No simulated summary is supplied on a local stop. Any additional
        # request or premature stop is a test failure.
        steps.extend(actions)
        if not (measured or stalled or local_edit or planned):
            steps.append(None)
        first_message = panel._session.message_count()
        first_request = len(requests)
        first_extraction = len(extractions)
        panel.text_input.setPlainText(request)
        panel.btn_send.click()
        end = time.monotonic() + 25
        while panel._turn_active or panel._live_threads():
            QApplication.processEvents()
            if waiting.is_set():
                assert steer and panel._turn_active
                panel.text_input.setPlainText(steer)
                panel.btn_send.click()
                assert not panel.text_input.toPlainText()
                waiting.clear()
                resume.set()
            if time.monotonic() >= end:
                raise TimeoutError("GUI turn did not finish")
            time.sleep(0.01)
        QApplication.processEvents()
        if steps or panel._controller.result.success is not success:
            review = panel._loop.review
            print("TURN FAILED", first_request, len(steps), panel._controller.result.success,
                  (review.report or {}).get("gaps") if review else None,
                  [(r["kind"], r["status"]) for r in (review.report or {}).get("rows", [])] if review else None,
                  flush=True)
            raise AssertionError("Unexpected workbench turn outcome")
        usage = panel._loop.budget
        assert not panel.btn_stop.isVisible() and panel.btn_send.isEnabled()
        assert panel._journal.requests == usage.calls and panel._journal.extractions == usage.extractions
        assert usage.extractions == len(extractions) - first_extraction
        assert usage.calls == len(requests) - first_request + usage.extractions == usage.reported
        assert usage.total == usage.calls * 100
        assert f"文本请求 {usage.calls} 次" in panel.token_label.toolTip()
        assert t_usage(usage) in panel.token_label.toolTip()
        assert panel._loop.local_edit == local_edit
        if local_edit:
            from ui.strings import t
            assert usage.calls == 0 and panel.token_label.text() == t("local_usage")
            history = panel._session.get_messages()[first_message:]
            if first_message == 0:
                assert history and history[0]["role"] == "system"
                history = history[1:]
            roles = [m["role"] for m in history]
            assert roles == ["user", "assistant"], (first_message, roles)
            assert history[0]["content"] == request and "tool_calls" not in history[1]
        else:
            assert requests[first_request]["messages"][-1]["content"] == request
        if (success and panel._loop.review and panel._loop.review.report
                and panel._loop.review.report.get("coverage", {}).get("complete") is False):
            assert "部分要求未确认" in panel.status_label.text()
        if measured:
            from ui.strings import t
            assert panel.model_status.text() == "已核验", panel.model_status.text()
            rows = panel._session.design_reports[-1]["rows"]
            assert panel._session.design_reports[-1]["coverage"]["complete"] is True
            assert t("design_covered") in panel.check_display.toPlainText()
            expected = t("design_measured_complete", count=len(rows))
            assert rows and all(row["status"] == "pass" for row in rows)
            assert panel._controller.result.summary == expected
            assert panel._session.get_last_assistant_text() == expected
            assert expected in panel.chat_display.toPlainText()
        if stalled:
            from ui.strings import t
            assert panel._session.get_last_assistant_text() == t("design_stalled")

    def forced_repair(*args, **kwargs):
        # Preserve scripted model-path rollback tests even when the full
        # workbench would now resolve the same request without a model.
        from unittest.mock import patch
        with patch("agent.loop.resolve_protected_edit", return_value=None):
            send(*args, **kwargs)

    def t_usage(usage):
        from ui.strings import t
        return t("turn_layers", estimate=sum(usage.last_layers.values()), **usage.last_layers)

    def spatial_checks():
        from verify_spatial_ui import verify_spatial_ui
        panel_module.dispatch_panel_tool = original_dispatch
        from verify_direct_ui import verify_direct_ui
        verify_direct_ui(panel, send, preview)
        panel.precise_mode.setChecked(True)
        try:
            verify_spatial_ui(panel, send, preview)
        finally:
            panel.precise_mode.setChecked(False)

    if intent_only:
        return spatial_checks()

    def execute(code):
        return ("execute_code", {"description": "Geometry test", "code": code})

    base = "p = cq.Workplane('XY').cylinder(10,50).circle(20).cutThruAll()\ncq_show(p, 'Base')"
    drill = (
        "p = p.polarArray(35,0,360,4).hole(10)\n"
        "expected = [dict(center=(0,0,5), diameter=40, through=True)]\n"
        "for x,y in [(35,0),(0,35),(-35,0),(0,-35)]:\n"
        "    expected.append(dict(center=(x,y,5), diameter=10, through=True))\n"
        "print(check_geometry(p, size=(100,100,10), center=(0,0,5), solid_count=1, holes=expected))\n"
        "cq_show(p, 'Result')"
    )
    request = "画一个外径100、厚10、中心贯穿孔直径40、分布圆70上均布4个直径10通孔的零件，底面Z=0"
    targets = [
        dict(source="外径100", kind="outer_diameter", value=100),
        dict(source="厚10", kind="extent", axis="Z", value=10),
        dict(source="中心贯穿孔直径40", kind="bore_group", centered=True, through=True, diameter=40),
        dict(source="分布圆70上均布4个直径10通孔", kind="bore_group",
             pcd=70, uniform=True, count=4, diameter=10, through=True),
    ]
    # Keep this run deliberately incomplete. A material specification
    # cannot be verified by the five dimensional measurements below.
    send(request + "，材质为铝合金，请做视觉检查", [
        targets, execute(base), execute(drill), ("capture_view", {}),
        execute("cq_show(p.fillet(1, edges='vertical'), 'Unwanted')"),
    ])
    assert [o[0] for o in observations] == ["execute_code", "execute_code", "capture_view"]
    initial = next(t["function"]["parameters"] for t in requests[0]["tools"]
                   if t["function"]["name"] == "apply_features")
    assert initial.get("required") == ["plan"] and "changes" not in initial["properties"]
    assert initial["properties"]["plan"]["properties"]["nodes"]["items"]["anyOf"]
    assert "Geometry checks passed" in observations[1][1]
    assert len(extractions) == 1 and '"status":"fail"' in requests[1]["messages"][0]["content"]
    report = panel._session.design_reports[-1]
    assert [r["status"] for r in report["rows"]] == ["pass"] * 5
    assert "逐项核对" in panel.chat_display.toPlainText()
    assert "核对未完成" in panel.model_status.text()
    assert "Finished." not in panel.chat_display.toPlainText() and panel._reply_notes[-1].startswith("Finished.")
    assert panel.chat_display.toPlainText().count("完整回复") == 1
    assert panel._reply_notes[-1].count("Transient tool narration") == 1
    assert not panel._journal.show_usage
    assert "Transient tool narration" not in panel.chat_display.toPlainText()
    assert "完整回复" in panel.chat_display.toPlainText()
    assert any("Transient tool narration" in note for note in panel._reply_notes)
    assert "次请求" not in panel.status_label.text()
    if preview:
        capture(panel, preview, "partial")
    check_draft(panel, preview, "scope")
    assert report.get("defer_reply") is True
    assert '"kind": "bore_group"' not in panel.chat_display.toPlainText()
    print("PASS independent preflight, intermediate discrepancy, final five-row BREP report", flush=True)
    assert "PCD=70" in requests[2]["messages"][0]["content"]
    assert "pitch=90.000deg" in observations[1][1]
    assert "403" in observations[2][1] and "PCD=70" in observations[2][1]
    assert not any(t["function"]["name"] == "capture_view" for t in requests[3]["tools"])
    assert len(captures) == 1 and not QImage.fromData(captures[0], "PNG").isNull()
    assert any("Unrequested fillet" in err for err in panel._controller.result.errors)
    doc = FreeCAD.ActiveDocument
    assert len(doc.Objects) == 1 and len(panel._session.code_history) == 2
    shape = doc.Objects[0].Shape
    assert shape.isValid() and math.isclose(shape.Volume, 20000 * math.pi)
    print("PASS first fit, geometry, fresh context, PNG capture, simulated 403 fallback, edit guard", flush=True)
    before = (shape.hashCode(), snapshot_count(), list(panel._session.code_history))
    send("只展示底视图并解释视角，不要修改几何", [
        execute("cq_show(cq.Workplane().box(2,2,2), 'Extra')"),
        ("set_view", {"orientation": "bottom", "fit": True}),
    ])
    assert [o[0] for o in observations[3:]] == ["set_view"]
    # No report was generated for this camera turn. The previous
    # correction no longer refers to the last request.
    assert panel._reports[-1].get("_request") and not (panel._loop.review and panel._loop.review.report)
    panel.pages.setCurrentIndex(1)
    assert not panel.btn_suggest.isVisible()
    panel._draft_response()
    assert not panel.text_input.toPlainText()
    panel.pages.setCurrentIndex(0)
    assert "ARCHIVED DIALOGUE." in requests[-1]["messages"][1]["content"]
    assert not any(drill in (msg.get("content") or "") for msg in requests[-1]["messages"])
    assert len(doc.Objects) == 1
    assert before == (doc.Objects[0].Shape.hashCode(), snapshot_count(), panel._session.code_history)
    for _ in range(20):
        QApplication.processEvents()
        time.sleep(.025)
    rotation = FreeCADGui.activeDocument().activeView().getCameraOrientation()
    assert rotation.multVec(FreeCAD.Vector(0, 0, 1)).z < -0.999
    print("PASS view-only turn changed the camera without changing geometry, history or undo", flush=True)
    send("替换为长20、宽12、高8的长方体", [
        execute("p = cq.Workplane().box(22,12,8)\ncq_show(p, 'Rejected')\n"
                "check_geometry(p, size=(20,12,8))"),
        execute("p = cq.Workplane().box(20,12,8)\ncheck_geometry(p, size=(20,12,8))\n"
                "cq_show(p, 'Replacement')"),
    ])
    assert len(observations) == 6 and "Edit rolled back" in observations[4][1]
    assert len(doc.Objects) == 1 and doc.Objects[0].Label == "Replacement"
    assert math.isclose(doc.Objects[0].Shape.Volume, 1920)
    assert snapshot_count() == before[1] + 1
    assert len(panel._session.code_history) == len(before[2]) + 1
    print("PASS rejected edit restored original shape and history before a single successful retry", flush=True)
    # Independent of any model example. A valid helper import must use the
    # injected implementation. A printed claim is just console output.
    before_check = (doc.Objects[0].Shape.hashCode(), doc.UndoCount, snapshot_count(),
                    list(panel._session.code_history))
    send("演示内置几何函数的调用与打印区别", [
        execute("from cadquery import check_geometry\n"
                "actual = check_geometry(p, size=(20,12,8), volume=1920)"),
        execute("print('Geometry checks passed: holes=3')"),
    ])
    checked, echoed = [o[1] for o in observations[-2:]]
    assert checked.checked and not checked.edited and "built-in cq subset" in checked
    assert not echoed.checked and not echoed.edited and "Generated stdout (unverified" in echoed
    fields = panel._loop.verification_notice[1]["fields"]
    assert "volume" in fields and "holes" not in fields
    assert any("只读结果，未核对目标值" in step["detail"] for step in panel._journal.entries)
    assert "只读结果，未核对目标值" not in panel.chat_display.toPlainText()
    assert "仅核对了" in panel.chat_display.toPlainText()
    # Precede the repair with a false "done" response. It must be rejected.
    send("请只报告实测结果：长20、宽12、高8。核对实体数量，不要改动模型。", [
        ("verify_geometry", {"object": "Missing", "size": [20, 12, 8]}), None,
        ("verify_geometry", {"size": [20, 12, 8], "solid_count": 1}),
    ])
    assert observations[-2][1].failed and observations[-1][1].checked
    assert "verify_geometry" in requests[-2]["messages"][-1]["content"]
    assert before_check == (doc.Objects[0].Shape.hashCode(), doc.UndoCount,
                            snapshot_count(), panel._session.code_history)
    assert [r["status"] for r in panel._session.design_reports[-1]["rows"]] == ["pass"] * 3
    print("PASS injected helper, untrusted stdout, read-only verification gate and unchanged history", flush=True)
    send("仅核对尺寸是否是21×12×8。", [("verify_geometry", {"size": [21, 12, 8]})], success=False)
    assert "measured (20.0, 12.0, 8.0)" in panel.chat_display.toPlainText()
    assert before_check == (doc.Objects[0].Shape.hashCode(), doc.UndoCount,
                            snapshot_count(), panel._session.code_history)
    print("PASS read-only mismatch surfaced actual dimensions and preserved original geometry", flush=True)
    send("请只核对尺寸是否为20×15×8，不要修改模型", [
        None, ("verify_geometry", {"solid_count": 1}),
    ], success=False)
    assert "verify_geometry" in requests[-1]["messages"][0]["content"]
    check = panel._session.design_reports[-1]["rows"]
    assert [r["status"] for r in check] == ["pass", "fail", "pass"] and check[1]["measured"] == "12 mm"
    assert before_check == (doc.Objects[0].Shape.hashCode(), doc.UndoCount,
                            snapshot_count(), panel._session.code_history)
    print("PASS no-tool claim and unrelated measurement rejected on read-only request", flush=True)
    # No helper calls or model-supplied expected dimensions. The first object
    # is a valid solid, but the geometry contradicts the original request.
    send("创建长36、宽14、高6的实体", [
        execute("p = cq.Workplane().box(30,14,6)\ncq_show(p,'Body')\nprint('36 x 14 x 6 passed')"),
        None,
        execute("p = cq.Workplane().box(36,14,6)\ncq_show(p,'Body')"),
    ], measured=True)
    assert len(extractions) == 1 and panel._loop.review.repairs == 1
    assert "last completion was rejected" in requests[-1]["messages"][0]["content"]
    assert math.isclose(doc.Objects[0].Shape.Volume, 36 * 14 * 6)
    assert [r["status"] for r in panel._session.design_reports[-1]["rows"]] == ["pass"] * 3
    print("PASS auto-measure rejected printed dimensions, correction rechecked all targets", flush=True)
    accepted = panel._session.design_state
    prior = (snapshot_count(), doc.UndoCount, list(panel._session.code_history))
    if preview:
        panel.chat_display.clear()
    send("只把宽改为18，其他保持不变", [
        execute("p=cq.Workplane().box(25,18,3)\ncq_show(p,'Bad')"), None, None,
    ], success=False)
    assert panel._session.design_state == accepted
    assert panel._session.design_reports[-1]["restored"] and "已回滚" in panel.chat_display.toPlainText()
    assert prior == (snapshot_count(), doc.UndoCount, panel._session.code_history)
    assert len(doc.Objects) == 1 and doc.Objects[0].Label == "Body"
    assert math.isclose(doc.Objects[0].Shape.Volume, 36 * 14 * 6)
    if preview:
        capture_panel(rejected_path)
    assert panel.model_status.text() == "修改已回滚", panel.model_status.text()
    assert panel.chat_display.toPlainText().count("试改影响了要求保留的部分") == 1
    assert "protected_change" not in panel.chat_display.toPlainText()
    assert "候选实测" not in panel.chat_display.toPlainText()
    assert any("protected_change" in step["detail"] for step in panel._journal.entries)
    check_draft(panel, preview, "candidate")
    send("只把宽改为18，其他保持不变", [execute("p=cq.Workplane().box(36,18,6)\ncq_show(p,'Body')")], measured=True)
    corrected = panel._session.design_reports[-1]
    assert corrected["revision"] == accepted["revision"] + 1
    assert all(r["status"] == "pass" for r in corrected["rows"])
    assert sum(bool(r.get("inherited")) for r in corrected["rows"]) == 2
    assert any(r["kind"] == "preserve" for r in corrected["rows"])
    assert math.isclose(doc.Objects[0].Shape.Volume, 36 * 18 * 6)
    if preview:
        assert panel.chat_display.toPlainText().count("逐项核对") == 2
        capture_panel(approved_path)
        panel.pages.setCurrentIndex(1)
        capture(panel, preview, "checks")
        panel.pages.setCurrentIndex(0)
    print("PASS protected cross-turn rollback, unchanged history and accepted correction", flush=True)
    change = "把宽改为20"
    send("把宽改为19", [
        execute("p=cq.Workplane().box(36,19,6)\ncq_show(p,'Body')"),
        "steering",
        execute("p=cq.Workplane().box(36,20,6)\ncq_show(p,'Body')"),
    ], steer=change)
    assert requests[-2]["messages"][-1]["content"] == change
    assert panel._session.design_state["revision"] == corrected["revision"] + 2
    assert math.isclose(doc.Objects[0].Shape.Volume, 36 * 20 * 6)
    assert all(r["status"] == "pass" for r in panel._session.design_reports[-1]["rows"])
    print("PASS an in-flight reply discarded after a second click changed the current requirement", flush=True)
    send("创建长36、宽14、高6的实体，表面粗糙度1.6", [
        [],
        execute("p = cq.Workplane().box(36,14,6)\ncq_show(p,'Body')"),
    ], success=False)
    assert panel._session.design_reports[-1]["rows"][-1]["status"] == "unknown"
    assert not panel._session.design_reports[-1]["coverage"]["complete"]
    assert "部分要求未能确认" in panel.chat_display.toPlainText()
    assert "未确认" in panel.status_label.text()
    assert len(doc.Objects) == 1
    print("PASS unaccounted value remains unverified without a rebuild loop", flush=True)
    assert list((root / "sessions").glob("*.json"))
    from core.session import ChatSession
    saved = ChatSession.from_dict(json.loads(next((root / "sessions").glob("*.json")).read_text("utf8")))
    assert saved.turn_stats and saved.turn_stats == panel._session.turn_stats
    from core.turn_stats import totals
    metrics = totals(saved.turn_stats)
    assert metrics["requests"] == len(requests) + len(extractions)
    assert metrics["usage"]["total_tokens"] == [metrics["requests"], metrics["requests"] * 100]
    assert saved.turn_stats[-1]["result"] == "incomplete"
    assert saved.design_reports == panel._session.design_reports
    assert saved.design_state == panel._session.design_state
    panel._restore_chat_display(saved)
    assert "历史测量记录" in panel.chat_display.toPlainText()
    assert "候选修改已拒绝" in panel.chat_display.toPlainText()
    print("PASS session saved locally in the isolated directory", flush=True)
    plan = {
        "params": {"height": 8, "length": 50},
        "nodes": [{"id": "body", "op": "box", "size": ["$length", 22, "$height"],
                   "origin": [-25, -11, {"terms": {"height": -0.5}}]}],
        "output": "body",
    }
    before_plan = len(panel._session.code_history)
    malformed = {**plan, "nodes": [dict(plan["nodes"][0], size=["$unknown", 22, {"terms": {"absent": 1}}])]}
    misplaced = {**plan, "params": {"height": 8, "length": 49}}
    send("替换为长50、宽22、高8的实体", [
        ("apply_features", {"plan": malformed}), ("apply_features", {"plan": misplaced}),
        ("apply_features", plan),
    ])
    assert observations[-3][1].diagnostic["path"] == "body.size[0]"
    assert {issue["reference"] for issue in observations[-3][1].reference_issues} == {"unknown", "absent"}
    assert all(key in requests[-3]["messages"][-1]["content"] for key in ("unknown", "absent"))
    assert observations[-2][1].diagnostic["code"] == "target_mismatch"
    assert "missing_parameter" in requests[-3]["messages"][-1]["content"]
    assert "target_mismatch" in requests[-2]["messages"][-1]["content"]
    assert len(panel._session.code_history) == before_plan + 1
    from verify_process_ui import verify_process
    verify_process(panel, preview, attempts=True)
    print("PASS creation schema, both missing references returned, only corrected flat graph entered history", flush=True)
    obj = doc.Objects[0]
    assert observations[-1][0] == "apply_features" and math.isclose(obj.Shape.Volume, 8800)
    assert json.loads(obj.CadAgentPlan)["plan"] == plan
    assert "Stored plan" in requests[-1]["messages"][0]["content"]
    prior = (obj.CadAgentPlan, obj.Shape.Volume, snapshot_count(), list(panel._session.code_history))
    forced_repair("只把高改为12，其他保持不变", [
        ("apply_features", {"changes": {"height": 12, "length": 52}}), None, None,
    ], success=False)
    assert observations[-1][1].startswith("FAIL: Protected")
    assert prior == (obj.CadAgentPlan, obj.Shape.Volume, snapshot_count(), panel._session.code_history)
    send("只把高改为12，其他保持不变", [], measured=True, local_edit=True)
    assert json.loads(obj.CadAgentPlan)["plan"]["params"] == {"height": 12, "length": 50}
    assert math.isclose(obj.Shape.Volume, 13200) and math.isclose(obj.Shape.BoundBox.ZMin, -6)
    assert len(doc.Objects) == 1 and all(
        row["status"] == "pass" for row in panel._session.design_reports[-1]["rows"])
    print("PASS structured creation, automatic fit, protected rollback and parameter update", flush=True)
    # Exercise the actual modal parameter editor. The manual edit and undo
    # must not touch the simulated transport or invent a conversation turn.
    from PySide6.QtCore import QTimer
    from ui.params_dialog import ParamsDialog
    from agent.tools import get_code_history
    from ui.strings import t

    graph = {
        "params": {"height": 12, "width": 22, "radius": 3},
        "nodes": [
            dict(id="stock", op="box", anchor="center", size=[50, "$width", "$height"]),
            dict(id="tool", op="cylinder", radius="$radius", height=32, anchor="center"),
            dict(id="result", op="cut", left="stock", right="tool"),
        ], "output": "result",
    }
    send("新建长50、宽22、高12的实体，中心通孔直径6", [
        [dict(kind="bore_group", centered=True, through=True, diameter=6, source="中心通孔直径6")],
        ("apply_features", {"plan": graph}),
    ], measured=True)
    verify_process(panel, preview)
    doc.Label = "Renamed model"
    from core.snapshot import _default_manager
    old_snapshot = _default_manager.latest_entry()["path"]
    before_record = doc.Objects[0].CadAgentPlan
    prior = (len(requests), len(extractions), snapshot_count(), get_code_history())
    assert panel._session.design_state and panel.btn_params.isEnabled()
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from verify_preview import verify_preview
    from agent.feature_model import editor_state, preview_changes

    state = editor_state(doc)
    view = FreeCADGui.activeDocument().activeView()
    view.viewIsometric()
    view.fitAll()
    for _ in range(20):
        QApplication.processEvents()
        time.sleep(.025)
    draft = {"height": 16, "radius": 5}
    delta = preview_changes(state, draft, design_state=panel._session.design_state)
    assert math.isclose(delta["added_volume"], (50 * 22 - math.pi * 25) * 4)
    assert math.isclose(delta["removed_volume"], math.pi * (25 - 9) * 12)
    assert sorted(r["status"] for r in delta["report"]["rows"]) == ["fail", "fail", "pass", "pass"]
    screenshot = None
    if editor_preview:
        path = Path(editor_preview)
        screenshot = path.with_name(path.stem + "-difference.png")
    verify_preview(panel, state, draft, screenshot)
    from verify_parameter_ui import verify_parameter_ui
    verify_parameter_ui(panel, state, draft, screenshot)
    assert prior == (len(requests), len(extractions), snapshot_count(), get_code_history())
    errors, visits = [], []

    def interact():
        dialog = QApplication.activeModalWidget()
        try:
            assert isinstance(dialog, ParamsDialog), type(dialog)
            table = dialog.feature_table
            assert table.rowCount() == 3 and not dialog._ok_button.isEnabled()
            item = dialog.table.item(0, 1)
            assert dialog.table.item(0, 0).text() == "height"
            item.setText("-1")
            assert not dialog._ok_button.isEnabled()
            item.setText("16")
            assert dialog._ok_button.isEnabled()
            changed = {table.item(i, 0).text() for i in range(table.rowCount())
                       if table.item(i, 3).text() == t("rebuild")}
            assert changed == {"stock", "result"}, changed
            assert "$radius" in table.item(1, 2).text()
            if editor_preview:
                path = Path(editor_preview)
                assert path.suffix.lower() == ".png" and not path.exists()
                assert dialog.grab().save(str(path), "PNG")
            visits.append(True)
            dialog._ok_button.click()
        except Exception as exc:
            errors.append(exc)
            if dialog:
                dialog.reject()

    QTimer.singleShot(250, interact)
    panel.btn_params.click()
    if errors:
        raise errors[0]
    assert visits and not panel._session.design_state
    shape = doc.Objects[0].Shape
    assert math.isclose(shape.Volume, (50*22-9*math.pi)*16)
    assert math.isclose(shape.BoundBox.ZMin, -8) and math.isclose(shape.BoundBox.ZMax, 8)
    assert not shape.isInside(FreeCAD.Vector(0, 0, 7), 1e-7, False)
    assert "height=16" in panel.params_label.text()
    assert panel._session.code_history == get_code_history()
    # A full stack evicts the oldest item upon commit. Check replacement of
    # the top entry and the matching history segment, including at the cap.
    after_count = min(prior[2]+1, _default_manager._max_snapshots)
    assert snapshot_count() == after_count and len(get_code_history()) == len(prior[3])+1
    assert _default_manager.latest_entry()["path"] != old_snapshot
    assert _default_manager.latest_entry()["doc_name"] == doc.Name
    assert panel.btn_undo.isEnabled()
    panel.btn_undo.click()
    QApplication.processEvents()
    doc = FreeCAD.ActiveDocument
    assert doc.Objects[0].CadAgentPlan == before_record
    assert math.isclose(doc.Objects[0].Shape.Volume, (50*22-9*math.pi)*12)
    assert "height=12" in panel.params_label.text()
    assert panel._session.code_history == get_code_history() == prior[3]
    assert (len(requests), len(extractions)) == prior[:2] and snapshot_count() == after_count-1
    assert _default_manager.latest_entry()["path"] == old_snapshot
    restored = panel._store.load(panel._session.session_id)
    assert [tuple(row) for row in restored.code_history] == prior[3]
    print("PASS manual parameter impact preview, real edit and undo with renamed document and no model call", flush=True)
    # Nested sketch dimensions must reach both the real editor and the OCC boolean.
    profile_plan = {
        "params": {"arm": 14, "height": 8, "radius": 3},
        "nodes": [
            dict(id="section", op="extrude", origin=[-10, -5, 2], distance="$height",
                 profile=[[0, 0], [40, 0], [40, 12], ["$arm", 12], ["$arm", 30], [0, 30]]),
            dict(id="tool", op="cylinder", radius="$radius", start=[-3, 2, 1], end=[-3, 2, 12]),
            dict(id="result", op="cut", left="section", right="tool"),
        ], "output": "result",
    }
    bad = {**profile_plan, "params": {**profile_plan["params"], "arm": -1}}
    offset = json.loads(json.dumps(profile_plan))
    offset["nodes"][1].update(start=[-2, 2, 1], end=[-2, 2, 12])
    start_history = len(panel._session.code_history)
    send("替换为长40、宽30、高8的L形实体，在左侧钻一个直径6的通孔，孔轴位于 X=-3、Y=2。", [
        [dict(kind="bore_group", diameter=6, through=True, source="直径6的通孔")],
        ("apply_features", {"plan": bad}), ("apply_features", {"plan": offset}),
        ("apply_features", {"plan": profile_plan}),
    ])
    assert observations[-3][1].diagnostic["code"] == "invalid_profile"
    assert observations[-2][1].diagnostic["code"] == "target_mismatch"
    assert len(panel._session.code_history) == start_history + 1
    assert any(row.get("positions") == [{"X": -3, "Y": 2}] and row["status"] == "pass"
               for row in panel._session.design_reports[-1]["rows"])
    assert len(doc.Objects) == 1
    initial = doc.Objects[0].CadAgentPlan
    shape = doc.Objects[0].Shape
    assert math.isclose(shape.Volume, (732 - 9 * math.pi) * 8)
    assert not shape.isInside(FreeCAD.Vector(6, 20, 5), 1e-7, False)
    prior = len(requests), len(extractions)

    def edit_profile():
        dialog = QApplication.activeModalWidget()
        try:
            assert isinstance(dialog, ParamsDialog)
            assert dialog.table.item(0, 0).text() == "arm"
            assert "$arm" in dialog.feature_table.item(0, 2).text()
            item = dialog.table.item(0, 1)
            item.setText("-1")
            assert not dialog._ok_button.isEnabled()
            assert doc.Objects[0].CadAgentPlan == initial
            item.setText("18")
            table = dialog.feature_table
            assert {table.item(i, 0).text() for i in range(table.rowCount())
                    if table.item(i, 3).text() == t("rebuild")} == {"section", "result"}
            assert dialog._ok_button.isEnabled()
            if editor_preview:
                path = Path(editor_preview)
                dest = path.with_name(path.stem + "-profile.png")
                assert not dest.exists() and dialog.grab().save(str(dest), "PNG")
            dialog._ok_button.click()
        except Exception as exc:
            errors.append(exc)
            if dialog:
                dialog.reject()

    QTimer.singleShot(250, edit_profile)
    panel.btn_params.click()
    if errors:
        raise errors[0]
    shape = doc.Objects[0].Shape
    assert shape.isValid() and len(shape.Solids) == len(doc.Objects) == 1
    assert math.isclose(shape.Volume, (804 - 9 * math.pi) * 8)
    box = shape.BoundBox
    assert (box.XMin, box.YMin, box.ZMin, box.XMax, box.YMax, box.ZMax) == (-10, -5, 2, 30, 25, 10)
    assert shape.isInside(FreeCAD.Vector(6, 20, 5), 1e-7, False)
    assert not shape.isInside(FreeCAD.Vector(15, 20, 5), 1e-7, False)
    for z in (2.01, 6, 9.99):
        assert not shape.isInside(FreeCAD.Vector(-3, 2, z), 1e-7, False)
        assert shape.isInside(FreeCAD.Vector(-3, 5.1, z), 1e-7, False)
    if editor_preview:
        path = Path(editor_preview)
        dest = path.with_name(path.stem + "-extrude.png")
        assert not dest.exists()
        view = FreeCADGui.activeDocument().activeView()
        view.viewIsometric()
        view.fitAll()
        for _ in range(24):
            QApplication.processEvents()
            time.sleep(.025)
        view.saveImage(str(dest), 900, 680, "Current")
        assert not QImage(str(dest)).isNull()
    panel.btn_undo.click()
    QApplication.processEvents()
    doc = FreeCAD.ActiveDocument
    assert doc.Objects[0].CadAgentPlan == initial
    assert math.isclose(doc.Objects[0].Shape.Volume, (732 - 9 * math.pi) * 8)
    assert prior == (len(requests), len(extractions))
    print("PASS live sketch edit, bad contour and shifted bore rejected, cut remeasured and undone", flush=True)
    forced_repair("只把通孔直径改为8毫米，孔位及其他尺寸保持不变。", [
        ("apply_features", {"changes": {"radius": 4, "arm": 16}}),
        ("apply_features", {"changes": {"radius": 4}}),
    ], measured=True)
    assert observations[-2][1].diagnostic["code"] == "protected_change"
    assert math.isclose(observations[-2][3], (732 - 9 * math.pi) * 8)
    assert len(extractions) == prior[1] and len(doc.Objects) == 1
    assert math.isclose(doc.Objects[0].Shape.Volume, (732 - 16 * math.pi) * 8)
    assert all(r["status"] == "pass" for r in panel._session.design_reports[-1]["rows"])
    print("PASS protected single dimension edit, unrequested profile change rolled back before retry", flush=True)

    # A cut changes the mass centroid of this face. Only its outer boundary
    # represents the stated starting centre. Drill from Y=-9 towards -Y.
    span_plan = {
        "params": {"p17": 3, "x": 17},
        "nodes": [
            dict(id="stock", op="cylinder", radius=12, origin=[13, -9, 4], height=27, axis="-Y"),
            dict(id="cutting", op="cylinder", radius=3, origin=["$x", -8, 4],
                 height={"terms": {"p17": 2}, "offset": 3}, axis="-Y"),
            dict(id="output", op="cut", left="stock", right="cutting"),
        ], "output": "output",
    }
    send("创建外径24的实体。起始端面圆心为 (13,-9,4)，沿世界 Y 负方向延伸27。从起始面钻一个直径6深8的盲孔，孔轴位于 X=17、Z=4。", [
        [dict(kind="outer_diameter", value=24, source="外径24"),
         dict(kind="bore_group", diameter=6, depth=8, through=False, source="直径6深8的盲孔")],
        ("apply_features", {"plan": span_plan}),
    ])
    assert {row["kind"] for row in panel._session.design_reports[-1]["rows"]} == {
        "face_span", "outer_diameter", "bore_group",
    }
    assert math.isclose(doc.Objects[0].Shape.Volume, math.pi * (144 * 27 - 9 * 8))
    history, extractions_before = len(panel._session.code_history), len(extractions)
    forced_repair("只把盲孔深度改为15毫米，孔径、孔位及其他尺寸保持不变。", [
        ("apply_features", {"changes": {"p17": 5}}),
        ("apply_features", {"changes": {"p17": 6.5, "x": 16}}),
        ("apply_features", {"changes": {"p17": 6.5}}),
    ], measured=True)
    assert [r[1].diagnostic["code"] for r in observations[-3:-1]] == [
        "protected_target_mismatch", "protected_change",
    ]
    assert len(panel._session.code_history) == history + 1 and len(extractions) == extractions_before
    assert len(doc.Objects) == 1
    shape = doc.Objects[0].Shape
    assert shape.isValid() and len(shape.Solids) == 1
    assert math.isclose(shape.Volume, math.pi * (144 * 27 - 9 * 15))
    assert shape.isInside(FreeCAD.Vector(17, -24.01, 4), 1e-7, False)
    assert not shape.isInside(FreeCAD.Vector(17, -23.99, 4), 1e-7, False)
    assert shape.isInside(FreeCAD.Vector(13.99, -10, 4), 1e-7, False)
    assert not shape.isInside(FreeCAD.Vector(14.01, -10, 4), 1e-7, False)
    rows = panel._session.design_reports[-1]["rows"]
    assert all(r["status"] == "pass" for r in rows)
    assert any(r.get("positions") == [{"X": 17, "Z": 4}] and r.get("depth") == 15 for r in rows)
    assert any(r["kind"] == "face_span" and r.get("inherited") for r in rows)
    print("PASS negative Y span and off-axis blind depth correction with two real rollbacks", flush=True)
    revision = panel._session.design_state["revision"]
    for index, depth in enumerate((9, 18), 1):
        send(f"只把盲孔深度改为{depth}毫米，孔径、孔位及其他尺寸保持不变。", [], measured=True, local_edit=True)
        obj = doc.Objects[0]
        assert json.loads(obj.CadAgentPlan)["plan"]["params"] == {"p17": (depth - 2) / 2, "x": 17}
        assert panel._session.design_state["revision"] == revision + index
        assert len(doc.Objects) == len(obj.Shape.Solids) == 1 and obj.Shape.isValid()
        assert math.isclose(obj.Shape.Volume, math.pi * (144 * 27 - 9 * depth))
        assert obj.Shape.isInside(FreeCAD.Vector(17, -9 - depth - .01, 4), 1e-7, False)
        assert not obj.Shape.isInside(FreeCAD.Vector(17, -9 - depth + .01, 4), 1e-7, False)
        assert obj.Shape.isInside(FreeCAD.Vector(20.01, -10, 4), 1e-7, False)
        assert not obj.Shape.isInside(FreeCAD.Vector(19.99, -10, 4), 1e-7, False)
    if preview:
        capture_panel(preview.with_name(preview.stem + "-semantic.png"))
    before_limit = (obj.CadAgentPlan, obj.Shape.Volume, doc.UndoCount, snapshot_count(), get_code_history())
    send("只把盲孔深度改为20毫米，其他保持不变。；修改范围 (0,0,0) 到 (1,1,1) mm",
         [], success=False, local_edit=True)
    assert observations[-1][1].diagnostic["code"] == "outside_regions"
    assert before_limit == (obj.CadAgentPlan, obj.Shape.Volume, doc.UndoCount, snapshot_count(), get_code_history())
    assert panel._session.design_state["revision"] == revision + 2
    print("PASS zero-request protected depth changes, hidden driver, material probes, bounded refusal", flush=True)
    # A displaced pocket and an equal-volume inverted pocket must both fail.
    def pocket(x=-12, z=12):
        return ("apply_features", {"plan": dict(nodes=[
            dict(op="box", id="base", origin=[-18, -14, 2], size=[46, 32, 16]),
            dict(op="box", id="void", origin=[x, -8, z], size=[14, 9, 7]),
            dict(op="cut", id="stock", left="base", right="void"),
        ], output="stock")})

    def save_view(suffix):
        if not editor_preview:
            return
        path = Path(editor_preview)
        image = path.with_name(path.stem + suffix + ".png")
        assert not image.exists()
        view = FreeCADGui.activeDocument().activeView()
        view.viewIsometric()
        view.fitAll()
        for _ in range(24):
            QApplication.processEvents()
            time.sleep(.025)
        view.saveImage(str(image), 900, 680, "Current")
        assert not QImage(str(image)).isNull()

    previous = len(panel._session.code_history)
    before_extraction = len(extractions)
    send("创建长方体，最小角点 (-18,-14,2)，沿 XYZ 正方向的尺寸为46×32×16。顶面向下切一个深6的矩形盲槽，世界坐标 X 从 -12 到 2，Y 从 -8 到 1。", [pocket(x=-9), pocket(z=1), pocket()], measured=True)
    assert len(extractions) == before_extraction and len(panel._session.code_history) == previous + 1
    assert all(item[1].diagnostic["code"] == "target_mismatch" for item in observations[-3:-1])
    rows = panel._session.design_reports[-1]["rows"]
    assert any(row["kind"] == "material" and row["status"] == "pass" for row in rows)
    assert "缺料" in panel.check_display.toPlainText()
    shape = doc.Objects[0].Shape
    assert math.isclose(shape.Volume, 46 * 32 * 16 - 14 * 9 * 6)
    assert shape.isInside(FreeCAD.Vector(-11.99, -7.99, 11.99), 1e-7, False)
    assert not shape.isInside(FreeCAD.Vector(-11.99, -7.99, 12.01), 1e-7, False)
    assert len(doc.Objects) == 1
    save_view("-pocket")
    print("PASS equal-volume shifted and opposite-side pockets rejected, live floor remeasured", flush=True)

    def section(x):
        path = [[-9, 3], [23, 3], [23, 20], [x+9, 20], [x+9, 12], [x, 12], [x, 20], [-9, 20]]
        node = dict(op="extrude", id="part", plane="XZ", origin=[0, 9, 0], profile=path, distance=14)
        return ("apply_features", {"plan": dict(nodes=[node], output="part")})

    send("新建单个实体。在世界 Y=9 的平面上，按世界 (X,Z) 坐标依次连接 (-9,3)、(23,3)、(23,20)、(14,20)、(14,12)、(5,12)、(5,20)、(-9,20) 并闭合，向 -Y 拉伸14。", [section(2), section(5)], measured=True)
    assert observations[-2][1].diagnostic["code"] == "target_mismatch"
    assert len(extractions) == before_extraction
    shape = doc.Objects[0].Shape
    assert len(doc.Objects) == len(shape.Solids) == 1 and math.isclose(shape.Volume, (32 * 17 - 9 * 8) * 14)
    assert shape.isInside(FreeCAD.Vector(4.99, 0, 17), 1e-7, False)
    assert not shape.isInside(FreeCAD.Vector(5.01, 0, 17), 1e-7, False)
    save_view("-profile-cut")
    print("PASS equal-area notch shift rejected before publishing the requested section", flush=True)

    # The ambiguous axis cannot be filled in from a candidate. Once the user
    # specifies it, reject a mirrored sector even though the volume matches.
    revolved = dict(params={"sweep": 270, "rim": 20}, output="turned", nodes=[
        dict(id="turned", op="revolve", plane="XZ", axis="V", angle="$sweep",
             profile=[[6, 0], ["$rim", 0], ["$rim", 5], [12, 5], [12, 16], [6, 16]]),
    ])
    turn_request = ("新建单个实体。在 XZ 平面依次连接 (6,0)、(20,0)、(20,5)、(12,5)、(12,16)、(6,16) 并闭合，"
                    "绕 Z 轴旋转270度。")
    send(turn_request.replace("Z 轴", "中心轴"),
         [[], ("apply_features", {"plan": revolved})], success=False)
    assert any(row["status"] == "unknown" for row in panel._session.design_reports[-1]["rows"])
    mirrored = dict(revolved, params=dict(revolved["params"], sweep=-270))
    previous = len(panel._session.code_history)
    send(turn_request, [("apply_features", {"plan": mirrored}), ("apply_features", {"plan": revolved})],
         measured=True)
    assert observations[-2][1].diagnostic["code"] == "target_mismatch"
    assert len(panel._session.code_history) == previous + 1
    assert any(row["kind"] == "material" and row["status"] == "pass"
               for row in panel._session.design_reports[-1]["rows"])
    assert len(doc.Objects) == 1
    shape = doc.Objects[0].Shape
    shape.check(True)
    full = math.pi * ((20**2 - 6**2) * 5 + (12**2 - 6**2) * 11)
    assert math.isclose(shape.Volume, full * .75)
    assert shape.isInside(FreeCAD.Vector(7, 7, 10), 1e-7, False)
    assert not shape.isInside(FreeCAD.Vector(7, -7, 10), 1e-7, False)
    save_view("-revolve")
    before_manual = len(requests), len(extractions)
    record = doc.Objects[0].CadAgentPlan

    def edit_revolution():
        dialog = QApplication.activeModalWidget()
        try:
            assert isinstance(dialog, ParamsDialog)
            assert dialog.feature_table.item(0, 1).text() == t("feature_op_revolve")
            assert dialog.table.item(1, 0).text() == "sweep"
            item = dialog.table.item(1, 1)
            item.setText("361")
            assert not dialog._ok_button.isEnabled() and "turned.angle" in dialog.hint.text()
            item.setText("-90")
            assert dialog._ok_button.isEnabled() and doc.Objects[0].CadAgentPlan == record
            dialog._ok_button.click()
        except Exception as exc:
            errors.append(exc)
            if dialog:
                dialog.reject()

    QTimer.singleShot(250, edit_revolution)
    panel.btn_params.click()
    if errors:
        raise errors[0]
    shape = doc.Objects[0].Shape
    assert math.isclose(shape.Volume, full * .25)
    assert not shape.isInside(FreeCAD.Vector(7, 7, 10), 1e-7, False)
    assert shape.isInside(FreeCAD.Vector(7, -7, 10), 1e-7, False)
    panel.btn_undo.click()
    QApplication.processEvents()
    doc = FreeCAD.ActiveDocument
    assert doc.Objects[0].CadAgentPlan == record and math.isclose(doc.Objects[0].Shape.Volume, full * .75)
    assert before_manual == (len(requests), len(extractions))
    print("PASS live revolve, ambiguous axis unconfirmed, opposite sweep rejected, angle limit and undo", flush=True)

    # A repeated verification cannot supply a missing target. The panel
    # should stop without asking for a final claim or altering the document.
    before_stall = (doc.Objects[0].CadAgentPlan, snapshot_count(), list(panel._session.code_history))
    send("只核对当前模型的表面粗糙度是否为1.6。", [
        [], ("verify_geometry", {}), ("verify_geometry", {"object": doc.Objects[0].Name}),
        ("verify_geometry", {"document": doc.Name, "object": doc.Objects[0].Name}),
    ], success=False, stalled=True)
    assert "unrecognized" in panel._session.design_reports[-1]["gaps"]["reasons"]
    assert t("gap_unrecognized") in panel.check_display.toPlainText()
    assert before_stall == (doc.Objects[0].CadAgentPlan, snapshot_count(), panel._session.code_history)
    print("PASS repeated inspection with unknown evidence ends without an edit or summary request", flush=True)

    # No extraction reply is supplied. Passing a quality check on a blind
    # cut cannot satisfy the requested passage even with correct diameter.
    def cross_cut(span):
        return ("apply_features", {"plan": dict(nodes=[
            dict(id="stock", op="box", size=[28, 25, 30], origin=[-12, -17, -10]),
            dict(id="tool", op="cylinder", radius=3, height=span, axis="X", origin=[-14, -4, 8]),
            dict(id="result", op="cut", left="stock", right="tool"),
        ], output="result")})

    def repair_span(payload):
        # The offline provider can only see the draft id returned over SSE.
        message = payload["messages"][-1]["content"]
        ticket = re.search(r"Draft ([0-9a-f]+) rejected", message)
        assert ticket and "target_mismatch" in message
        schema = next(t["function"]["parameters"] for t in payload["tools"]
                      if t["function"]["name"] == "apply_features")
        assert "repair" in schema["properties"] and "plan" not in schema.get("required", [])
        return ("apply_features", {"repair": {"base": ticket[1], "edits": [
            {"node": "tool", "path": "height", "value": 32},
        ]}})

    prior = len(panel._session.code_history), len(extractions)
    send("新建长方体，最小角点 (-12,-17,-10)，尺寸为28×25×30。沿 X 轴钻直径6的通孔，孔轴位于 Y=-4、Z=8。",
         [cross_cut(25), repair_span], measured=True)
    assert observations[-2][1].diagnostic["code"] == "target_mismatch"
    assert observations[-2][1].diagnostic["stage"] == "preflight"
    assert prior == (len(panel._session.code_history) - 1, len(extractions))
    assert len(doc.Objects) == 1
    assert json.loads(doc.Objects[0].CadAgentPlan)["plan"] == cross_cut(32)[1]["plan"]
    shape = doc.Objects[0].Shape
    assert shape.isValid() and len(shape.Solids) == 1
    assert math.isclose(shape.Volume, 28 * 25 * 30 - math.pi * 9 * 28)
    for x in (-11.99, 2, 15.99):
        assert not shape.isInside(FreeCAD.Vector(x, -4, 10.99), 1e-7, False)
        assert shape.isInside(FreeCAD.Vector(x, -4, 11.01), 1e-7, False)
    check_usage(panel, preview)
    save_view("-passage")
    print("PASS blind cut rejected before kernel, single field repaired over SSE and measured without extraction",
          flush=True)

    def patterned(op, points, **options):
        # Request positions and test probes are independent of the transform.
        n = len(points)
        plan = dict(params={"copies": n}, output="result", nodes=[
            dict(id="stock", op="box", origin=[-35, -41, -1], size=[86, 76, 10]),
            dict(id="drill", op="cylinder", origin=[*points[0], -2], height=12, radius=3),
            dict(id="tools", op=op, input="drill", count="$copies", **options),
            dict(id="result", op="cut", left="stock", right="tools"),
        ])
        quote = f"沿 Z 方向钻 {n} 个直径 6 的通孔"
        text = ("创建长方体，最小角点 (-35,-41,-1)，尺寸为86×76×10。" + quote
                + "，孔轴的世界 XY 坐标分别是 " + "、".join(f"({x},{y})" for x, y in points) + "。")
        bad = json.loads(json.dumps(plan))
        if op == "linear_pattern":
            bad["nodes"][2]["step"] = [-24, 8, 0]  # Just the final cutter misses.
            issue = "empty_cut"
        else:
            bad["nodes"][2]["angle"] = 180
            issue = "target_mismatch"
        history = len(panel._session.code_history)
        send(text, [("apply_features", {"plan": bad}), ("apply_features", {"plan": plan})],
             measured=True)
        assert observations[-2][1].diagnostic["code"] == issue
        assert len(panel._session.code_history) == history + 1
        assert len(doc.Objects) == 1 and json.loads(doc.Objects[0].CadAgentPlan)["plan"] == plan
        measure_plate(points)
        save_view("-" + op)

    def measure_plate(points):
        shape = doc.Objects[0].Shape
        shape.check(True)
        assert len(shape.Solids) == 1
        assert math.isclose(shape.Volume, 86 * 76 * 10 - len(points) * 90 * math.pi)
        for x, y in points:
            for z in (-0.98, 4, 8.98):
                assert not shape.isInside(FreeCAD.Vector(x + 2.98, y, z), 1e-7, False)
                assert shape.isInside(FreeCAD.Vector(x + 3.02, y, z), 1e-7, False)

    patterned("linear_pattern", [(32, -15), (16, -7), (0, 1), (-16, 9)], step=[-16, 8, 0])
    arc_points = [(27, -4), (5, -26), (-17, -4)]
    patterned("polar_pattern", arc_points, origin=[5, -4, 0], angle=-180)
    if preview:
        evidence_panel = preview.with_name(preview.stem + "-finish.png")
        assert not evidence_panel.exists()
        capture_panel(evidence_panel)
    record = doc.Objects[0].CadAgentPlan
    before_manual = len(requests), len(extractions)

    def edit_pattern():
        dialog = QApplication.activeModalWidget()
        try:
            assert isinstance(dialog, ParamsDialog)
            table = dialog.feature_table
            assert table.item(2, 1).text() == t("feature_op_polar_pattern")
            assert dialog.table.item(0, 0).text() == "copies"
            field = dialog.table.item(0, 1)
            for invalid in ("1", "3.5", "65"):
                field.setText(invalid)
                assert not dialog._ok_button.isEnabled()
            field.setText("5")
            assert {table.item(i, 0).text() for i in range(table.rowCount())
                    if table.item(i, 3).text() == t("rebuild")} == {"tools", "result"}
            assert dialog._ok_button.isEnabled() and doc.Objects[0].CadAgentPlan == record
            if editor_preview:
                path = Path(editor_preview)
                dest = path.with_name(path.stem + "-pattern-editor.png")
                assert not dest.exists() and dialog.grab().save(str(dest), "PNG")
            dialog._ok_button.click()
        except Exception as exc:
            errors.append(exc)
            if dialog:
                dialog.reject()

    QTimer.singleShot(250, edit_pattern)
    panel.btn_params.click()
    if errors:
        raise errors[0]
    d = 11 * math.sqrt(2)
    measure_plate([*arc_points, (5-d, -4-d), (5+d, -4-d)])
    save_view("-pattern-edited")
    panel.btn_undo.click()
    QApplication.processEvents()
    doc = FreeCAD.ActiveDocument
    assert doc.Objects[0].CadAgentPlan == record
    measure_plate(arc_points)
    assert before_manual == (len(requests), len(extractions))
    print("PASS pattern cut, measured completion, partial miss, reversed arc, count edit and undo", flush=True)
    # First try an ambiguous face. The successful attachment is then exercised
    # through a bounded AI edit and the offline literal command on this same plan.
    nodes = [
        dict(id="solid", op="box", size=[50, "$width", 12], anchor="center"),
        dict(id="seed", op="cylinder", radius="$radius", height=20, anchor="center"),
        dict(id="placed", op="attach", input="seed", offset=[0, 0, -6],
             reference=dict(node="solid", kind="plane", direction="Z")),
        dict(id="part", op="cut", left="solid", right="placed"),
    ]
    plan = dict(params={"radius": 3, "width": 22}, nodes=nodes, output="part")
    ambiguous = json.loads(json.dumps(plan))
    del ambiguous["nodes"][2]["reference"]["direction"]
    send("新建长50、宽22、高12的实体，中心通孔直径6", [
        [dict(kind="bore_group", centered=True, through=True, diameter=6, source="中心通孔直径6")],
        ("apply_features", {"plan": ambiguous}), ("apply_features", {"plan": plan}),
    ], measured=True)
    assert observations[-2][1].diagnostic["code"] == "ambiguous_reference"
    assert "Use verify_geometry for a comparison" not in observations[-1][1]
    original_history = get_code_history()
    send("只把通孔直径改为8毫米，其他保持不变。；修改范围 (-4,-4,-6) 到 (4,4,6) mm", [
        ("apply_features", {"changes": {"width": 26, "radius": 4}}),
        ("apply_features", {"changes": {"radius": 4}}),
    ], measured=True)
    assert observations[-2][1].diagnostic["code"] == "outside_regions"
    assert len(get_code_history()) == len(original_history) + 1
    assert {x["function"]["name"] for x in requests[-1]["tools"]} == {"apply_features", "verify_geometry", "set_view"}
    assert "user bounds" in observations[-1][1]
    shape = doc.Objects[0].Shape
    assert math.isclose(shape.Volume, 12 * (1100 - math.pi * 16))
    assert not shape.isInside(FreeCAD.Vector(3.99, 0, 5.99), 1e-7, False)
    assert shape.isInside(FreeCAD.Vector(4.01, 0, -5.99), 1e-7, False)
    before_local = (len(requests), len(extractions), len(captures))

    def local(text):
        transcript = panel.chat_display.toPlainText()
        panel.text_input.setPlainText(text)
        panel.btn_send.click()
        QApplication.processEvents()
        assert before_local == (len(requests), len(extractions), len(captures)) and not panel._turn_active
        assert panel._loop is None and panel._controller is None and not panel._live_threads()
        assert panel.token_label.text() == t("local_usage")
        return panel.chat_display.toPlainText()[len(transcript):]

    def stamp():
        return (doc.Objects[0].CadAgentPlan, doc.Objects[0].Shape.Volume,
                snapshot_count(), doc.UndoCount, get_code_history())

    before = stamp()
    local("只展示底视图，不要修改几何")
    assert panel.token_label.toolTip() == t("local_view")
    for _ in range(20):
        QApplication.processEvents()
        time.sleep(.025)
    rotation = FreeCADGui.activeDocument().activeView().getCameraOrientation()
    assert rotation.multVec(FreeCAD.Vector(0, 0, 1)).z < -.999
    local("切换到俯视图并适合窗口")
    for _ in range(20):
        QApplication.processEvents()
        time.sleep(.025)
    rotation = FreeCADGui.activeDocument().activeView().getCameraOrientation()
    assert rotation.multVec(FreeCAD.Vector(0, 0, 1)).z > .999
    measurements = local("测量当前模型的尺寸、体积和实体数量")
    assert panel.token_label.toolTip() == t("local_measure")
    assert f"{before[1]:.9f} mm³" in measurements
    assert f"volume={before[1]:.9f} mm3" in panel._journal.entries[-1]["reading"]
    for field, expected in [
        ("solid_count", "实体数量是否为 1"), ("center", "包围盒中心是否为 (0,0,0) mm"),
        ("volume", f"体积是否为 {12 * (1100 - math.pi * 16):.9f} mm³"), ("size", "整体尺寸是否为 50×22×12 mm"),
    ]:
        assert t("read_matches") in local("核对当前模型的" + expected)
        assert f"Geometry checks passed: {field}" in panel._journal.entries[-1]["reading"]
    discrepancy = local("核对当前模型的整体尺寸是否为 51×22×12 mm")
    assert "50 × 22 × 12" in discrepancy and "51 × 22 × 12" in discrepancy
    assert "measured (50.0, 22.0, 12.0)" in panel._journal.entries[-1]["reading"]
    assert panel.model_status.text() == t("read_mismatch") and "Geometry unverified" not in discrepancy
    assert stamp() == before
    if preview:
        capture_panel(local_path)
    local("把参数 radius 改为 5；修改范围 (-4,-4,-6) 到 (4,4,6)")
    assert stamp() == before
    print("PASS local views, measurement, comparison, discrepancy and rollback without model calls", flush=True)
    local("/edit radius=5；修改范围 (-4,-4,-6) 到 (4,4,6)")
    assert stamp() == before
    local("/edit radius=5, width=23；修改范围 (-5,-5,-6) 到 (5,5,6)")
    assert stamp() == before
    local("/edit radius=5；修改范围 (-5,-5,-6) 到 (5,5,6)")
    assert math.isclose(doc.Objects[0].Shape.Volume, 12 * (1100 - math.pi * 25))
    assert t("feature_recheck_report") in panel.chat_display.toPlainText()
    assert t("local_command") == panel.token_label.toolTip()
    panel.btn_undo.click()
    QApplication.processEvents()
    doc = FreeCAD.ActiveDocument
    assert doc.Objects[0].CadAgentPlan == before[0] and math.isclose(doc.Objects[0].Shape.Volume, before[1])
    assert before_local == (len(requests), len(extractions), len(captures))
    local("把参数 radius 改为 5；修改范围 (-5,-5,-6) 到 (5,5,6)")
    assert math.isclose(doc.Objects[0].Shape.Volume, 12 * (1100 - math.pi * 25))
    local("将参数 radius 设为 4")
    assert math.isclose(doc.Objects[0].Shape.Volume, before[1])
    assert json.loads(doc.Objects[0].CadAgentPlan)["plan"] == json.loads(before[0])["plan"]
    print("PASS two named local edits with kernel volumes and zero text requests", flush=True)
    before_field = stamp()
    local("/feature solid.size[0]=48")
    assert stamp() == before_field
    local("/feature seed.radius=4.5")
    assert math.isclose(doc.Objects[0].Shape.Volume, 12 * (1100 - math.pi * 4.5**2))
    assert not panel._session.design_state
    local("/feature seed.radius=4")
    assert math.isclose(doc.Objects[0].Shape.Volume, before[1])
    print("PASS explicit feature edit, constant refused and named driver restored, zero requests", flush=True)
    print("PASS real attach, bounded AI patch, offline /edit, usage counts, two rejections and undo", flush=True)
    # A premature answer cannot hide a missing deliverable. Allow one
    # restricted retry, reopen its actual output and compare both directions.
    import Part
    out = root / "delivered.step"
    saved = stamp()
    turns = panel._session.user_turn_count()
    send("请导出当前实体为 STEP", [None, ("export_step", {"filename": str(out)})])
    restored = ChatSession.from_dict(panel._session.to_dict())
    assert restored.user_turn_count() == turns + 1
    assert any("CAD QUALITY GATE:" in restored.messages[pos-1]["content"] for pos in restored.feedback)
    panel._restore_chat_display(restored)
    assert "CAD QUALITY GATE:" not in panel.chat_display.toPlainText()
    assert "请导出当前实体为 STEP" in panel.chat_display.toPlainText()
    assert restored.rejected_replies and restored.rejected_replies[-1][1] == "Finished."
    assert any("以下回复未采纳" in text and "Finished." in text for text in panel._reply_notes)
    print("PASS internal retry preserved for the model, hidden on reload and excluded from user turns", flush=True)
    assert {x["function"]["name"] for x in requests[-2]["tools"]} == {"export_step"}
    assert not requests[-1].get("tools") and stamp() == saved
    exported = Part.read(str(out))
    actual = doc.Objects[0].Shape
    assert exported.isValid() and len(exported.Solids) == 1
    assert math.isclose(exported.Volume, actual.Volume, abs_tol=1e-5)
    assert actual.cut(exported).Volume < 1e-5 and exported.cut(actual).Volume < 1e-5
    print("PASS missing export restricted retry, real STEP round trip and two material differences", flush=True)
    # With all requirements grounded there is no scripted model summary.
    panel.chat_display.clear()
    send(request, [targets, execute(base), execute(drill)], measured=True)
    assert panel._session.design_reports[-1]["rows"] == report["rows"]
    final_shape = FreeCAD.ActiveDocument.Objects[0].Shape
    assert final_shape.isValid() and len(final_shape.Solids) == 1
    assert math.isclose(final_shape.Volume, 20000 * math.pi, abs_tol=1e-5)
    assert abs(final_shape.BoundBox.ZMin) < 1e-6 and abs(final_shape.BoundBox.ZMax - 10) < 1e-6
    for x, y, radius in [(0, 0, 20), (35, 0, 5), (-35, 0, 5), (0, 35, 5), (0, -35, 5)]:
        for z in (.01, 5, 9.99):
            for dx, dy in ((0, 1), (0, -1), (1, 0), (-1, 0)):
                for distance, inside in ((0, False), (radius-.01, False), (radius+.01, True)):
                    p = FreeCAD.Vector(x+dx*distance, y+dy*distance, z)
                    assert final_shape.isInside(p, 1e-7, False) == inside
    print("PASS five checks and independent through-wall probes, no summary request", flush=True)
    if preview:
        panel.pages.setCurrentIndex(1)
        capture(panel, preview, "complete")
        from PySide6.QtCore import QUrl
        group = next(i for i, row in enumerate(panel._reports[-1]["rows"]) if row.get("count") == 4)
        panel.check_display.anchorClicked.emit(QUrl(f"highlight:{group}"))
        assert panel._locator.node is not None and "4" in panel.locate_hint.text(), panel.locate_hint.text()
        highlighted = preview.with_name(preview.stem + "-group.png")
        assert not highlighted.exists()
        FreeCADGui.activeDocument().activeView().saveImage(str(highlighted), 900, 680, "Current")
        assert not QImage(str(highlighted)).isNull()
        panel.pages.setCurrentIndex(0)
        for _ in range(20):
            QApplication.processEvents()
            time.sleep(.025)
        capture_panel(preview)
        from ui.strings import t
        short_chat = panel.chat_display.toPlainText()
        assert short_chat.count(t("chat_report")) == 1 and short_chat.count(request) == 1
        assert t("design_extracting") not in short_chat and t("design_measured") not in short_chat
        assert t("design_measured_complete", count=5) in short_chat
        assert "checks:" in panel.chat_display.toHtml() and not panel.token_label.isVisible()
        print("PASS single concise chat outcome with full report link", flush=True)
        FreeCADGui.activeDocument().activeView().saveImage(str(model), 900, 680, "Current")
        assert not QImage(str(model)).isNull()
        print("PASS workbench panel and native model previews", flush=True)
    panel_module.dispatch_panel_tool = original_dispatch
    from verify_usage_dialog import verify_usage_dialog
    from verify_evidence_coverage import verify_evidence_coverage
    verify_usage_dialog(panel, preview)
    verify_evidence_coverage()
    verify_models()
    verify_request_failure()
    verify_stop()
    run_panel_checks(panel, lambda: (len(requests), len(extractions), len(captures)), preview)
    from verify_inspection_view import verify_inspection_view
    verify_inspection_view(panel, preview)
    spatial_checks()


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preview")
    parser.add_argument("--dark", action="store_true", help="Use a dark Qt palette in the isolated GUI.")
    parser.add_argument("--panel-only", action="store_true", help="Run local evidence and activity checks only.")
    parser.add_argument("--intent-only", action="store_true", help="Run only design and spatial review GUI checks.")
    parser.add_argument("--models-only", action="store_true", help="Run only native and assembly GUI checks.")
    parser.add_argument("--examples", type=Path, help="New directory for the synthetic FCStd examples.")
    parser.add_argument("--editor-preview", help="Save the isolated live parameter dialog to a new PNG.")
    args = parser.parse_args()
    if "FreeCAD" in sys.modules:
        raise SystemExit("Run in a fresh interpreter.")
    with tempfile.TemporaryDirectory(prefix="cadagent_gui_", ignore_cleanup_errors=True) as directory:
        home = Path(directory)
        _isolated_home(home)
        try:
            run(home, args.preview, args.editor_preview, args.models_only, args.examples, args.panel_only, args.dark,
                args.intent_only)
        finally:
            import FreeCAD
            if FreeCAD.GuiUp:
                import FreeCADGui
                for name in list(FreeCAD.listDocuments()):
                    FreeCAD.closeDocument(name)
                FreeCADGui.getMainWindow().hide()
            logging.shutdown()
