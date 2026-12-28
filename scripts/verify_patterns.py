"""Headless FreeCAD checks of pattern placement, solids, cuts and parameter edits."""
from __future__ import annotations

import math


def _require(ok, message):
    if not ok:
        raise AssertionError(message)


def _measure(shape, count, volume, area):
    _require(shape.isValid() and len(shape.Solids) == count, "Invalid shape or wrong solid count")
    shape.check(True)
    for field, expected in (("Volume", volume), ("Area", area)):
        actual = getattr(shape, field)
        _require(math.isclose(actual, expected, rel_tol=0, abs_tol=1e-6),
                 f"{field} {actual:.9g}, expected {expected:.9g}")


def _probe(shape, point, material):
    from FreeCAD import Vector

    present = any(s.isInside(Vector(*point), 1e-7, False) for s in shape.Solids)
    _require(present == material, f"Expected {'material' if material else 'void'} at {point}")


def _centers(shape, expected):
    actual = [tuple(s.CenterOfMass) for s in shape.Solids]
    _require(len(actual) == len(expected), "Wrong pattern count")
    for point in expected:
        _require(sum(math.dist(p, point) < 1e-6 for p in actual) == 1, f"Missing or repeated {point}")


def _linear_output(doc):
    from agent.feature_model import prepare

    plan = {
        "params": {"dx": -5},
        "nodes": [
            {"id": "seed", "op": "box", "size": [2, 4, 6], "origin": [1, -6, 5]},
            {"id": "row", "op": "linear_pattern", "input": "seed", "count": 4, "step": ["$dx", 9, 2]},
        ],
        "output": "row",
    }
    initial = prepare({"plan": plan}, doc)
    obj = initial.publish(doc)
    for dx in (-5, 6):
        if dx == 6:
            edited = prepare({"changes": {"dx": dx}}, doc, cached=initial)
            _require(edited.rebuilt == ["row"], "Step edit should reuse the original seed")
            edited.publish(doc)
        shape = obj.Shape
        _require(shape.ShapeType == "Compound", "Display should retain the full compound")
        _measure(shape, 4, 4 * 48, 4 * 88)
        centers = [(2 + i * dx, -4 + 9 * i, 8 + 2 * i) for i in range(4)]
        _centers(shape, centers)
        for x, y, z in centers:
            _probe(shape, (x + 0.9, y + 1.9, z + 2.9), True)
            _probe(shape, (x + 1.1, y, z), False)
    _centers(initial.shapes["seed"], [(2, -4, 8)])


def _polar_orientation():
    from agent.feature_model import _build

    pivot = [6, -3, 11]
    # Positive X carries Y towards Z, positive Y carries Z towards X, etc.
    for axis, u, v in (("X", 1, 2), ("Y", 2, 0), ("Z", 0, 1)):
        size, origin = [2, 2, 2], pivot.copy()
        size[u], origin[u] = 4, pivot[u] + 10
        seed = {"id": "seed", "op": "box", "size": size, "origin": origin, "anchor": "center"}
        for sign, angle in ((1, 120), (-1, 120), (1, -120), (-1, -120), (1, 360), (1, -360)):
            full = abs(angle) == 360
            degrees = (0, 90, 180, 270) if full else (0, 60, 120)
            pattern = {"id": "copies", "op": "polar_pattern", "input": "seed",
                       "axis": axis if sign > 0 else "-" + axis, "origin": pivot,
                       "count": len(degrees), "angle": angle}
            shape = _build({"nodes": [seed, pattern], "output": "copies"}).shape
            _measure(shape, len(degrees), len(degrees) * 16, len(degrees) * 40)
            centers = []
            for degree in degrees:
                a = math.radians(degree * sign * (1 if angle > 0 else -1))
                c, s = math.cos(a), math.sin(a)
                center = pivot.copy()
                center[u] += 10 * c
                center[v] += 10 * s
                centers.append(center)
                # The long side must rotate too, not merely move to a new centre.
                for du, dv, occupied in ((1.9 * c, 1.9 * s, True), (-1.1 * s, 1.1 * c, False)):
                    point = center.copy()
                    point[u] += du
                    point[v] += dv
                    _probe(shape, point, occupied)
            _centers(shape, centers)


def _plate_holes(shape, positions, radius):
    _require(shape.ShapeType == "Solid", "A single connected plate must not be a nested Compound")
    n = len(positions)
    _measure(shape, 1, 60**2 * 8 - n * math.pi * radius**2 * 8,
             2 * (60**2 + 120 * 8) + n * math.tau * radius * (8 - radius))
    _probe(shape, (5, -5, 0), True)
    for x, y in positions:
        for z in (-2.8, 4.8):
            _probe(shape, (x, y, z), False)
            _probe(shape, (x + radius - 0.1, y, z), False)
            _probe(shape, (x + radius + 0.1, y, z), True)


