"""Closed geometric controls, distinct from the paired online holdout."""
from __future__ import annotations

import math

REQUESTS = {
    "equal": "这两道槽必须等宽",
    "optional": "两道槽允许不等宽",
    "unspecified": "表面有两道开口",
    "location": "第二处左边界固定在 X=42 mm",
}
# X ranges, equal width required, second low X required, material delta per side.
CONTROLS = (
    ((10, 18, 42, 50), True, True, 0),
    ((9, 19, 43, 49), False, False, 320),
    ((10, 18, 43, 51), True, False, 160),
    ((10, 18, 51, 59), True, False, 1280),
)


def part(spans):
    import Part
    from FreeCAD import Vector
    a, b, c, d = spans
    return Part.makeBox(60, 40, 12).cut(Part.makeBox(b-a, 40, 4, Vector(a, 0, 0))).cut(
        Part.makeBox(d-c, 40, 4, Vector(c, 0, 0)))


def reference_controls():
    """Freeze both the positive cases and the negative cases before adding new measurements."""
    target = part(CONTROLS[0][0])
    rows = []
    for spans, equal, location, delta in CONTROLS:
        shape = part(spans)
        shape.check(True)
        assert shape.isValid() and len(shape.Solids) == 1
        assert math.isclose(shape.Volume, 26240, abs_tol=1e-6)
        assert all(abs(g.Volume-delta) < 1e-6 for g in (shape.cut(target), target.cut(shape)))
        a, b, c, d = spans
        assert ((b-a) == (d-c)) is equal and (c == 42) is location
        expected = dict(equal=equal, optional=None, unspecified=None, location=location)
        rows.append((shape, expected))
    return rows


def inspect_targets():
    from core.design_checks import measure_requirements
    from core.design_requirements import ground_requirements
    from agent.design_state import bare
    observations = []
    for shape, expected in reference_controls():
        for name, text in REQUESTS.items():
            requirements = ground_requirements(text)
            targets = [bare(row) for row in requirements.rows if row["kind"] != "unknown"]
            measured = measure_requirements(shape, targets)
            outcome = ("unknown" if requirements.incomplete else "none" if not measured else
                       measured[0]["status"] if len(measured) == 1 else "ambiguous")
            answer = expected[name]
            wanted = "none" if answer is None else "pass" if answer else "fail"
            observations.append((name, outcome, wanted))
    return observations


def sample_plan(first=8, other=8, center=46):
    """Editable, intentionally neutral test geometry with independent size and position."""
    return dict(params={"u": first, "v": other, "p": center}, nodes=[
        dict(id="start", op="box", size=[60, 40, 12]),
        dict(id="tool1", op="box", size=["$u", 44, 5], origin=[14, 20, -1], anchor="base"),
        dict(id="middle", op="cut", left="start", right="tool1"),
        dict(id="tool2", op="box", size=["$v", 44, 5], origin=["$p", 20, -1], anchor="base"),
        dict(id="result", op="cut", left="middle", right="tool2")
    ], output="result")


def _check(shape, request, expected, contains=""):
    from core.design_checks import measure_requirements
    from core.design_requirements import ground_requirements
    from agent.design_state import bare
    grounded = ground_requirements(request)
    assert not grounded.incomplete, request
    row, = measure_requirements(shape, [bare(r) for r in grounded.rows])
    assert row["status"] == expected and contains in row["measured"], (request, row)
    return row


