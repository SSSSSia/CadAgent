"""Synthetic designs through the real FreeCAD kernel and workbench. No provider."""
from __future__ import annotations

import math


def _assembly(depth):
    """A side span, a stepped cut and a separate trimming operation."""
    return dict(params=dict(trim=depth, clearance=6), nodes=[
        dict(id="stock", op="box", size=[30, 24, 18]),
        dict(id="tool", op="box", size=[24, 16, 14], origin=[3, 4, 4]),
        dict(id="voided", op="cut", left="stock", right="tool", keep_clear=True),
        dict(id="frame", op="add_arch", input="voided", axis="X", side="-Y", radius=1,
             span=18, gap="$clearance"),
        dict(id="second", op="box", size=[8, 8, "$trim"], origin=[11, 8, 0]),
        dict(id="finished", op="cut", left="frame", right="second"),
    ], output="finished")


def _brief():
    return dict(solids=1, assumptions=["保留支撑和通道", "外形由装配空间决定"])


def _envelope(shape, box, *, exact):
    b = shape.optimalBoundingBox(False, False)
    for i, axis in enumerate("XYZ"):
        low, high = getattr(b, axis+"Min"), getattr(b, axis+"Max")
        assert low >= box.lo[i]-1e-5 and high <= box.hi[i]+1e-5
        if exact or box.tight[i]:
            assert abs(low-box.lo[i]) < 1e-5 and abs(high-box.hi[i]) < 1e-5


