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