def _polar_cut_updates(doc):
    from agent.feature_model import prepare
    from core.feature_plan import FeatureError

    plan = {
        "params": {"n": 4, "angle": 360, "pitch": 12, "r": 2},
        "nodes": [
            {"id": "plate", "op": "box", "size": [60, 60, 8], "origin": [4, -7, 1], "anchor": "center"},
            {"id": "seed", "op": "cylinder", "radius": "$r", "height": 10,
             "origin": [{"terms": {"pitch": 1}, "offset": 4}, -7, -4]},
            {"id": "tools", "op": "polar_pattern", "input": "seed", "count": "$n",
             "origin": [4, -7, 0], "angle": "$angle"},
            {"id": "move", "op": "translate", "input": "tools", "offset": [1, 2, 0]},
            {"id": "holes", "op": "cut", "left": "plate", "right": "move"},
        ],
        "output": "holes",
    }
    model = prepare({"plan": plan}, doc)
    obj = model.publish(doc)
    _plate_holes(obj.Shape, [(17, -5), (5, 7), (-7, -5), (5, -17)], 2)
    model = prepare({"changes": {"n": 3, "angle": -180}}, doc, cached=model)
    _require(model.rebuilt == ["tools", "move", "holes"], "Unexpected pattern dependencies")
    model.publish(doc)
    _plate_holes(obj.Shape, [(17, -5), (5, -17), (-7, -5)], 2)
    _probe(obj.Shape, (5, 7, 0), True)
    model = prepare({"changes": {"r": 2.5, "pitch": 15}}, doc, cached=model)
    _require(model.rebuilt == ["seed", "tools", "move", "holes"], "Seed changes must propagate")
    model.publish(doc)
    _plate_holes(obj.Shape, [(20, -5), (5, -20), (-10, -5)], 2.5)
    for change, reason in (({"n": 65}, "limit"), ({"pitch": 0}, "invalid_solid"),
                           ({"angle": 359}, "invalid_solid"), ({"pitch": 45}, "empty_cut")):
        try:
            prepare({"changes": change}, doc, cached=model)
        except FeatureError as exc:
            _require(exc.diagnostic["code"] == reason, str(exc))
        else:
            raise AssertionError(f"Did not reject {change}")
    _require(obj.CadAgentPlan == model.record, "Rejected update changed the stored plan")
    _plate_holes(obj.Shape, [(20, -5), (5, -20), (-10, -5)], 2.5)


def _missing_cutter():
    from agent.feature_model import _build
    from core.feature_plan import FeatureError

    stock = {"id": "plate", "op": "box", "size": [40, 10, 6], "anchor": "center"}
    drill = {"id": "drill", "op": "cylinder", "origin": [-12, 0, -4], "height": 8, "radius": 1}
    row = {"id": "row", "op": "linear_pattern", "count": 3, "step": [12, 0, 0], "input": "drill"}
    hole = {"id": "hole", "op": "cylinder", "origin": [0, 0, -4], "height": 8, "radius": 1}
    precut = {"id": "precut", "op": "cut", "left": "plate", "right": "hole"}
    final = {"id": "result", "op": "cut", "left": "plate", "right": "row"}
    for nodes, missing in (
        ([stock, drill, dict(row, step=[18, 0, 0]), final], 3),
        ([stock, drill, hole, precut, row, dict(final, left="precut")], 2),
    ):
        try:
            _build({"nodes": nodes, "output": "result"})
        except FeatureError as exc:
            _require(exc.diagnostic["code"] == "empty_cut" and exc.diagnostic["node"] == "result"
                     and f"instance {missing}" in str(exc), str(exc))
        else:
            raise AssertionError("A positive total cut must not mask a missed instance")