def run_open_checks(report, workdir):
    from pathlib import Path

    import FreeCAD as App
    import Part
    from FreeCAD import Vector as V

    from agent.feature_model import _build
    from agent.intent_review import IntentReview
    from core.arc_sweep import Arc
    from core.feature_plan import FeatureError, impacted
    from core.spatial_checks import measure_spatial
    from core.witness_regions import Regions

    assert not App.listDocuments() and not App.GuiUp
    for start, via, end in [
        ([9, 0, 0], [0, 9, 0], [-9, 0, 0]),
        ([0, 0, 11], [9, 0, 0], [0, 0, -11]),
        ([1, 3, 0], [-6, 6, 2], [4, -3, 3]),
        ([10, 0, 0], [-10, 0, 0], [0, -10, 0]),
        ([10, 5, 8], [3, -3, 2], [5, 6, 7]),
    ]:
        node = dict(id="curve", op="arc_sweep", radius=1.2, start=start, via=via, end=end)
        plan = dict(nodes=[node], output="curve")
        arc = Arc.from_node(node)
        shape = _build(plan, submitted=True).shape
        shape.check(True)
        assert len(shape.Solids) == 1 and shape.isInside(V(*via), 1e-7, False)
        assert abs(shape.Volume - math.pi * 1.2**2 * arc.bend * arc.angle) < 1e-6
        _envelope(shape, Regions(plan).bounds["curve"], exact=True)
    report(True, "Open design / five 3D minor and major arc sweeps, volume and extent")

    pivot = [3, 7, 1]
    for axis in ("X", "-Y", "Z"):
        for angle in (90, -17):
            plan = dict(nodes=[
                dict(id="a", op="box", size=[10, 12, 25]),
                dict(id="b", op="cylinder", height=26, radius=3, origin=[5, 6, 0]),
                dict(id="c", op="cut", left="a", right="b", keep_clear=True),
                dict(id="r", op="rotate", input="c", axis=axis, origin=pivot, angle=angle),
            ], output="r")
            model = _build(plan, submitted=True)
            s = model.shape
            assert abs(s.Volume - (10*12 - math.pi*9)*25) < 1e-5
            assert model.clearance_readings[0]["refilled_mm3"] == 0
            reference = App.Rotation(V(*{"X": (1, 0, 0), "-Y": (0, -1, 0), "Z": (0, 0, 1)}[axis]), angle)
            for p, inside in [((5, 6, 14), False), ((9, 2, 14), True)]:
                moved = V(*pivot) + reference.multVec(V(*p)-V(*pivot))
                assert s.isInside(moved, 1e-7, False) is inside
            _envelope(s, Regions(plan).bounds["r"], exact=True)
    report(True, "Open design / rigid rotation, real world probes and protected cut transport")

    for side in ("+X", "-X", "+Y", "-Y"):
        for gap in (20, 34):
            plan = dict(nodes=[
                dict(id="a", op="cylinder", radius=40, height=100),
                dict(id="b", op="cylinder", radius=37, height=95, origin=[0, 0, 5]),
                dict(id="c", op="cut", left="a", right="b", keep_clear=True),
                dict(id="d", op="add_arch", input="c", side=side, axis="Z", span=60, gap=gap, radius=4),
            ], output="d")
            check = IntentReview("设计一个自由形体")
            check.bind(dict(plan=plan, intent=_brief()), None)
            model = _build(plan, submitted=True)
            shape = model.shape
            assert shape.getTolerance(1) <= 1e-4 and len(shape.Solids) == 1
            assert not check.check(shape, model)
            assert model.clearance_readings[0]["refilled_mm3"] == 0
            _envelope(shape, Regions(plan).bounds["d"], exact=True)
    report(True, "Open design / round supports, two regimes of bend, contact, retained walls and tolerance")

    check = IntentReview("帮我设计一个自由形体")
    try:
        check.bind(dict(plan=_assembly(4), intent=_brief()), None)
    except FeatureError as exc:
        assert exc.diagnostic["code"] == "backing_removed" and not check.brief
    else:
        raise AssertionError("Lost backing silently converted into a through cut")
    intent = dict(_brief(), openings=[dict(node="voided", axis="+Z", kind="recess")])
    check.bind(dict(plan=_assembly(4), intent=intent), None)
    before = check.brief.data
    open_shape = _build(_assembly(4), submitted=True).shape
    failed = check.check(open_shape)
    assert any(f["spec"]["kind"] == "opening" and f["measured"]["back_material"] == 0 for f in failed)
    assert open_shape.common(Part.makeLine(V(15, 12, -10), V(15, 12, 30))).Length == 0
    # Correct only the second cut. No recomputation of frozen probes.
    plan = _assembly(3)
    check.bind(dict(plan=plan), None)
    model = _build(plan, submitted=True)
    s = model.shape
    s.check(True)
    assert check.brief.data == before and not check.check(s, model)
    assert abs(s.common(Part.makeLine(V(15, 12, -10), V(15, 12, 30))).Length-1) < 1e-6
    assert abs(s.Volume - (30*24*18 - 24*16*14 - 8*8*3 + math.pi*(2+6+6*math.pi))) < 1e-5
    assert s.distToShape(Part.makeLine(V(15, -3, -3), V(15, -3, 22)))[0] > 2.99
    severed = s.cut(Part.makeBox(4, .15, 4, V(4, -.35, 7)))
    blocked = s.fuse(Part.makeBox(2, 7, 2, V(14, -6.5, 8)))
    for candidate, kind in [(severed, "material_path"), (blocked, "sections")]:
        assert candidate.isValid() and len(candidate.Solids) == 1
        readings = measure_spatial(candidate, check.brief)
        assert any(r["status"] == "fail" and r["spec"]["kind"] == kind for r in readings), readings
    report(True, "Open design / reject through breach, severed joint and blocked window despite one solid")

    changed = _assembly(3)
    changed["params"]["clearance"] = 10
    rebuilt = _build(changed, previous=model, dirty=impacted(changed, ["clearance"]))
    assert rebuilt.rebuilt == ["frame", "finished"]
    assert abs(rebuilt.shape.Volume - _build(changed).shape.Volume) < 1e-6
    assert abs(rebuilt.shape.optimalBoundingBox(False, False).YMin + 12) < 1e-5
    doc = App.newDocument("OpenForm")
    try:
        model.publish(doc)
        doc.recompute()
        path = Path(workdir) / "OpenForm.FCStd"
        doc.saveAs(str(path))
        App.closeDocument(doc.Name)
        doc = App.openDocument(str(path))
        obj, = doc.Objects
        reopened = obj.Shape
        assert all(r["status"] == "pass" for r in measure_spatial(reopened, check.brief))
        assert not reopened.cut(s).Solids and not s.cut(reopened).Solids
    finally:
        for name in list(App.listDocuments()):
            App.closeDocument(name)
    report(True, "Open design / local driver edit, FCStd reopen, symmetric solid difference and fixed probes")


