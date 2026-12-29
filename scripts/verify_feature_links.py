"""Check analytic sample placement and dimension links against independent FreeCAD geometry."""
from __future__ import annotations

from copy import deepcopy
import json
import math
from pathlib import Path
from unittest.mock import patch


def _brief(*checks, count=1):
    return dict(solids=count, assumptions=[], checks=list(checks))


def _sides(report):
    import Part
    from FreeCAD import Vector
    from agent.feature_model import _build
    from core.design_intent import DesignBrief
    from core.spatial_checks import measure_spatial

    size, lo = [32, 36, 40], [-7, 4, -21]
    for axis in ("+X", "-X", "+Y", "-Y", "+Z", "-Z"):
        k, sign = "XYZ".index(axis[1]), 1 if axis[0] == "+" else -1
        end = "min" if sign > 0 else "max"
        reverse = ("-" if sign > 0 else "+") + axis[1]
        side = f"@a.{end}.{axis[1]}"
        start = ["@a.center." + a for a in "XYZ"]
        start[k] = dict(terms={side: 1, "wall": sign})
        plan = dict(params={"wall": .37}, nodes=[
            dict(id="a", op="box", size=size, origin=lo),
            dict(id="b", op="cylinder", origin=start, radius=3, axis=axis.lstrip("+"),
                 height="@a.size." + axis[1]),
            dict(id="c", op="cut", left="a", right="b")], output="c")
        checks = _brief(dict(kind="opening", at="auto", axis=axis, radius=2.9),
                        dict(kind="sections", at="@b", material=[reverse], clear=[axis]),
                        dict(kind="filled", at=side, radius=.18))
        brief = DesignBrief.freeze("Opening " + axis, [], checks, plan=plan)
        shape = _build(plan, submitted=True).shape
        data = measure_spatial(shape, brief)
        assert all(r["status"] == "pass" for r in data), data
        assert math.isclose(data[1]["measured"]["path_clearance"], 3, abs_tol=1e-7)
        assert math.isclose(data[2]["measured"]["material_lengths"][reverse], .37, abs_tol=1e-7)
        assert math.isclose(data[3]["measured"]["clearance"], .185, abs_tol=1e-7)
        assert math.isclose(shape.Volume, math.prod(size) - 9*math.pi*(size[k]-.37), abs_tol=1e-6)

        stock = Part.makeBox(*size, Vector(*lo))
        p = [a+b/2 for a, b in zip(lo, size)]
        p[k] = lo[k]+.37 if sign > 0 else lo[k]+size[k]-.37
        direction = Vector(*(sign*int(i == k) for i in range(3)))
        assert math.dist(brief.data["checks"][0]["at"], [x + d*(size[k]-.37)/2
                                                          for x, d in zip(p, direction)]) < 1e-7
        shifted = p.copy()
        shifted[(k+1) % 3] += 7
        wrong = stock.cut(Part.makeCylinder(3, size[k], Vector(*shifted), direction))
        assert math.isclose(wrong.Volume, shape.Volume, abs_tol=1e-6)
        assert measure_spatial(wrong, brief)[1]["status"] == "fail"
        cap = stock.cut(Part.makeCylinder(3, size[k]-.4, Vector(*p), direction))
        assert [r["status"] for r in measure_spatial(cap, brief)] == ["pass", "fail", "fail", "pass"]
        through = stock.cut(Part.makeCylinder(3, size[k]+2, Vector(*p)-direction, direction))
        assert [r["status"] for r in measure_spatial(through, brief)] == ["pass", "pass", "fail", "fail"]
        report(True, "Linked " + axis + " retained layer vs equal-volume displacement, cap and breakthrough")


def _profile_and_instances(report):
    from agent.feature_model import _build
    from core.design_intent import DesignBrief
    from core.spatial_checks import measure_spatial

    plan = dict(nodes=[
        dict(id="seed", op="cylinder", origin=[10, 0, 2], radius=1, height=2),
        dict(id="row", op="polar_pattern", count=4, input="seed", axis="-Z", origin=[2, 0, 0]),
        dict(id="result", op="translate", input="row", offset=[-13, 3, 1])], output="result")
    payload = _brief(dict(kind="separated", at="@row[0]", to="@row[1]", gap=8*math.sqrt(2)-2), count=4)
    brief = DesignBrief.freeze("Create separate solids", [], payload, plan=plan)
    spec = brief.data["checks"][0]
    assert math.dist(spec["at"], [-3, 3, 4]) < 1e-8 and math.dist(spec["to"], [-11, -5, 4]) < 1e-8
    model = _build(plan, submitted=True)
    assert all(r["status"] == "pass" for r in measure_spatial(model.shape, brief))
    report(True, "Signed pattern and translation, distinct member ownership and minimum gap")

    plan = dict(nodes=[dict(id="lathe", op="revolve", plane="YZ", axis="U",
                            profile=[[0, -4], [7, -4], [7, -3], [0, -3]]),
                       dict(id="step", op="translate", input="lathe", offset=["@lathe.size.Y", 1, 0])],
                output="step")
    payload = _brief(dict(kind="filled", at="@lathe"), dict(kind="opening", at="auto", axis="+Y"))
    brief = DesignBrief.freeze("Create", [], payload, plan=plan)
    shape = _build(plan, submitted=True).shape
    assert math.isclose(shape.Volume, 49*math.pi, abs_tol=1e-6)
    assert all(r["status"] == "pass" for r in measure_spatial(shape, brief))
    assert math.dist(brief.data["checks"][1]["at"], [7, 4.5, 0]) < 1e-7
    report(True, "Off-origin swept profile, linked translation and automatic air point without a cut")