def _pattern_limits():
    from agent.feature_model import _build
    from core.feature_plan import FeatureError

    seed = {"id": "seed", "op": "box", "size": [2, 3, 4]}
    row = {"id": "row", "op": "linear_pattern", "count": 64, "step": [4, 0, 0], "input": "seed"}
    model = _build({"nodes": [seed, row], "output": "row"})
    _measure(model.shape, 64, 64 * 24, 64 * 52)
    other = dict(seed, id="other", origin=[20, 0, 0])
    pair = {"id": "pair", "op": "union", "left": "seed", "right": "other"}
    complex_seed = {"id": "seed", "op": "extrude", "distance": 5,
                    "profile": [[math.cos(i * math.tau / 32), math.sin(i * math.tau / 32)]
                                for i in range(32)]}
    for nodes, reason in (
        ([seed, dict(row, step=[1, 0, 0])], "invalid_solid"),
        ([seed, dict(row, step=[2, 0, 0])], "invalid_solid"),
        ([seed, dict(row, step=[2, 3, 4])], "invalid_solid"),
        ([seed, other, pair, dict(row, input="pair")], "invalid_solid"),
        ([complex_seed, row], "limit"),
    ):
        try:
            _build({"nodes": nodes, "output": "row"})
        except FeatureError as exc:
            _require(exc.diagnostic["code"] == reason and exc.diagnostic["node"] == "row", str(exc))
        else:
            raise AssertionError(f"Expected pattern rejection: {reason}")


def _world_layout():
    import json
    import Part
    from FreeCAD import Vector
    from core.design_checks import measure_requirements
    from core.design_requirements import ground_requirements

    # A closed-form set of cylinder positions independent of the graph and
    # its transform implementation. All candidates have identical area/volume.
    source = "沿 Z 方向钻 3 个直径 4 的通孔"
    proposal = dict(kind="bore_group", diameter=4, through=True, count=3, axis="Z", source=source)
    text = (source + "。采用圆周阵列，首孔世界 XY 坐标为 (17,1)，绕经过世界坐标 (3,1,6) "
            "的 +Z 轴按右手定则转过总角度 -180°，等角度排列，包含两端。")
    design = ground_requirements(text, json.dumps([proposal]))
    _require(not design.incomplete and "positions" in design.rows[0], str(design.rows))
    for xy, status in (([(17, 1), (3, -13), (-11, 1)], "pass"),
                       ([(17, 1), (3, 15), (-11, 1)], "fail"),
                       ([(17, 1), (4, -12), (-9, 1)], "fail")):
        plate = Part.makeBox(60, 50, 8, Vector(-30, -25, 2))
        for x, y in xy:
            plate = plate.cut(Part.makeCylinder(2, 10, Vector(x, y, 1)))
        _measure(plate, 1, 24000 - 96 * math.pi, 2*(3000 + 110*8) + 72*math.pi)
        row, = measure_requirements(plate, design.rows)
        _require(row["status"] == status, str(row))


def _reopened_patterns():
    import FreeCAD
    import tempfile
    from pathlib import Path
    from agent.feature_model import prepare

    with tempfile.TemporaryDirectory(prefix="pattern_roundtrip_") as directory:
        path = str(Path(directory) / "Pattern.FCStd")
        doc = FreeCAD.newDocument("PatternRoundTrip")
        try:
            _polar_cut_updates(doc)
            doc.saveAs(path)
        finally:
            FreeCAD.closeDocument(doc.Name)
        doc = FreeCAD.openDocument(path)
        try:
            model = prepare({"changes": {"n": 4, "angle": 360}}, doc)
            shape = model.publish(doc).Shape
            _require(len(doc.Objects) == 1, "An edit appended a duplicate output")
            _plate_holes(shape, [(20, -5), (5, 10), (-10, -5), (5, -20)], 2.5)
        finally:
            FreeCAD.closeDocument(doc.Name)


def run_pattern_checks(report):
    """Run only in the fresh, isolated process used by verify_freecad_behavior."""
    import FreeCAD

    if FreeCAD.GuiUp or FreeCAD.listDocuments():
        raise RuntimeError("Run pattern checks headlessly with no open documents")
    for label, check in (
        ("Linear pattern as output, signed XYZ spacing and cached edit", _linear_output),
        ("Polar pattern around six signed axes, partial and full rigid sweeps", _polar_orientation),
        ("Translated polar cuts, parameter changes and protected prior output", _polar_cut_updates),
        ("Array cuts reject a missed or previously removed instance", _missing_cutter),
        ("64 copies, contact and overlap, multi-solid seeds and face limit", _pattern_limits),
        ("Pattern world layout distinguishes reversed sweep and displaced pivot", _world_layout),
        ("Pattern FCStd reopens without cache and accepts a count and sweep edit", _reopened_patterns),
    ):
        doc = None
        try:
            if check in (_linear_output, _polar_cut_updates):
                doc = FreeCAD.newDocument("PatternVerification")
                check(doc)
            else:
                check()
        except Exception as exc:
            report(False, label, str(exc))
        else:
            report(True, label)
        finally:
            if doc is not None:
                FreeCAD.closeDocument(doc.Name)