def verify_open_ui(panel, send, preview, doc):
    """Exercise two real kernel candidates through two fixed SSE responses."""
    import re
    import time
    from unittest.mock import patch

    import FreeCADGui as Gui
    import Part
    from FreeCAD import Vector as V
    from PySide6.QtCore import QThread
    from PySide6.QtWidgets import QApplication

    from core.feature_plan import decode
    from core.snapshot import snapshot_count
    from ui.strings import t
    from verify_panel_ui import capture

    def repair(payload):
        # This callback runs in the network worker. Do not touch Qt or CAD.
        message = payload["messages"][-1]["content"]
        base = re.search(r"Draft ([a-f0-9]+) rejected", message)
        assert base and "spatial_mismatch" in message
        return "apply_features", dict(repair=dict(base=base[1], params=dict(trim=3)))

    live = []
    refresh = panel._refresh_banner
    saved = set()

    def watch():
        refresh()
        if not panel._turn_active:
            return
        assert QThread.currentThread() is QApplication.instance().thread()
        phase = panel._progress.phase
        live.append((phase, panel.model_status.text(), panel.model_detail.text()))
        if phase == "adapt":
            assert not doc.Objects and snapshot_count() == before
            assert "0 mm" in panel.model_detail.text()
            visible = panel.chat_display.shows_last_step(panel.model_detail.text())
            assert panel.model_detail.isVisible() != visible
            assert panel.working.isVisible()
            assert panel.btn_session.isEnabled() and not panel.btn_new_session.isEnabled()
            assert panel.model_status.fontMetrics().horizontalAdvance(panel.model_status.text()) <= panel.model_status.width()
            if preview and phase not in saved:
                path = preview.with_name(preview.stem + "-open-retry.png")
                assert not path.exists() and panel.grab().save(str(path), "PNG")
                saved.add(phase)

    view = Gui.activeDocument().activeView()
    view.viewTop()
    before = snapshot_count()
    intent = dict(_brief(), openings=[dict(node="voided", axis="+Z", kind="recess")])
    first = "apply_features", dict(plan=_assembly(4), intent=intent)
    with patch.object(panel, "_refresh_banner", watch):
        send("帮我设计一个小物件", [first, repair], planned=True)
    phases = [phase for phase, _, _ in live]
    order = ("design", "draft", "build", "measure", "adapt", "retry", "recheck")
    assert all(key in phases for key in order), phases
    assert [phases.index(key) for key in order] == sorted(phases.index(key) for key in order)
    assert not any("apply_features" in title+detail or "spatial_mismatch" in title+detail
                   for _, title, detail in live)
    obj, = doc.Objects
    assert decode(obj.CadAgentPlan)["params"]["trim"] == 3
    assert panel._loop.budget.calls == 2 and len(panel._session.code_history) == 1
    assert snapshot_count() == before+1
    shape = obj.Shape
    shape.check(True)
    line = Part.makeLine(V(15, 12, -10), V(15, 12, 30))
    assert len(shape.Solids) == 1 and abs(shape.common(line).Length-1) < 1e-6
    report = panel._session.design_reports[-1]
    assert not report["coverage"]["complete"] and report["intent"]["stage"] == "document"
    assert panel.model_status.text() == t("intent_draft")
    assert not panel.btn_details.isVisible() and panel.pages.count() == 2
    chat = panel.chat_display.toPlainText()
    marks = ("建模", "发现", "0 mm", "调整", "4 → 3 mm", "复测", "余料 1 mm", t("chat_report"))
    assert all(m in chat for m in marks), chat
    assert [chat.index(m) for m in marks] == sorted(chat.index(m) for m in marks), chat
    assert not any(word in chat for word in ("apply_features", "spatial_mismatch", "已核验", "trim",
                                              "保留支撑和通道", "Features", "Draft")), chat
    for _ in range(20):
        QApplication.processEvents()
        time.sleep(.025)
    assert panel.chat_display.horizontalScrollBar().maximum() == 0
    capture(panel, preview, "open-chat")
    from verify_panel_ui import check_disclosure
    check_disclosure(panel, preview)
    direction = view.getViewDirection()
    assert direction.z < -.8 and direction.y > 0, direction
    w, h = view.getSize()
    points = [view.getPointOnScreen(v) for v in shape.tessellate(.04)[0]]
    assert all(0 <= x < w and 0 <= y < h for x, y in points)
    assert max(p[0] for p in points)-min(p[0] for p in points) > .1*w
    if preview:
        path = preview.with_name(preview.stem + "-open-solid.png")
        assert not path.exists()
        view.saveImage(str(path), 900, 680, "Current")
    print("PASS Open design / live feedback, rejected breach, scoped retry, measured backing, single publish and view",
          flush=True)