def run_section_checks(report, workdir):
    from pathlib import Path

    import FreeCAD as App
    import Part
    from FreeCAD import Vector as V

    from agent.cut_review import section_observations
    from agent.feature_model import _build, _confirm_geometry, editor_state
    from core.section_checks import bounds

    assert not App.GuiUp and not App.listDocuments()
    readings = inspect_targets()
    assert len(readings) == 16 and all(x == y for _, x, y in readings), readings
    report(True, "Sections / all 16 predeclared comparisons, including no obligation and free width")
    stock = Part.makeBox(60, 40, 12)
    along = Part.makeBox(8, 20, 24, V(10, 10, -6))
    across = Part.makeBox(8, 20, 12, V(56, 10, 0))
    for tool in (along, across):
        assert abs(stock.common(tool).Volume/tool.Volume-.5) < 1e-8
    a, b = stock.cut(along), stock.cut(across)
    _check(a, "沿Z贯穿的槽，X方向宽8mm", "pass")
    _check(b, "沿Z贯穿的槽，X方向宽8mm", "fail", "宽 4")
    _check(b, "沿Z贯穿的槽，X方向宽4mm，允许开边", "pass")
    _check(b, "沿Z贯穿的槽，X方向宽4mm，不能开边", "fail")
    _check(a, "槽宽8mm", "unknown")
    _check(a, "沿Z贯穿的槽，X方向宽8mm，不能开边", "pass")
    report(True, "Sections / distinguish two 50 percent cuts, intentional open edge and complete width")

    good = part(CONTROLS[0][0])
    partial = good.fuse(Part.makeBox(3, 16, 4, V(42, 10, 0)))
    _check(part((10, 18, 56, 60)), "两条槽截面保持完整", "fail")
    _check(good, "两条槽截面保持完整", "pass")
    _check(part((10, 18, 56, 60)), "两条槽等宽", "fail")
    _check(part((0, 8, 52, 60)), "两条槽等宽", "pass")
    _check(stock.cut(Part.makeBox(8, 40, 4)), "槽宽8mm", "unknown")
    _check(part((0, 8, 52, 60)), "底面两条槽等宽，允许开边", "pass")
    _check(good, "槽宽8mm", "unknown")
    _check(part((10, 18.01, 42, 50)), "两条槽宽8±0.01mm", "unknown", "公差")
    _check(part((10, 18.009, 42, 50)), "两条槽宽8±0.01mm", "pass")
    _check(part((10, 18.011, 42, 50)), "两条槽宽8±0.01mm", "fail")
    _check(part((10, 18.0001, 42, 50)), "两条槽等宽", "unknown", "公差")
    _check(good, "两处槽中心距X最大面分别为 46 和 14 mm", "pass")
    _check(good, "两处槽中心距X最小面分别为 14 和 45 mm", "fail")
    report(True, "Sections / independent position and coverage, user tolerances and kernel uncertainty")

    _check(partial, "在Y=5截面，两处槽等宽", "pass", "仅 Y=5")
    _check(partial, "在Y=15截面，两处槽等宽", "fail", "宽 5")
    _check(partial, "在Y=10截面，两处槽等宽", "unknown")
    _check(partial, "在Y=60截面，两处槽等宽", "unknown")
    _check(partial, "两条槽等宽", "unknown")
    _check(partial, "第二处左边界固定在 X=42 mm", "unknown")
    _check(good.cut(Part.makeCylinder(1, 12, V(44, 22, 0))), "两条槽等宽", "unknown")
    _check(stock, "两条槽等宽", "fail")
    _check(Part.makeCompound([good, Part.makeBox(2, 4, 5, V(99, 99, 99))]), "两条槽等宽", "unknown")
    report(True, "Sections / local refill across two planes, coincident boundary, overlap and multiple bodies")

    tilted = good.copy()
    tilted.rotate(V(), V(0, 0, 1), 23)
    _check(tilted, "两条槽等宽", "unknown")
    moved = good.copy()
    moved.rotate(V(), V(0, 1, 0), 180)
    moved.translate(V(-15, 42, 25))
    _check(moved, "顶面两条槽等宽，中心 X=-61、-29 mm", "pass")
    _check(moved, "顶面两条槽中心距 X 最小面分别为 14 和 46 mm", "pass")
    _check(moved, "顶面两条槽等宽，中心 X=-60、-29 mm", "fail")
    report(True, "Sections / negative world coordinates, direction reversal, rotation and translated datum")

    plan = dict(params={"step": 20}, nodes=[
        dict(id="base", op="box", size=[60, 40, 12]),
        dict(id="seed", op="box", size=[8, 42, 6], anchor="base", origin=[18, 20, -2]),
        dict(id="copies", op="linear_pattern", input="seed", count=3, step=["$step", 0, 0]),
        dict(id="notched", op="cut", left="base", right="copies"),
        dict(id="turned", op="rotate", input="notched", origin=[0, 0, 0], axis="Z", angle=90),
        dict(id="moved", op="translate", input="turned", offset=[3, -20, 4]),
    ], output="moved")
    model = _build(plan, submitted=True)
    _check(model.shape, "三条槽必须等宽", "fail", "宽 6")
    _check(model.shape, "第三条槽 Y 最小边界为 34 mm", "pass")
    obs = section_observations(model, model.shape)
    assert len(obs) == 3 and all(r["source"] == "notched" for r in obs)
    assert [round(r["size_mm"][1], 5) for r in obs] == [8, 8, 6]
    assert abs(obs[-1]["min_mm"][1]-34) < 1e-7
    plan["params"]["step"] = 18
    new = _build(plan, submitted=True)
    _check(new.shape, "三条槽必须等宽", "pass")
    assert abs(model.shape.Volume-new.shape.Volume - 320) < 1e-6
    assert abs(bounds(new.shape)[1][0]+20) < 1e-7
    report(True, "Sections / last array member clipped after rotate and move, corrected spacing remeasured")

    doc = App.newDocument("SavedSection")
    try:
        new.publish(doc)
        doc.recompute()
        saved = str(Path(workdir) / "SavedSection.FCStd")
        doc.saveAs(saved)
        App.closeDocument(doc.Name)
        doc = App.openDocument(saved)
        obj, = doc.Objects
        _confirm_geometry(obj.Shape, new.shape)
        assert editor_state(doc)["plan"]["params"]["step"] == 18
        _check(obj.Shape, "三条槽沿X贯穿，宽8mm", "pass")
        # In FreeCAD 1.1.1 a saved quarter-turn can leave ~1e-14 mm in
        # P*inverse(P) although the global and local matrices are identical.
        from core.feature_plan import FeatureError
        from agent.verification import _output
        parent = doc.addObject("App::Part", "Parent")
        parent.addObject(obj)
        doc.recompute()
        assert editor_state(doc) is not None
        parent.Placement = App.Placement(V(0, .00001, 0), App.Rotation())
        doc.recompute()
        try:
            editor_state(doc)
        except FeatureError as exc:
            assert exc.diagnostic["code"] == "ambiguous_target"
        else:
            raise AssertionError("A real parent displacement must block parameter editing")
        assert abs(bounds(_output(doc, obj.Name)[1])[1][0]+19.99999) < 1e-8
    finally:
        App.closeDocument(doc.Name)
    report(True, "Sections / reopened final solid and independent remeasurement match the edited graph")
    _publication(report)


