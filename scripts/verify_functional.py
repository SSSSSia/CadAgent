"""Adversarial OCC checks for functional relationships and retained cuts."""
from __future__ import annotations

from copy import deepcopy
import json
import math
from pathlib import Path
from unittest.mock import patch


def _directions(report):
    import Part
    from FreeCAD import Vector
    from core.spatial_checks import measure_checks

    stock = Part.makeBox(20, 20, 20, Vector(-10, -10, -10))
    for axis in ("+X", "-X", "+Y", "-Y", "+Z", "-Z"):
        sign = 1 if axis[0] == "+" else -1
        unit = Vector(*(sign if c == axis[1] else 0 for c in "XYZ"))
        hole = stock.cut(Part.makeCylinder(3, 22, -11*unit, unit))
        blind = stock.cut(Part.makeCylinder(3, 17, -6*unit, unit))
        opening = dict(kind="opening", axis=axis, at=[0]*3, radius=2.5)
        backed = dict(opening, backed=True)
        front, back = measure_checks(hole, [opening, backed])
        assert front["status"] == "pass" and back["status"] == "fail"
        assert back["measured"]["back_material"] == 0
        wrong = dict(backed, axis=("-" if sign == 1 else "+")+axis[1])
        yes, no = measure_checks(blind, [backed, wrong])
        assert yes["status"] == "pass" and no["status"] == "fail"
        assert math.isclose(yes["measured"]["back_material"], 4, abs_tol=1e-7)
        assert math.isclose(yes["measured"]["path_clearance"], 3, abs_tol=1e-7)
        assert "material_span" not in yes["measured"]
        for point, distance in zip(no["measured"]["material_span"], (-6, -10), strict=True):
            assert math.dist(point, list(distance*unit)) < 1e-7
        separate = Part.makeCylinder(5, 2, -15*unit, unit)
        detached, = measure_checks(Part.makeCompound([hole, separate]), [backed])
        assert detached["status"] == "unknown" and detached["measured"]["reason"] == "disjoint_walls"
    report(True, "Six signed openings distinguish a 4 mm wall and through cuts, separate rear bodies remain unknown")


def _paths(report):
    import Part
    from FreeCAD import Vector
    from core.spatial_checks import measure_checks

    stock = Part.makeBox(20, 20, 20)
    closed = stock.cut(Part.makeBox(8, 8, 8, Vector(6, 6, 6)))
    vented = closed.cut(Part.makeBox(10, 2, 2, Vector(12, 9, 12)))
    a = dict(kind="open_void", at=[10]*3, radius=2)
    b = dict(a, kind="sealed_void")
    for shape, expected in [(vented, "pass"), (closed, "fail")]:
        opened, sealed = measure_checks(shape, [a, b])
        assert opened["status"] == expected and sealed["status"] == ("fail" if expected == "pass" else "pass")
        assert "clear_exits" not in opened["measured"]
    report(True, "Bent passage reaches the exterior despite no direct axial exit, sealed negative control")

    air = dict(kind="clear_path", at=[4, 10, 10], to=[16, 10, 10], radius=2)
    solid = dict(air, kind="material_path")
    void = stock.cut(Part.makeBox(16, 4, 4, Vector(2, 8, 8)))
    barrier = Part.makeBox(.08, 4, 12, Vector(8.2, 8, 8))
    obstructed = void.fuse(barrier)
    profile = stock.cut(barrier)
    for shape, spec, good, kind in ((obstructed, air, void, "void"), (profile, solid, stock, "filled")):
        ends = [dict(kind=kind, at=spec[k], radius=spec["radius"]) for k in ("at", "to")]
        left, right, full = measure_checks(shape, [*ends, spec])
        assert left["status"] == right["status"] == "pass" and full["status"] == "fail"
        assert full["measured"]["path_clearance"] < 1e-7
        field = "material_span" if kind == "void" else "void_span"
        for start, end in ((spec["at"], spec["to"]), (spec["to"], spec["at"])):
            # Oblique and reversed paths report actual world points in travel order.
            start, end = [start[0], 9, 10], [end[0], 11, 10]
            row, = measure_checks(shape, [dict(spec, at=start, to=end, radius=.4)])
            assert row["status"] == "fail"
            xs = (8.2, 8.28) if start[0] < end[0] else (8.28, 8.2)
            for p, x in zip(row["measured"][field], xs, strict=True):
                y = 9 + 2 * (x-start[0]) / (end[0]-start[0])
                assert math.dist(p, [x, y, 10]) < 1e-7
        passed, = measure_checks(good, [spec])
        assert passed["status"] == "pass" and math.isclose(passed["measured"]["length"], 12)
    # Nothing crosses the centerline, but the requested radius fails away from both ends.
    narrow = void.fuse(Part.makeBox(.08, 2, 4, Vector(8.2, 11.5, 8)))
    thin, wide = measure_checks(narrow, [dict(air, radius=1.4), air])
    assert thin["status"] == "pass" and wide["status"] == "fail"
    assert abs(wide["measured"]["path_clearance"] - 1.5) < 1e-7
    assert "material_span" not in wide["measured"]
    tangent = void.fuse(Part.makeBox(.08, 2, 4, Vector(8.2, 10, 8)))
    contact, = measure_checks(tangent, [air])
    assert contact["status"] == "fail" and "material_span" not in contact["measured"]
    from core.spatial_checks import _Spatial
    locate = _Spatial._crossing
    with patch.object(_Spatial, "_crossing", lambda self, ray, *a, **kw: locate(self, None, *a, **kw)):
        primary, = measure_checks(obstructed, [air])
        assert primary["status"] == "fail" and "material_span" not in primary["measured"]
    report(True, "Ordered material and void spans, grazing and absent detail preserve the primary failure")
    report(True, "Full channel and material paths catch a 0.08 mm obstruction and measure a local 1.5 mm clearance")