def verify_react_ui(panel, send, preview, doc):
    """Text-only fallback, a preflight failure, one real solid and a history round trip."""
    import json
    import re

    import Part
    from FreeCAD import Vector as V
    from PySide6.QtWidgets import QApplication

    from core.session import ChatSession
    from ui.strings import t
    from verify_panel_ui import capture

    def xml(note, **payload):
        return note + '\n<tool name="apply_features">' + json.dumps(payload) + '</tool>'

    def repair(payload):
        assert not payload.get("tools")
        message = payload["messages"][-1]["content"]
        base = re.search(r"Draft ([a-f0-9]+) rejected", message)
        assert base and "backing_removed" in message
        return xml("第二版方案说明", repair=dict(base=base[1], params=dict(trim=3)), intent=_brief())

    first = xml("第一版声称高度 999 mm，已通过检查。", plan=_assembly(4), intent=_brief())
    request = "能帮我设计一个小物件吗？"
    send(request, [first, repair], planned=True)
    obj, = doc.Objects
    assert len(obj.Shape.Solids) == 1 and obj.Shape.isValid()
    assert math.isclose(obj.Shape.common(Part.makeLine(V(15, 12, -2), V(15, 12, 20))).Length, 1)
    assert panel._loop.mode == "react" and panel._loop.budget.calls == 2
    assert len(panel._session.code_history) == 1
    assert panel._session.design_reports[-1]["progress"]["finding"] == "backing_removed"
    assert len(panel._reply_notes) == 1
    notes = panel._reply_notes[0]
    assert "999" in notes and "第二版" in notes and "apply_features" not in notes
    chat = panel.chat_display.toPlainText()
    assert chat.count(request) == 1 and t("intent_notes") in chat and t("chat_report") in chat
    assert all(x in chat for x in ("可能切穿", "再试", "实测", "余料 1 mm")), chat
    assert not any(x in chat for x in ("复测", "999", "<tool", "apply_features", "Draft", "第一版声称"))
    capture(panel, preview, "react-chat")
    original = obj.Shape.hashCode()
    saved = ChatSession.from_dict(panel._session.to_dict())
    panel._restore_chat_display(saved)
    QApplication.processEvents()
    chat = panel.chat_display.toPlainText()
    assert panel.pages.count() == 2 and "历史" in panel.model_status.text()
    assert panel._reply_notes == [notes] and "可能切穿" in chat and request in chat
    assert not any(x in chat for x in ("实测", "999", "<tool", "apply_features", "Draft", "第一版声称"))
    assert len(doc.Objects) == 1 and doc.Objects[0].Shape.hashCode() == original
    print("PASS ReAct text fallback, preflight retry, no extra summary, untrusted prose and history isolated",
          flush=True)