def _linked_body():
    return dict(params={"w": 20, "h": 40, "t": .4}, output="combined", nodes=[
        dict(id="a", op="box", size=["$w", 30, "$h"], origin=[-2, 17, 3]),
        dict(id="b", op="cylinder", radius=8, height="@a.size.Z",
             origin=["@a.center.X", "@a.center.Y", dict(terms={"@a.min.Z": 1, "t": 1})]),
        dict(id="cutout", op="cut", left="a", right="b"),
        dict(id="edge", op="box", size=[4, 6, 10],
             origin=[dict(terms={"@a.max.X": 1}, offset=-1), 26, 9]),
        dict(id="combined", op="union", left="cutout", right="edge")])


def _compare(shape, width, height, wall):
    """Use only explicit reference placements and independent material differences."""
    import Part
    from FreeCAD import Vector
    expected = Part.makeBox(width, 30, height, Vector(-2, 17, 3))
    expected = expected.fuse(Part.makeBox(3, 6, 10, Vector(width-2, 26, 9)))
    expected = expected.cut(Part.makeCylinder(8, height+2, Vector(width/2-2, 32, 3+wall)))
    assert shape.isValid() and len(shape.Solids) == 1
    shape.check(True)
    assert abs(shape.Volume - (width*30*height + 180 - math.pi*64*(height-wall))) < 1e-6
    for extra in (expected.cut(shape), shape.cut(expected)):
        assert not extra.isNull() and extra.isValid() and not extra.Solids and abs(extra.Volume) < 1e-6
    for x, y, z, occupied in [(width/2-2, 32, 3+wall-.01, True), (width/2-2, 32, 3+wall+.01, False),
                              (width/2-2, 39.99, 5+wall, False), (width/2-2, 40.01, 5+wall, True),
                              (width+.5, 28, 14, True), (width+.5, 28, 19.01, False)]:
        assert shape.isInside(Vector(x, y, z), 1e-7, False) == occupied


def _late_material(report):
    """Later fill away from a witness is supplemental, never a claim of intent."""
    from agent.intent_review import IntentReview
    from agent.feature_model import _build
    from core.spatial_checks import measure_spatial

    plan = dict(output="translated", nodes=[
        dict(id="base", op="box", size=[26, 22, 18]),
        dict(id="pocket", op="box", size=[12, 12, 18], origin=[7, 5, 4]),
        dict(id="removed", op="cut", left="base", right="pocket"),
        dict(id="material", op="box", size=[6, 8, 7], origin=[17, 7, 6]),
        dict(id="joined", op="union", left="removed", right="material"),
        dict(id="translated", op="translate", input="joined", offset=[-4, 7, 3])])
    model = _build(plan, submitted=True)
    air = dict(kind="sealed_void")
    review = IntentReview("Enclosed cavity")
    review.bind(dict(plan=plan, intent=_brief(air)), None)
    errors = review.check(model.shape, model)
    assert errors[0]["measured"]["sealed"] is False and errors[0]["measured"]["clear_exits"] == ["+Z"]
    assert "clear_exits" in str(review.rejection(errors)) and review.reasons == ["sealed_void.unsealed"]
    refill, = review.report()["intent"]["refills"]
    assert abs(refill["refilled_mm3"] - 2*8*7) < 1e-6 and abs(refill["removed_mm3"] - 12*12*14) < 1e-6
    review = IntentReview("Opening along +Z")
    review.bind(dict(plan=plan, intent=_brief(dict(kind="opening", axis="+Z"))), None)
    assert not review.check(model.shape, model) and len(review.refills) == 1
    changed = deepcopy(plan)
    changed["nodes"][3]["origin"] = [21, 7, 6]
    outside = _build(changed, submitted=True)
    assert not review.check(outside.shape, outside) and not review.refills
    with patch("agent.cut_review._measure", side_effect=ValueError):
        assert not review.check(model.shape, model) and not review.refills
    assert all(r["status"] == "pass" for r in measure_spatial(model.shape, review.brief))
    report(True, "Actual +Z exit and 112 mm3 refill after translation, no false restriction on a legal join")