def _publication(report):
    import json
    from unittest.mock import patch

    import FreeCAD as App

    from agent import tools
    from agent.design_review import DesignReview
    from agent.design_state import capture_design
    from agent.document_edit import reviewing
    from agent.feature_model import Model, _confirm_geometry
    from agent.verification import measure_design
    from core.snapshot import snapshot_count

    tools.clear_persistent_vars()
    tools.set_code_history([])
    doc = App.newDocument("CheckPublication")
    doc.UndoMode = 1
    review = DesignReview("两道槽等宽", measure_design, capture=capture_design)

    def state():
        return doc.UndoCount, snapshot_count(), len(tools.get_code_history()), len(doc.Objects)

    def dispatch(**args):
        name = "apply_features" if "plan" in args else "execute_code"
        with reviewing(review):
            return tools.dispatch_tool(name, json.dumps(args))

    original = Model.publish

    def damaged(model, target):
        obj = original(model, target)
        obj.Shape = part(CONTROLS[1][0])
        target.recompute()
        return obj

    try:
        initial = state()
        result = dispatch(plan=sample_plan(10, 6))
        assert result.diagnostic["code"] == "target_mismatch" and state() == initial
        with patch.object(Model, "publish", damaged):
            result = dispatch(plan=sample_plan())
        assert result.startswith("FAIL:") and state() == initial
        report(True, "Sections / graph divergence inside a transaction aborts without history or undo entries")

        result = dispatch(code="cq_show(Part.makeBox(60,40,12))\nprint('widths match')")
        assert result.diagnostic["code"] == "target_mismatch" and state() == initial
        result = dispatch(code="cq_show(Part.makeCylinder(6,12))")
        assert result.diagnostic["code"] == "measurement_unavailable" and state() == initial
        code = ("cq_show(Part.makeBox(60,40,12).cut(Part.makeBox(8,40,4,FreeCAD.Vector(10,0,0)))"
                ".cut(Part.makeBox(8,40,4,FreeCAD.Vector(42,0,0))))")
        result = dispatch(code=code+"\nPart.show(Part.makeBox(5,5,3))")
        assert result.startswith(("FAIL:", "ERROR:")) and state() == initial
        result = dispatch(code=code)
        assert result.edited and len(doc.Objects) == 1
        _confirm_geometry(doc.Objects[0].Shape, part(CONTROLS[0][0]))
        report(True, "Sections / Python path rejects echoes, uncertain shape and extra solid, accepts measured geometry")
    finally:
        App.closeDocument(doc.Name)
        tools.clear_persistent_vars()
        tools.set_code_history([])