def verify_conflict_ui(panel, send, preview, doc, *, through):
    """Repair intent OR geometry on an unbuilt, translated graph. No service calls."""
    import re
    from unittest.mock import patch

    from FreeCAD import Vector
    import Part
    from PySide6.QtWidgets import QApplication

    from core.feature_plan import decode
    from core.session import ChatSession
    from core.snapshot import snapshot_count
    from ui.strings import t
    from verify_panel_ui import capture

    request = "设计一个小物件"
    plan = dict(nodes=[
        dict(id="blank", op="box", size=[40, 26, 18]),
        dict(id="slot", op="box", origin=[3, 4, 3], size=[37, 18, 12]),
        dict(id="relief", op="cut", left="blank", right="slot"),
        dict(id="placed", op="translate", input="relief", offset=[-10, -5, 2])], output="placed")
    spec = dict(node="relief", axis="+X", kind="through")
    first = "apply_features", dict(plan=plan, intent=dict(solids=1, assumptions=[], openings=[spec]))

    def continuation(payload):
        # Only inspect the offline wire format on the worker. No CAD calls.
        msg = payload["messages"][-1]["content"]
        base = re.search(r"Draft ([a-f0-9]+) rejected", msg)
        assert base and "opening_conflict" in msg and "-X" in msg and "No geometry measured" in msg
        assert "kind=recess" in msg and "clear both rays" in msg
        assert "Frozen AI hypotheses" not in payload["messages"][0]["content"]
        fields = next(x["function"]["parameters"] for x in payload["tools"]
                      if x["function"]["name"] == "apply_features")
        assert "intent" in fields["required"] and "repair" in fields["properties"]
        fix = dict(base=base[1])
        if through:
            fix["edits"] = [dict(node="slot", path="origin[0]", value=0),
                            dict(node="slot", path="size[0]", value=40)]
        opening = dict(spec, kind="through" if through else "recess")
        return "apply_features", dict(repair=fix, intent=dict(solids=1, assumptions=[], openings=[opening]))

    before = snapshot_count()
    live = []
    refresh = panel._refresh_banner

    def observe():
        refresh()
        if panel._turn_active and panel._progress.phase == "adapt":
            text = panel.chat_display.toPlainText()
            live.append((len(doc.Objects), snapshot_count(), text))
            if preview and not through and len(live) == 1:
                # No processEvents inside a tool, even for a screenshot.
                path = preview.with_name(preview.stem + "-conflict-live.png")
                assert not path.exists() and panel.grab().save(str(path), "PNG")

    with patch.object(panel, "_refresh_banner", observe):
        send(request, [first, continuation], planned=True)
    assert live and all(n == 0 and stamp == before and "双向贯通" in s and "实测" not in s for n, stamp, s in live)
    assert panel._loop.budget.calls == 2 and panel._loop.intent.preflight_failures == 1
    assert len(panel._session.code_history) == 1 and snapshot_count() == before + 1
    obj, = doc.Objects
    sh = obj.Shape
    sh.check(True)
    assert len(sh.Solids) == 1 and sh.isValid()
    length = 40 if through else 37
    assert math.isclose(sh.Volume, 40 * 26 * 18 - length * 18 * 12, abs_tol=1e-6)
    assert math.isclose(sh.common(Part.makeLine(Vector(-15, 8, 11), Vector(35, 8, 11))).Length,
                        0 if through else 3, abs_tol=1e-6)
    assert (decode(obj.CadAgentPlan) == plan) is not through
    intent = panel._session.design_reports[-1]["intent"]
    assert intent["stage"] == "document" and all(r["status"] == "pass" for r in intent["readings"])
    assert panel._loop.intent.failures == 0
    chat = panel.chat_display.toPlainText()
    assert chat.count("双向贯通") == 1 and chat.index("预检") < chat.index("计划") < chat.index("实测")
    assert t("intent_draft") == panel.result_badge.text() and panel.result_badge.isVisible()
    assert "复测" not in chat and "opening_conflict" not in chat and "apply_features" not in chat
    assert panel.chat_display.horizontalScrollBar().maximum() == 0
    if not through:
        assert "沿用原造型" in chat and "余料 3 mm" in chat, chat
        capture(panel, preview, "conflict-corrected")
    else:
        assert "沿用原造型" not in chat and "余料 3 mm" not in chat, chat
        capture(panel, preview, "conflict-through")
    saved = ChatSession.from_dict(panel._session.to_dict())
    panel._restore_chat_display(saved)
    QApplication.processEvents()
    past = panel.chat_display.toPlainText()
    assert past.count("双向贯通") == 1 and "实测" not in past and "余料 3 mm" not in past
    assert "历史" in panel.result_badge.text() and len(doc.Objects) == 1
    print("PASS opening conflict, preflight and live retry, independent ray and volume, history",
          "through" if through else "recess", flush=True)