def run_feature_links(report, workdir):
    import FreeCAD as App
    from agent import feature_model, tools
    from agent.document_edit import reviewing
    from agent.feature_drafts import DraftStore
    from agent.intent_review import IntentReview
    from core.feature_plan import decode
    from core.snapshot import snapshot_count

    if App.GuiUp or App.listDocuments():
        raise RuntimeError("Use a fresh headless FreeCAD process")
    _sides(report)
    _profile_and_instances(report)
    _late_material(report)

    def reset():
        for name in list(App.listDocuments()):
            App.closeDocument(name)
        tools.clear_persistent_vars()
        tools.set_code_history([])
        tools.set_param_store({})

    def stamp():
        return snapshot_count(), list(tools.get_code_history()), list(App.listDocuments())

    def apply(**kwargs):
        with reviewing(None, drafts, intent):
            return tools._tool_apply_features(json.dumps(kwargs))

    reset()
    try:
        drafts, intent = DraftStore(), IntentReview("创建沿+Z开口的实体，两个区域连成一体。")
        specs = _brief(dict(kind="opening", at="auto", axis="+Z"),
                       dict(kind="filled", at="@a.min.Z"),
                       dict(kind="connected", at="auto", to="auto"),
                       dict(kind="sections", at="@b", material=["-Z"], clear=["+Z"]))
        initial = stamp()
        failure = deepcopy(specs)
        failure["checks"][1]["at"] = "@unknown"
        with patch.object(feature_model, "_evaluate", side_effect=AssertionError("unexpected kernel call")) as evaluate:
            result = apply(plan=_linked_body(), intent=failure)
            assert not evaluate.called and result.diagnostic["intent_issue"] == "witness", result
        assert stamp() == initial and drafts.brief_pending and not intent.brief
        result = apply(repair=dict(base=drafts.base), intent=specs)
        assert result.startswith("OK:") and intent.fresh() and not drafts.base, result
        assert len(intent.brief.witnesses) == 5 and len(tools.get_code_history()) == 1
        doc = App.ActiveDocument
        obj, = doc.Objects
        _compare(obj.Shape, 20, 40, .4)
        report(True, "Failed selector no kernel call, brief-only retry, linked union, cut and two material differences")

        path = str(Path(workdir) / "DependentInputs.FCStd")
        doc.saveAs(path)
        name = obj.Name
        App.closeDocument(doc.Name)
        doc = App.openDocument(path)
        obj, = doc.Objects
        assert decode(obj.CadAgentPlan) == _linked_body() and name == obj.Name
        _compare(obj.Shape, 20, 40, .4)
        changed = feature_model.prepare(dict(changes=dict(w=30, h=27)), doc)
        assert set(changed.rebuilt) == {n["id"] for n in _linked_body()["nodes"]}
        changed.publish(doc)
        _compare(doc.getObject(name).Shape, 30, 27, .4)
        second = feature_model.prepare(dict(changes={"t": 2.1}), doc, changed)
        assert second.rebuilt == ["b", "cutout", "combined"]
        second.publish(doc)
        _compare(doc.getObject(name).Shape, 30, 27, 2.1)
        assert len(doc.Objects) == 1 and not intent.fresh()
        doc.save()
        App.closeDocument(doc.Name)
        doc = App.openDocument(path)
        obj, = doc.Objects
        saved = decode(obj.CadAgentPlan)
        assert saved["params"] == {"w": 30, "h": 27, "t": 2.1} and saved["nodes"] == _linked_body()["nodes"]
        _compare(obj.Shape, 30, 27, 2.1)
        report(True, "FCStd reopen, upstream resize and local wall edit, partial rebuild and second reopen")

        reset()
        original = feature_model._evaluate
        before = stamp()
        seen = []

        def wrong_source(node, cache):
            seen.append(node["id"])
            shape = original(node, cache)
            if node["id"] == "a":
                shape.translate(App.Vector(2.5, 0, 0))
            return shape

        with patch.object(feature_model, "_evaluate", wrong_source):
            result = tools._tool_apply_features(json.dumps(dict(plan=_linked_body())))
        assert result.diagnostic["code"] == "dimension_mismatch" and seen == ["a"], result
        assert before == stamp()
        report(True, "Injected upstream displacement detected independently before consuming the link")

        drafts, intent = DraftStore(), IntentReview("开口朝+Z")
        narrow = dict(params={"dx": 0, "travel": 12}, nodes=[
            dict(id="a", op="box", size=[36, 20, 20]),
            dict(id="b", op="cylinder", radius=3, height="$travel",
                 origin=[dict(terms={"@a.center.X": 1, "dx": 1}), "@a.center.Y", 2]),
            dict(id="out", op="cut", left="a", right="b")], output="out")
        proposed = _brief(dict(kind="opening", at="auto", axis="+Z", node="b"))
        before = stamp()
        rejected = apply(plan=narrow, intent=proposed)
        assert "spatial_mismatch" in rejected and drafts.focus == ("b",), rejected
        assert intent.brief.data["checks"][0]["at"] == [18, 10, 8]
        trial = apply(repair=dict(base=drafts.base, params={"dx": 8, "travel": 22}))
        assert "spatial_mismatch" in trial and stamp() == before, trial
        assert intent.readings[1]["measured"]["material"] is True
        result = apply(repair=dict(base=drafts.base, params={"travel": 22}))
        assert result.startswith("OK:") and intent.fresh() and not drafts.base, result
        assert intent.brief.data["checks"][0]["at"] == [18, 10, 8]
        obj, = App.ActiveDocument.Objects
        assert math.isclose(obj.Shape.Volume, 36*20*20 - 162*math.pi, abs_tol=1e-6)
        assert len(tools.get_code_history()) == 1
        report(True, "Locked automatic sample rejects a repair moving the opening, accepts exact local recovery")

        reset()
        drafts, intent = DraftStore(), IntentReview("开口朝+Z")
        bad = deepcopy(narrow)
        bad["params"]["travel"] = 22
        bad["nodes"][1]["origin"][1] = "@missing.center.Y"
        first = apply(plan=bad, intent=proposed)
        assert "missing_node" in first and drafts.base and not drafts.brief_pending and not intent.brief
        retry = apply(repair=dict(base=drafts.base, edits=[
            dict(node="b", path="origin[1]", value="@a.center.Y")]), intent=proposed)
        assert retry.startswith("OK:") and intent.fresh() and len(tools.get_code_history()) == 1, retry
        report(True, "Missing dimension source repaired before resolving automatic points, one publication")

        reset()
        from agent.design_review import DesignReview
        from agent.design_state import capture_design
        from agent.verification import measure_design
        fixed = dict(output="piece", nodes=[
            dict(id="ref", op="box", size=[4, 14, 3]),
            dict(id="piece", op="box", size=[36, "@ref.size.Y", 6])])
        assert tools._tool_apply_features(json.dumps(dict(plan=fixed))).startswith("OK:")
        doc = App.ActiveDocument
        obj, = doc.Objects
        review = DesignReview("将当前实体的宽改为18，不要增加其他孔", measure_design, capture=capture_design)
        before = stamp()
        with reviewing(review):
            result = tools.dispatch_tool("execute_code", json.dumps({
                "code": "cq_show(Part.makeBox(36,18,6), 'Features')"}))
        assert result.startswith("FAIL: Protected") and review.rejected["restored"], result
        assert before == stamp() and decode(doc.getObject(obj.Name).CadAgentPlan) == fixed
        assert abs(doc.getObject(obj.Name).Shape.Volume - 36*14*6) < 1e-6
        report(True, "A Python edit cannot flatten links even when the plan has no named parameters")

        reset()
        drafts, intent = DraftStore(), IntentReview("创建从 (1,3,4) 朝 +X 开口的实体")
        faulty = dict(output="end", nodes=[
            dict(id="a", op="box", anchor="center", size=[30, 40, 50], origin=[1, 3, 4]),
            dict(id="b", op="box", size=[27, 8, 12], anchor="center", origin=[4, 15, 4]),
            dict(id="end", op="cut", left="a", right="b")])
        before = stamp()
        failure = apply(plan=faulty, intent=_brief(dict(kind="opening", axis="+X"), dict(kind="connected")))
        assert not intent.brief and drafts.base and not drafts.brief_pending and stamp() == before
        assert failure.diagnostic["anchor_conflicts"] == [{"at": [1, 3, 4], "axis": "+X"}]
        # Repair the graph and use the original user-specified opening
        # without asking the model to repeat any world coordinates.
        corrected = apply(intent=dict(assumptions=[], solids=1), repair=dict(base=drafts.base, edits=[
            dict(node="b", path="origin", value=[4, "@a.center.Y", "@a.center.Z"])]))
        assert corrected.startswith("OK:") and intent.fresh() and not drafts.base, corrected
        assert intent.brief.data["checks"] == [dict(kind="opening", at=[1, 3, 4], axis="+X")]
        obj, = App.ActiveDocument.Objects
        assert math.isclose(obj.Shape.Volume, 30*40*50-25.5*8*12, abs_tol=1e-6)
        assert not obj.Shape.isInside(App.Vector(1, 3, 4), 1e-7, False)
        assert obj.Shape.isInside(App.Vector(-10, 3, 4), 1e-7, False)
        assert len(tools.get_code_history()) == 1
        report(True, "Explicit air coordinate retained across a joint brief and graph repair")
    finally:
        reset()