def verify_section_ui(panel, send, preview, doc, *, textual):
    """Fixed SSE replies, real workbench widgets, host logic, FreeCAD and document undo."""
    import json
    import FreeCAD as App
    from PySide6.QtWidgets import QApplication

    from agent.feature_model import _confirm_geometry, editor_state
    from core.snapshot import snapshot_count
    from ui.strings import t
    from verify_panel_ui import capture

    panel.pages.setCurrentIndex(0)
    payload = {"plan": sample_plan(8, 6)}
    action = ('<tool name="apply_features">'+json.dumps(payload)+'</tool>' if textual
              else ("apply_features", payload))
    mode = "react" if textual else "tool_calling"
    send("新建60×40×12长方体，底面开两条槽，宽8mm，深4mm，中心X=14、46 mm。", [action])
    assert panel._loop.mode == mode and panel._loop.review.section_trial_used
    assert panel._loop.budget.calls == 2  # one proposed graph, one ordinary text reply
    assert panel._journal.tools == 1 and len(panel._session.code_history) == 1
    item = panel._session.design_reports[-1]
    assert item["progress"]["finding"] == "section" and item["progress"]["measured_miss"]
    assert item["coverage"]["complete"] is False
    chat = panel.chat_display.toPlainText()
    assert all(s in chat for s in ("实际截面", "调整", "刀具 X 向尺寸", "复测", "10–18", "42–50", "有效宽度")), chat
    assert not any(s in chat for s in ("apply_features", "<tool", "Finished.", "tool2"))
    obj, = doc.Objects
    _confirm_geometry(obj.Shape, part(CONTROLS[0][0]))
    assert panel.pages.count() == 2 and not panel.steps_display.isVisible()
    assert not panel.chat_display.horizontalScrollBar().maximum()
    capture(panel, preview, "sections-"+mode)
    if textual:
        print("PASS Sections / textual tool tag, private repair, actual readings, single publication", flush=True)
        return doc

    old = editor_state(doc)
    count = snapshot_count()
    send("只把第二道槽的中心改到 X=43 mm，其他不动。", [], local_edit=True, measured=True)
    assert panel._loop.budget.calls == 0 and len(panel._session.code_history) == 2
    assert "39–47" in panel.chat_display.toPlainText()
    _confirm_geometry(obj.Shape, part((10, 18, 39, 47)))
    assert editor_state(doc)["identity"] == old["identity"]
    assert snapshot_count() == count+1
    panel.pages.setCurrentIndex(1)
    QApplication.processEvents()
    assert not panel.check_display.horizontalScrollBar().maximum()
    assert "双向材料差" in panel.check_display.toPlainText()
    capture(panel, preview, "sections-checks")
    panel.pages.setCurrentIndex(0)
    assert panel.btn_undo.isEnabled()
    panel.btn_undo.click()
    QApplication.processEvents()
    doc = App.ActiveDocument
    _confirm_geometry(doc.Objects[0].Shape, part(CONTROLS[0][0]))
    assert editor_state(doc)["record"] == old["record"]
    assert snapshot_count() == count and len(panel._session.code_history) == 1
    assert t("chat_report") in panel.chat_display.toPlainText()
    print("PASS Sections / native call, single repair, protected zero-call edit, recheck and one undo", flush=True)
    return doc


def verify_section_contract(panel, send, preview, doc):
    """Run a complete creation and relative move with no scripted replies."""
    import FreeCADGui as Gui
    import Part
    from FreeCAD import Vector
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication
    from agent.feature_model import _confirm_geometry, editor_state
    from verify_panel_ui import capture

    def stock(y):
        body = Part.makeBox(21, 42, 13, Vector(5, 1, -2))
        for start in (8.5, y):
            body = body.cut(Part.makeBox(21, 3, 2, Vector(5, start, 9)))
        return body

    panel.pages.setCurrentIndex(0)
    send("新建长方体，最小角点 (5,1,-2)，尺寸 21×42×13。"
         "顶面开两条沿 X 贯通的直槽，宽3，深2，中心Y分别在10和30。", [], measured=True, local_edit=True)
    assert panel._loop.local_creation and panel._loop.budget.calls == 0
    obj, = doc.Objects
    original = obj.Shape.copy()
    _confirm_geometry(original, stock(28.5))
    identity = editor_state(doc)["identity"]
    send("只把 Y 较大的槽向 +Y 移动 2 mm，其余不变。", [], measured=True, local_edit=True)
    assert not panel._loop.local_creation and panel._loop.budget.calls == 0
    assert editor_state(doc)["identity"] == identity and len(panel._session.code_history) == 2
    _confirm_geometry(obj.Shape, stock(30.5))
    assert abs(original.cut(obj.Shape).Volume-84) < 1e-6 and abs(obj.Shape.cut(original).Volume-84) < 1e-6
    QApplication.processEvents()
    assert not panel.chat_display.horizontalScrollBar().maximum()
    assert "30.5" in panel.chat_display.toPlainText()
    assert "第 2 处 Y 中心 30 → 32 mm" in panel.chat_display.toPlainText()
    capture(panel, preview, "sections-local")
    if preview:
        picture = preview.with_name(preview.stem + "-sections-solid.png")
        assert not picture.exists()
        Gui.activeDocument().activeView().saveImage(str(picture), 900, 680, "Current")
        assert not QImage(str(picture)).isNull()
    print("PASS Sections / local creation and relative movement in one chat, measured material, zero requests", flush=True)