def verify_replan_ui(panel, send, doc):
    """Replay three failed attempts, then switch construction in a real document."""
    import math
    import Part
    from FreeCAD import Vector
    from core.snapshot import snapshot_count
    from ui.report_state import summarize_report

    def rejected(span):
        graph = dict(params={"width": 48}, output="end", nodes=[
            dict(id="raw", op="box", size=[{"terms": {"$width": 1}}, 20, 10]),
            dict(id="mask", op="box", size=[12, 20, 10]),
            dict(id="base", op="intersect", left="raw", right="mask"),
            dict(id="end", op="add_arch", input="base", side="+Z", axis="X", span=span, radius=2, gap=10),
        ])
        return "apply_features", dict(intent=dict(assumptions=[], solids=1), plan=graph)

    def alternate(payload):
        tool, = payload["tools"]
        assert tool["function"]["name"] == "execute_code"
        assert "checks" in tool["function"]["parameters"]["properties"]["intent"]["required"]
        assert all("raw 48 -> base at most 12" in m["content"] for m in payload["messages"] if m["role"] == "tool")
        return "execute_code", dict(
            code="a = Part.makeBox(48, 20, 24)\nb = Part.makeBox(28, 22, 14, FreeCAD.Vector(10,-1,5))\n"
                 "result, = a.cut(b).Solids\ncq_show(result, 'Result')",
            intent=dict(assumptions=["两端以横梁相连，中间留出通道。"], solids=1, checks=[
                dict(kind="connected", at=[5, 10, 10], to=[43, 10, 10]),
                dict(kind="clear_path", at=[24, 1, 10], to=[24, 19, 10]),
                dict(kind="material_path", at=[4, 10, 22], to=[44, 10, 22]),
            ]))

    before = snapshot_count()
    send("帮我设计一个小物件", [rejected(36), rejected(36), rejected(24), alternate], planned=True)
    assert panel._loop.budget.calls == 4 and panel._loop.intent.preflight_failures == 3
    assert snapshot_count() == before + 1 and len(panel._session.code_history) == 1
    obj, = doc.Objects
    shape = obj.Shape
    shape.check(True)
    assert shape.isValid() and len(shape.Solids) == 1
    assert math.isclose(shape.Volume, (48*24 - 28*14)*20, abs_tol=1e-6)
    line = Part.makeLine(Vector(24, 10, -1), Vector(24, 10, 25))
    assert math.isclose(shape.common(line).Length, 10, abs_tol=1e-6)
    through = Part.makeLine(Vector(24, -1, 10), Vector(24, 21, 10))
    assert not shape.common(through).Edges
    report = panel._session.design_reports[-1]
    assert report["intent"]["stage"] == "document" and not report["coverage"]["complete"]
    assert all(r["status"] == "pass" for r in report["intent"]["readings"])
    chat = panel.chat_display.toPlainText()
    assert all(text in chat for text in ("求交", "（2 次）", "24 mm", "换方案", "净空"))
    assert report["intent"]["graph_checks"] is False
    status = summarize_report(report)
    assert status["state"] == "partial" and panel.result_badge.text() == status["title"]
    print("PASS preflight replan, one measured solid and one undo entry", flush=True)
