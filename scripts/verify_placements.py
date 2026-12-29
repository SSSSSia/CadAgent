"""Independent reference bodies for two-ended placements in FreeCAD."""
from __future__ import annotations

from copy import deepcopy
import json
import math
from pathlib import Path


def equivalent(shape, expected):
    assert not shape.isNull() and shape.isValid() and len(shape.Solids) == len(expected.Solids)
    shape.check(True)
    assert math.isclose(shape.Volume, expected.Volume, rel_tol=0, abs_tol=1e-6)
    for difference in (shape.cut(expected), expected.cut(shape)):
        assert not difference.isNull() and difference.isValid() and not difference.Solids
        assert abs(difference.Volume) < 1e-6


def linked_plan():
    return dict(params=dict(w=30, base=2, lift=1), output="result", nodes=[
        dict(id="block", op="box", size=["$w", 20, 16], origin=[-12, 4, -3]),
        dict(id="seed", op="cylinder", radius=3.5, height="@block.size.Z", origin=[100, -31, 2]),
        dict(id="tool", op="attach", input="seed", offset=[0, 0, "$base"],
             source=dict(kind="bounds", at=["center", "center", "min"]),
             reference=dict(node="block", kind="bounds", at=["center", "center", "min"])),
        dict(id="cutout", op="cut", left="block", right="tool"),
        dict(id="pad", op="box", size=[6, 8, 5], origin=[70, 50, -22]),
        dict(id="joint", op="attach", input="pad", align="mate", offset=[0, 0, "$lift"],
             source=dict(kind="plane", direction="-Z"),
             reference=dict(node="cutout", kind="plane", direction="X")),
        dict(id="result", op="union", left="cutout", right="joint")])


def check_linked(shape, w=30, base=2, lift=1, reach=5):
    import Part
    from FreeCAD import Vector

    stock = Part.makeBox(w, 20, 16, Vector(-12, 4, -3))
    pad = Part.makeBox(reach, 8, 6, Vector(w-12, 10, 2+lift))
    cutter = Part.makeCylinder(3.5, 20, Vector(w/2-12, 14, -3+base))
    equivalent(shape, stock.fuse(pad).cut(cutter))
    assert len(shape.Solids) == 1
    assert math.isclose(shape.Volume, w*320 + reach*48 - math.pi*3.5**2*(16-base), abs_tol=1e-6)
    for sign in (-1, 1):
        inside = shape.isInside(Vector(w/2-12, 14, -3+base+sign*.01), 1e-7, False)
        assert inside == (sign < 0)
        assert shape.isInside(Vector(w-12+sign*.01, 14, 5+lift), 1e-7, False)


def _expect_error(plan, code, path):
    from agent.feature_model import _build
    from core.feature_plan import FeatureError
    try:
        _build(plan, submitted=True)
    except FeatureError as exc:
        assert exc.diagnostic["code"] == code and exc.diagnostic["path"] == path, exc.diagnostic
    else:
        raise AssertionError("Incorrect placement accepted")


def _planes(report):
    import Part
    from FreeCAD import Vector
    from agent.feature_model import _build

    dims, corner = [20, 30, 10], [6, -22, 3]
    base = dict(id="a", op="box", size=dims, origin=corner)
    seed = dict(id="b", op="box", size=[4, 6, 5], origin=[-50, 70, -16])
    for axis in ("X", "-X", "Y", "-Y", "Z", "-Z"):
        k = "XYZ".index(axis[-1])
        lengths = [[5, 6, 4], [4, 5, 6], [4, 6, 5]][k]
        offset = [0]*3
        offset[(k+1) % 3] = 1
        placed = dict(id="p", op="attach", input="b", align="mate", gap="$gap", offset=offset,
                      source=dict(kind="plane", direction="-Z"),
                      reference=dict(node="a", kind="plane", direction=axis))
        for gap in (0, 1.25):
            plan = dict(params=dict(gap=gap), nodes=[placed, base, seed], output="p")
            model = _build(plan, submitted=True)
            origin = [x + (s-n)/2+d for x, s, n, d in zip(corner, dims, lengths, offset)]
            origin[k] = corner[k] - lengths[k] - gap if axis.startswith("-") else corner[k] + dims[k] + gap
            equivalent(model.shape, Part.makeBox(*lengths, Vector(*origin)))
            equivalent(model.shapes["b"], Part.makeBox(4, 6, 5, Vector(-50, 70, -16)))
            assert math.isclose(model.shape.distToShape(model.shapes["a"])[0], gap, abs_tol=1e-7)
        report(True, f"Plane mate {axis} on off-origin solids with contact, 1.25 mm gap and in-plane offset")
    for changes, code, path in [
        (dict(offset=[50, 0, 0]), "placement_mismatch", "p.gap"),
        (dict(offset=[0, 0, 1]), "invalid_value", "p.offset"),
        (dict(source=dict(kind="plane")), "ambiguous_reference", "p.source"),
        (dict(source=dict(kind="plane", direction="-Z", position=[0, 0, 0])), "missing_reference", "p.source"),
    ]:
        bad = dict(plan, nodes=[dict(placed, **changes), base, seed])
        _expect_error(bad, code, path)
    # A face centroid on a ring can lie entirely in the open center.
    ring = dict(output="p", nodes=[
        dict(id="outer", op="cylinder", radius=12, height=5),
        dict(id="inner", op="cylinder", radius=6, height=6),
        dict(id="a", op="cut", left="outer", right="inner"), seed,
        dict(placed, gap=0, offset=[0]*3, reference=dict(node="a", kind="plane", direction="Z"))])
    _expect_error(ring, "placement_mismatch", "p.gap")
    # The selected lower terrace fits, but an adjacent step penetrates the input.
    terrace = dict(output="p", nodes=[
        dict(id="low", op="box", size=[20, 20, 4]),
        dict(id="high", op="box", size=[4, 20, 6], origin=[16, 0, 0]),
        dict(id="a", op="union", left="low", right="high"), seed,
        dict(placed, gap=0, offset=[7, 0, 0], reference=dict(node="a", kind="plane",
             direction="Z", position=[8, 10, 4]))])
    _expect_error(terrace, "placement_mismatch", "p.gap")
    report(True, "Reject ambiguous selector, invalid offset, disjoint faces, annular void and remote interference")