def frame_cases():
    """Equivalent dimensions under all six ordered choices of transverse and run axis."""
    from itertools import permutations
    for n, (w, u, d) in enumerate(permutations(range(3))):
        axis, run, face = ("XYZ"[i] for i in (w, u, d))
        side = "+" if n % 2 else "-"
        head = ("创建方块，Z范围[-2,34]，X范围[-8,23]，Y范围[-6,20]" if n % 2 else
                "创建方块，X 从 -8 到 23，Y 从 -6 至 20，Z 从 -2 到 34")
        low = [-8, -6, -2]
        size = [31, 26, 36]
        a, b = low[w], low[w]+size[w]
        locations = [f"{axis}最小值分别为{a+5}和{a+15}", f"{axis}最大值分别为{a+9}和{a+19}",
                     f"中心距{axis}最大面分别为{b-a-7}和{b-a-17}"]
        text = f"{head}。{side}{face}面开两道沿 {run} 贯通的直槽，宽4，深3，{locations[n % 3]}。"
        yield text, low, size, (w, u, d), side


def run_section_edits(report, workdir):
    import json
    from pathlib import Path
    from unittest.mock import patch

    import FreeCAD as App
    from agent import feature_model, tools
    from agent.build_events import observing
    from agent.controller import AgentController
    from agent.design_review import DesignReview
    from agent.design_state import capture_design
    from agent.document_edit import reviewing
    from agent.feature_drafts import DraftStore
    from agent.feature_model import _confirm_geometry, editor_state
    from agent.loop import AgentLoop, LoopActionKind, ToolExecution
    from agent.verification import measure_design
    from core.session import ChatSession
    from core.snapshot import snapshot_count

    assert not App.GuiUp and not App.listDocuments()
    doc = App.newDocument("SectionRevision")
    session = ChatSession()
    doc.UndoMode = 1
    tools.clear_persistent_vars()
    tools.set_code_history([])

    def state():
        return (snapshot_count(), tools.get_code_history(), doc.UndoCount, len(doc.Objects),
                tuple(getattr(obj, "CadAgentPlan", "") for obj in doc.Objects))

    def create(plan, review=None, drafts=None, intent=None):
        with reviewing(review, drafts, intent):
            return tools.dispatch_tool("apply_features", json.dumps({"plan": plan}))

    def local(text, expected=None, *, stopped=None, stale=False, creation=False):
        before = state()
        loop = AgentLoop(AgentController(session), "")
        action = loop.start(text)
        if stopped:
            assert action.kind == LoopActionKind.FINISH and not action.success and action.summary == stopped, (
                text, action.kind, getattr(action, "summary", ""))
            assert before == state() and loop.budget.calls == 0
            return
        assert action.kind == LoopActionKind.EXECUTE_TOOLS and loop.local_edit, (text, action.kind, action.summary)
        assert loop.local_creation is creation
        call, = action.tool_calls
        name, args = call["function"]["name"], call["function"]["arguments"]
        assert name == "apply_features" and not loop.tool_restriction(name, args)
        if stale:
            obj, = doc.Objects
            plan = json.loads(obj.CadAgentPlan)
            plan["plan"]["params"]["renamed"] = plan["plan"]["params"].pop("p")
            plan["plan"]["nodes"][3]["origin"][0] = "$renamed"
            obj.CadAgentPlan = json.dumps(plan)
            doc.recompute()
            before = state()
        with reviewing(loop.review, loop.drafts, loop.intent):
            result = tools.dispatch_tool(name, args)
        error = result.startswith(("ERROR", "FAIL"))
        final = loop.handle_tool_results([ToolExecution(name, args, call["id"], "", result, error)])
        assert loop.budget.calls == 0 and final.kind == LoopActionKind.FINISH
        if stale:
            assert error and not final.success and before == state()
            return
        assert not error and final.success and final.verified_count and loop.review.report["coverage"]["complete"]
        assert doc.UndoCount == before[2]+1 and len(tools.get_code_history()) == len(before[1])+1
        assert len(doc.Objects) == 1
        kind = "material" if creation else "preserve"
        assert any(r["kind"] == kind for r in loop.review.report["rows"])
        _confirm_geometry(doc.Objects[0].Shape, part(expected) if isinstance(expected, tuple) else expected)
        session.add_assistant_message({"content": final.summary})
        return loop

    try:
        assert create(sample_plan(10, 6)).edited
        saved = str(Path(workdir) / "SectionRevision.FCStd")
        doc.saveAs(saved)
        App.closeDocument(doc.Name)
        tools.clear_persistent_vars()
        doc = App.openDocument(saved)
        doc.UndoMode = 1
        origin = doc.Objects[0].Shape.copy()
        footprint = editor_state(doc)
        local("请把两条槽改为等宽，其余不变", stopped="section_anchor")
        multi = AgentLoop(AgentController(session), "")
        follow = multi.start("只把第二处宽改为9mm，中心不动，再开一个孔")
        assert follow.kind == LoopActionKind.CALL_LLM and not multi.local_edit and multi.review.collecting
        session = ChatSession()
        local("只把第二处宽改为9mm，中心不动，不要补料", stopped="section_scope")
        local("把两条槽都改为宽50毫米，其余不变", stopped="section_scope")
        _confirm_geometry(doc.Objects[0].Shape, origin)
        report(True, "Sections / no master, additional instructions and out-of-scope changes never auto-edited")

        local("两处都要8mm宽，其他不动", (10, 18, 42, 50))
        local("只把第二道槽的中心改到 X=43 mm，其他不动", (10, 18, 39, 47))
        local("只把第二条槽的宽度改为6mm，中心不变，其他不动", (10, 18, 40, 46))
        loop = local("请把两条槽改为等宽，以第一条为准，其余不变", (10, 18, 39, 47))
        assert loop.review.local_changes == {"v": 8}
        assert editor_state(doc)["identity"] == footprint["identity"]
        assert editor_state(doc)["plan"]["nodes"] == footprint["plan"]["nodes"]
        before = state()
        assert tools.dispatch_tool("undo_last", "{}").startswith("SUCCESS")
        doc = App.ActiveDocument
        assert len(doc.Objects) == 1 and len(tools.get_code_history()) == len(before[1])-1
        _confirm_geometry(doc.Objects[0].Shape, part((10, 18, 40, 46)))
        assert editor_state(doc)["plan"]["params"] == dict(u=8, v=6, p=43)
        report(True, "Sections / four zero-call guarded edits, exact material, same drivers and one-step undo")

        session = ChatSession()
        local("只把第二道槽宽改为9mm，其他不变", stale=True)
        _confirm_geometry(doc.Objects[0].Shape, part((10, 18, 40, 46)))
        report(True, "Sections / stale driving definition blocks a queued edit despite identical geometry")
    finally:
        App.closeDocument(doc.Name)
        tools.clear_persistent_vars()
        tools.set_code_history([])

    doc = App.newDocument("SectionMotion")
    doc.UndoMode = 1
    session = ChatSession()
    try:
        import Part
        from FreeCAD import Vector

        text = ("做一个 78×20×45 mm 的方块，最小角点在 (-3,8,4)。"
                "左侧面开三个沿 Y 贯通的直槽，Z方向宽5，深3。三道槽的 Z 中心分别在10、22、40 mm。")

        def expected_z(last):
            stock = Part.makeBox(78, 20, 45, Vector(-3, 8, 4))
            for z in [10, 22, last]:
                stock = stock.cut(Part.makeBox(3, 20, 5, Vector(-3, 8, z-2.5)))
            return stock

        made = local(text, expected_z(40), creation=True)
        assert len(made.review.report["rows"]) == 8
        assert session.design_state and any(t["kind"] == "material" for t in session.design_state["constraints"])
        origin = doc.Objects[0].Shape.copy()
        _confirm_geometry(origin, expected_z(40))
        local("只把 Z 较小那条槽向 +Z 平移 1 mm，其余不变。", stopped="section_scope")
        local("只将第三道槽沿 -Z 移动 24 mm，其他不变。", stopped="section_scope")
        local("只将 Z 最大的槽沿 +Z 移动 20 mm，其他不变。", stopped="section_scope")
        _confirm_geometry(doc.Objects[0].Shape, origin)
        loop = local("只将 Z 最大的槽沿 -Z 移动 1.5 mm，其他不变。", expected_z(38.5))
        assert loop.review.local_changes == {"volume4_center_Z": 38.5}
        moved = doc.Objects[0].Shape.copy()
        assert abs(origin.cut(moved).Volume-90) < 1e-6 and abs(moved.cut(origin).Volume-90) < 1e-6
        loop = local("仅将第三道槽往世界Z正方向平移0.15厘米", expected_z(40))
        assert loop.review.local_changes == {"volume4_center_Z": 40}
        _confirm_geometry(doc.Objects[0].Shape, origin)
        report(True, "Sections / fully located subtractions, signed moves and inverse, zero calls, exact material")

        local("只把第一道槽的宽度改为4.2mm，中心不变，其他不动", origin.fuse(
            Part.makeBox(3, 20, .4, Vector(-3, 8, 7.5))).fuse(Part.makeBox(3, 20, .4, Vector(-3, 8, 12.1))))
        new = doc.Objects[0].Shape
        assert abs(new.cut(origin).Volume-48) < 1e-6 and abs(origin.cut(new).Volume) < 1e-6
        expected = new.fuse(Part.makeBox(3, 20, .8, Vector(-3, 8, 37.5)))
        loop = local("只将第三条槽的宽度调为与第一条槽相同，固定第三条槽的 Z 最大值，其余不变。", expected)
        assert set(loop.review.local_changes) == {"volume4_center_Z", "volume4_Z"}
        local("只将第二处切口改成与第一处等宽，固定 Z 最小值，其余不动。",
              expected.fuse(Part.makeBox(3, 20, .8, Vector(-3, 8, 23.7))))
        assert abs(doc.Objects[0].Shape.Volume-origin.Volume-144) < 1e-6
        assert tools.dispatch_tool("undo_last", "{}").startswith("SUCCESS")
        doc = App.ActiveDocument
        _confirm_geometry(doc.Objects[0].Shape, expected)
        report(True, "Sections / explicit peer width, two different locked sides, exact material and one undo")
    finally:
        App.closeDocument(doc.Name)
        tools.clear_persistent_vars()
        tools.set_code_history([])

    for text, low, size, (w, u, d), side in frame_cases():
        doc = App.newDocument("SectionFrame")
        doc.UndoMode = 1
        session = ChatSession()
        try:
            def expected_frame(offset):
                body = Part.makeBox(*size, Vector(*low))
                for x in (5, 15+offset):
                    origin, extent = list(low), list(size)
                    origin[w] += x
                    extent[w] = 4
                    origin[u] -= 1
                    extent[u] += 2
                    extent[d] = 3
                    origin[d] += size[d]-3 if side == "+" else 0
                    body = body.cut(Part.makeBox(*extent, Vector(*origin)))
                return body

            local(text, expected_frame(0), creation=True)
            before = doc.Objects[0].Shape.copy()
            axis = "XYZ"[w]
            loop = local(f"只把第二条槽沿 +{axis} 移动 1 mm，其余不变。", expected_frame(1))
            assert len(loop.review.local_changes) == 1
            changed = doc.Objects[0].Shape
            assert abs(before.cut(changed).Volume-3*size[u]) < 1e-6
            assert abs(changed.cut(before).Volume-3*size[u]) < 1e-6
        finally:
            App.closeDocument(doc.Name)
            tools.clear_persistent_vars()
            tools.set_code_history([])
    report(True, "Sections / all six axis orders, two entry signs, min, max and offset datums, zero requests")

    for instruction, accept in (("两道槽允许不等宽", True), ("两道槽必须等宽", False), ("不要开槽", False)):
        doc = App.newDocument("OpenDimensions")
        doc.UndoMode = 1
        try:
            header = "新建方块，最小角点 (0,0,0)，尺寸 60×40×12。"
            review = DesignReview(header + instruction, measure_design, capture=capture_design)
            initial = state()
            result = create(sample_plan(10, 6), review)
            if accept:
                from agent.completion import completion_coverage
                assert result.edited and not review.section_trial_used
                review.on_edit(result.target)
                _confirm_geometry(doc.Objects[0].Shape, part((9, 19, 43, 49)))
                assert not completion_coverage(review, review.text)["complete"]
            else:
                assert not getattr(result, "edited", False) and state() == initial
        finally:
            App.closeDocument(doc.Name)
            tools.clear_persistent_vars()
            tools.set_code_history([])
    report(True, "Sections / stock, optional equality, required equality and forbidden cuts stay distinct")

    doc = App.newDocument("SectionTrials")
    doc.UndoMode = 1
    request = "新建60×40×12长方体，底面开两条槽，宽8mm，深4mm，中心X=14、46 mm。"
    try:
        before = state()
        plan = sample_plan(8, 6)
        review = DesignReview(request, measure_design, capture=capture_design)
        events = []
        original = feature_model._build

        def reject_trial(candidate, *args, **kw):
            if candidate["params"]["v"] == 8:
                # Deliberately break the trial outside the requested region.
                candidate = dict(candidate, params=dict(candidate["params"], u=7))
            return original(candidate, *args, **kw)

        with patch.object(feature_model, "_build", reject_trial), observing(lambda s, _: events.append(s)):
            for _ in range(2):
                result = create(plan, review, DraftStore())
                assert not getattr(result, "edited", False) and result.diagnostic["code"] == "target_mismatch"
                assert before == state()
        assert review.section_trial_used and events.count("proposal") == 3 and plan["params"]["v"] == 6
        report(True, "Sections / rejected trial never published or repeated, no undo, history or snapshot drift")

        for altered in ("shared", "multi", "clipped"):
            plan = sample_plan(8, 6)
            if altered == "shared":
                plan["nodes"][1]["size"][1] = {"terms": {"v": 1}, "offset": 38}
            elif altered == "multi":
                plan["params"]["q"] = 1
                plan["nodes"][3]["size"][0] = {"terms": {"v": 1, "q": 1}, "offset": -1}
            else:
                plan = sample_plan(8, 8, 58)
            review = DesignReview(request, measure_design, capture=capture_design)
            result = create(plan, review, DraftStore())
            assert not getattr(result, "edited", False) and not review.section_trial_used and state() == before
        report(True, "Sections / shared, multi-input and clipped drivers do not authorize speculative changes")

        for plan in (sample_plan(8, 6), sample_plan(8, 8, 47)):
            events = []
            review = DesignReview(request, measure_design, capture=capture_design)
            with observing(lambda s, _: events.append(s)):
                result = create(plan, review, DraftStore())
            assert result.edited and review.section_trial_used and events.count("proposal") == 2
            assert events.index("miss") < events.index("proposal", 1) < len(events)-1
            _confirm_geometry(doc.Objects[0].Shape, part(CONTROLS[0][0]))
            assert doc.UndoCount == 1 and len(tools.get_code_history()) == 1
            App.closeDocument(doc.Name)
            tools.set_code_history([])
            tools.clear_persistent_vars()
            doc = App.newDocument("SectionNext")
            doc.UndoMode = 1
        report(True, "Sections / private width and position fixes each produce one exact published result")
    finally:
        App.closeDocument(doc.Name)
        tools.clear_persistent_vars()
        tools.set_code_history([])