def guarded_plan(x=21):
    return dict(params=dict(x=x), output="shift", nodes=[
        dict(id="base", op="box", size=[26, 22, 18]),
        dict(id="tool", op="box", size=[12, 12, 18], origin=[7, 5, 4]),
        dict(id="pocket", op="cut", left="base", right="tool", keep_clear=True),
        dict(id="extra", op="box", size=[6, 8, 7], origin=["$x", 7, 6]),
        dict(id="join", op="union", left="pocket", right="extra"),
        dict(id="shift", op="translate", input="join", offset=[-4, 7, 3])])


def guard_intent():
    return dict(solids=1, assumptions=["后续特征避开切除空区。"], checks=[
        dict(kind="opening", axis="+Z", at="@tool"),
        dict(kind="clear_path", at="@tool.min.Y", to="@tool.max.Y")])


def check_guarded(shape, x=21):
    import Part
    from FreeCAD import Vector

    # Independent final-world construction in another Boolean order.
    base = Part.makeBox(26, 22, 18, Vector(-4, 7, 3))
    tab = Part.makeBox(6, 8, 7, Vector(x-4, 14, 9))
    region = Part.makeBox(12, 12, 14, Vector(3, 12, 7))
    expected = base.fuse(tab).cut(region)
    assert len(shape.Solids) == 1 and shape.isValid()
    shape.check(True)
    assert math.isclose(shape.Volume, 26*22*18-2016 + (x+6-26)*8*7, abs_tol=1e-6)
    for diff in (expected.cut(shape), shape.cut(expected), shape.common(region)):
        assert not diff.isNull() and diff.isValid() and not diff.Solids and abs(diff.Volume) < 1e-6


def _transforms(report):
    from agent.feature_model import _build
    from core.feature_plan import FeatureError

    def reject(plan, code="clearance_refilled", instance=1):
        try:
            _build(plan)
        except FeatureError as exc:
            assert exc.diagnostic["code"] == code, exc.diagnostic
            if code == "clearance_refilled":
                r = exc.diagnostic["clearance"]
                assert r["instance"] == instance and abs(r["refilled_mm3"]-112) < 1e-6
                assert abs(r["removed_mm3"]-2016) < 1e-6
        else:
            raise AssertionError("A protected void was lost")

    reject(guarded_plan(17))
    partial = guarded_plan(17)
    del partial["nodes"][2]["keep_clear"]
    assert _build(partial).shape.isValid()
    nodes = guarded_plan()["nodes"][:3]
    # An extension beyond the initial stock can sit inside the original
    # cutter. It must not count as a refill of previously removed material.
    cap = dict(id="cap", op="box", origin=[1, 5, 18], size=[24, 12, 2])
    covered = dict(nodes=nodes+[cap, dict(id="out", op="union", left="pocket", right="cap")], output="out")
    assert _build(covered).clearance_readings[0]["refilled_mm3"] == 0
    ref = dict(id="ref", op="box", origin=[40, 0, 0], size=[4, 22, 26])
    pose = dict(id="placed", op="attach", input="pocket", align="mate",
                source=dict(kind="plane", direction="-Z"), reference=dict(kind="plane", node="ref", direction="X"))
    material = dict(id="intrude", op="box", size=[7, 8, 6], origin=[50, 7, 3])
    join = dict(id="out", op="union", left="placed", right="intrude")
    reject(dict(nodes=nodes+[ref, pose, material, join], output="out"))
    for array, origin in ((dict(op="linear_pattern", step=[40, 0, 0]), [57, 7, 6]),
                          (dict(op="polar_pattern", angle=360, axis="Z", origin=[-5, 0, 0]), [-33, -15, 6])):
        placed = dict(array, id="placed", input="pocket", count=2)
        free = _build(dict(nodes=nodes+[placed], output="placed"))
        assert len(free.clearance_readings) == 2 and len(free.shape.Solids) == 2
        material = dict(material, size=[6, 8, 7], origin=origin)
        reject(dict(nodes=nodes+[placed, material, join], output="out"), instance=2)
    # Using the protected result solely as a reference or cutter cannot
    # establish a material frame in which the obligation could be verified.
    reject(dict(nodes=nodes+[dict(id="ref", op="box", origin=[-5]*3, size=[40]*3),
                            dict(id="out", op="cut", left="ref", right="pocket")], output="out"),
           "unverified_clearance")
    report(True, "112 mm3 refill caught after translation, plane mate and both pattern types, external cap allowed")