def _axes(report):
    from agent.feature_model import _build
    import Part
    from FreeCAD import Vector

    base = dict(id="a", op="cylinder", axis="-X", origin=[9, -3, 0], height=21, radius=7)
    seed = dict(id="b", op="cylinder", radius=3, height=4, origin=[2, 5, -2])
    placed = dict(id="p", op="attach", input="b", align="coaxial",
                  reference=dict(node="a", kind="circle", direction="X",
                                 adjacent=dict(kind="plane", direction="X")),
                  source=dict(kind="circle", direction="Z", adjacent=dict(kind="plane", direction="-Z")))
    plan = dict(output="p", nodes=[base, seed, placed])
    equivalent(_build(plan).shape, Part.makeCylinder(3, 4, Vector(9, -3, 0), Vector(1, 0, 0)))
    _expect_error(dict(plan, nodes=[base, seed, dict(placed, offset=[1, 1, 0])]), "invalid_value", "p.offset")
    _expect_error(dict(plan, nodes=[base, seed, dict(placed, source=dict(kind="circle", direction="Z"))]),
                  "ambiguous_reference", "p.source")
    half = dict(id="b", op="revolve", plane="XZ", axis="V", angle=180,
                profile=[[0, 0], [3, 0], [3, 4], [0, 4]])
    placed = dict(placed, reference=dict(node="a", kind="cylinder", direction="-X"), offset=[2, 0, 0],
                  source=dict(kind="cylinder", direction="Z"))
    moved = _build(dict(plan, nodes=[base, half, placed])).shape
    plane = Part.makeBox(8, 4, 10, Vector(-4, -3, -5))
    cylinder = Part.makeCylinder(3, 4, Vector(-1.5, -3, 0), Vector(1, 0, 0))
    equivalent(moved, cylinder.common(plane))
    report(True, "Adjacent circular rims, true partial cylinder axis, transverse offset rejection")


def _updates(report, workdir):
    import FreeCAD as App
    from agent import feature_model, tools
    from core.feature_plan import decode
    from core.snapshot import snapshot_count

    if App.listDocuments():
        raise RuntimeError("Use a fresh FreeCAD process")
    try:
        doc = App.newDocument("TwoEndpoints")
        p = linked_plan()
        before = deepcopy(p)
        model = feature_model._build(p, submitted=True)
        assert p == before
        obj = model.publish(doc)
        check_linked(obj.Shape)
        doc.saveAs(str(Path(workdir) / "LinkedPlacement.FCStd"))
        filename = doc.FileName
        App.closeDocument(doc.Name)
        doc = App.openDocument(filename)
        obj, = doc.Objects
        assert decode(obj.CadAgentPlan) == before
        check_linked(obj.Shape)
        update = feature_model.prepare({"changes": {"w": 46, "base": 2.5}}, doc)
        update.publish(doc)
        check_linked(obj.Shape, 46, 2.5)
        last = feature_model.prepare({"changes": {"lift": -1}}, doc, update)
        assert last.rebuilt == ["joint", "result"]
        last.publish(doc)
        check_linked(obj.Shape, 46, 2.5, -1)
        record = obj.CadAgentPlan
        count = snapshot_count()
        result = tools._tool_apply_features(json.dumps(dict(changes=dict(lift=40))))
        assert "placement_mismatch" in result, result
        obj, = doc.Objects
        assert obj.CadAgentPlan == record and count == snapshot_count()
        check_linked(obj.Shape, 46, 2.5, -1)
        report(True, "Bounds and face dependency, FCStd reopen, cache invalidation and failed edit rollback")
    finally:
        for name in list(App.listDocuments()):
            App.closeDocument(name)
        tools.clear_persistent_vars()
        tools.set_param_store({})
        tools.set_code_history([])


def run_placements(report, workdir):
    _planes(report)
    _axes(report)
    _updates(report, workdir)