def _main():
    """Run the neutral geometry/wording controls on one backend without a provider."""
    import argparse
    import json
    from pathlib import Path
    import sys
    import tempfile

    if not sys.flags.isolated or not __debug__:
        raise SystemExit("Use isolated FreeCAD Python with assertions enabled")
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from benchmark_feature_relations import BASE, _sources

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", action="store_true", help="Use the pinned backend before section checks")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="section_controls_", ignore_cleanup_errors=True) as tmp:
        root = Path(tmp).resolve()
        digest = _sources(root, args.baseline)
        # Importing FreeCAD may prepend installed workbench paths. Resolve
        # the two packages first and verify every loaded submodule as well.
        import agent
        import core
        import FreeCAD as App
        if (App.GuiUp or App.listDocuments() or not Path(App.getUserAppDataDir()).resolve().is_relative_to(root)
                or not all(Path(pkg.__file__).resolve().is_relative_to(root / "src") for pkg in (agent, core))):
            raise SystemExit("Unexpected document or package location")
        rows = [dict(input=key, measured=actual, expected=wanted, match=actual == wanted)
                for key, actual, wanted in inspect_targets()]
        for name, module in list(sys.modules.items()):
            if name.split(".")[0] in ("agent", "core") and module is not None:
                if not Path(module.__file__).resolve().is_relative_to(root / "src"):
                    raise SystemExit("Mixed plugin versions")
        passed = sum(row["match"] for row in rows)
        print(digest, f"{passed}/{len(rows)} outcomes match")
        if args.output:
            record = dict(backend=digest, base=BASE if args.baseline else None, version=App.Version()[:3],
                          rows=rows, verified_module_origins=True)
            with args.output.open("x", encoding="utf-8") as output:
                json.dump(record, output, indent=2, allow_nan=False)
        if len(rows) != len(CONTROLS)*len(REQUESTS) or not args.baseline and passed != len(rows):
            raise SystemExit("Section controls failed")


if __name__ == "__main__":
    _main()