def _persistence(report, workdir):
    import FreeCAD as App
    from agent import cut_review, feature_model, tools
    from agent.document_edit import reviewing
    from agent.feature_drafts import DraftStore
    from agent.intent_review import IntentReview
    from core.feature_plan import FeatureError, decode
    from core.snapshot import snapshot_count

    if App.GuiUp or App.listDocuments():
        raise RuntimeError("Use a fresh headless FreeCAD process")
    doc = App.newDocument("PreservedClearance")
    drafts = DraftStore()
    review = IntentReview("沿+Z开口，保留底部。后续增加的材料不能占用切除区。")

    def stamp():
        return snapshot_count(), list(tools.get_code_history()), [(o.Name, o.ID) for o in doc.Objects]

    def apply(**kwargs):
        with reviewing(None, drafts, review):
            return tools._tool_apply_features(json.dumps(kwargs))

    try:
        start = stamp()
        original = guarded_plan(17)
        result = apply(plan=original, intent=guard_intent())
        assert result.diagnostic["code"] == "clearance_refilled" and "112 mm3" in result, result
        assert stamp() == start and drafts.protects(doc) and review.brief
        base = drafts.base
        violation = deepcopy(original)
        del violation["nodes"][2]["keep_clear"]
        for attempt in (dict(plan=violation), dict(repair=dict(
                base=base, edits=[dict(node="pocket", path="keep_clear", value=False)]))):
            assert "lost_binding" in apply(**attempt)
            assert stamp() == start and drafts.base == base
        with reviewing(None, drafts, review):
            result = tools._tool_execute_code(json.dumps(dict(code="print(0)")))
            assert "lost_binding" in result and stamp() == start and drafts.base == base, result
        result = apply(repair=dict(base=base, params=dict(x=21)))
        assert result.startswith("OK:") and review.fresh() and not drafts.base, result
        obj, = doc.Objects
        check_guarded(obj.Shape)
        record = review.report()["intent"]
        assert record["stage"] == "document" and len(record["clearances"]) == 1
        assert record["readings"][1]["measured"]["back_material"] == 4
        assert record["clearances"][0]["refilled_mm3"] == 0
        assert len(tools.get_code_history()) == len(start[1])+1 and snapshot_count() == start[0]+1
        report(True, "Private draft guards against dropping keep_clear via patch, full plan or Python, one commit")

        doc.saveAs(str(Path(workdir) / "ProtectedCut.FCStd"))
        path = doc.FileName
        App.closeDocument(doc.Name)
        doc = App.openDocument(path)
        obj, = doc.Objects
        original = obj.CadAgentPlan
        assert decode(original) == guarded_plan()
        check_guarded(obj.Shape)
        baseline = stamp()
        result = tools._tool_apply_features(json.dumps(dict(changes=dict(x=17))))
        assert "clearance_refilled" in result and stamp() == baseline
        assert doc.Objects[0].CadAgentPlan == original
        check_guarded(doc.Objects[0].Shape)
        # Exercise real document rollback when only the second, published
        # reading is unavailable. Never turn that absence into a zero.
        calls = []
        verify = cut_review.verify_clearances

        def unavailable(regions, shape):
            calls.append(shape.Volume)
            if len(calls) == 2:
                raise FeatureError("unverified_clearance", "Final solid reading unavailable")
            return verify(regions, shape)

        old = feature_model._build(guarded_plan())
        with patch.object(tools, "_LAST_MODEL", old), patch.object(cut_review, "verify_clearances", unavailable):
            result = tools._tool_apply_features(json.dumps(dict(changes=dict(x=22))))
        assert result.startswith("ERROR") and len(calls) == 2, (result, calls)
        assert stamp() == baseline and doc.Objects[0].CadAgentPlan == original
        check_guarded(doc.Objects[0].Shape)
        changed = feature_model.prepare(dict(changes=dict(x=22)), doc, old)
        assert changed.rebuilt == ["extra", "join", "shift"]
        check_guarded(changed.publish(doc).Shape, 22)
        assert abs(changed.clearance_readings[0]["removed_mm3"]-2016) < 1e-6
        report(True, "FCStd reopen, cache reuse and rolled back clearance on injected final reading failure")
    finally:
        for name in list(App.listDocuments()):
            App.closeDocument(name)
        tools.clear_persistent_vars()
        tools.set_code_history([])
        tools.set_param_store({})


def run_functional(report, workdir):
    _directions(report)
    _paths(report)
    _transforms(report)
    # A full run can have an already saturated undo stack. Use a real
    # manager with a fresh stack, as for a separately started process.
    from core import snapshot
    with patch.object(snapshot, "_default_manager", snapshot.SnapshotManager(max_snapshots=3)):
        _persistence(report, workdir)
