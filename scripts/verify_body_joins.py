"""Kernel regressions for local workplane offsets and material-path unions."""
from __future__ import annotations

import json
import math


def _planes(report):
    from agent.cq import Workplane

    # Independent expected world coordinates. Local (u, v, n) = (7, -3, 5)
    # at (11, 22, 33), with a 2 x 4 rectangle extruded 6 along the normal.
    for plane, minimum, maximum in (
        ("XY", (17, 17, 38), (19, 21, 44)),
        ("XZ", (17, 11, 28), (19, 17, 32)),
        ("YZ", (16, 28, 28), (22, 30, 32)),
    ):
        base = Workplane(plane, origin=(11, 22, 33))
        for sketch in (base.transformed(offset=(7, -3, 5)),
                       base.center(5, -4).transformed(offset=(2, 1, 5))):
            shape = sketch.rect(2, 4).extrude(6).val()
            box = shape.optimalBoundingBox(False, False)
            for suffix, expected in (("Min", minimum), ("Max", maximum)):
                measured = tuple(getattr(box, axis + suffix) for axis in "XYZ")
                assert math.dist(measured, expected) < 1e-6, (plane, measured, expected)
            assert shape.isValid() and len(shape.Solids) == 1 and abs(shape.Volume - 48) < 1e-6
        original = base.box(2, 4, 6)
        shifted = original.center(7, -3).transformed(offset=(0, 0, 5))
        for workplane in (original, shifted):
            assert math.dist(tuple(workplane.val().CenterOfMass), (11, 22, 33)) < 1e-6
        report(True, f"{plane} local offsets compose in world space and leave existing solids in place")


def _bridged_plan(first, last):
    return dict(output="moved", nodes=[
        dict(id="blank", op="box", size=[12, 12, 10]),
        dict(id="tool", op="box", size=[8, 8, 12], origin=[2, 2, -1]),
        dict(id="frame", op="cut", left="blank", right="tool"),
        dict(id="pin", op="box", size=[2, 2, 10], origin=[5, 5, 0]),
        dict(id="bridge", op="box", size=[6, 4, 4], origin=[5, 4, 3]),
        dict(id="first", op="union", left="frame", right=first),
        dict(id="body", op="union", left="first", right=last),
        dict(id="moved", op="translate", input="body", offset=[4, -7, 8]),
    ])


def _check_material(shape, volume, probes):
    from FreeCAD import Vector

    assert shape.isValid() and len(shape.Solids) == 1
    shape.check(True)
    assert abs(shape.Volume - volume) < 1e-6, (shape.Volume, volume)
    for point, expected in probes:
        assert shape.isInside(Vector(*point), 1e-7, False) == expected, point


def run_body_checks(report):
    import FreeCAD as app
    from agent import tools
    from agent.feature_model import prepare, replay
    from core.snapshot import snapshot_count

    if app.listDocuments():
        raise RuntimeError("Run in a fresh isolated process without open documents.")
    _planes(report)
    doc = app.newDocument("JoinChecks")
    try:
        # The rod lies entirely inside the void. Its bounding box overlaps the
        # frame in every axis, yet the nearest actual material is 3 mm away.
        masked = _bridged_plan("pin", "bridge")
        before = doc.UndoCount, snapshot_count(), list(tools.get_code_history())
        result = tools.dispatch_tool("apply_features", json.dumps(dict(plan=masked)))
        assert result.diagnostic["code"] == "disconnected_join" and result.diagnostic["node"] == "first", result
        assert "Minimum shape distance: 3 mm" in result and "stock XYZ" in result and "cutter XYZ" in result
        assert not doc.Objects and not app.getActiveTransaction()
        assert before == (doc.UndoCount, snapshot_count(), tools.get_code_history())
        report(True, "Hidden disconnection measured across a cavity rejects a new plan before publication")

        # Volume = frame 800 + pin 40 + bridge 96 - 16 at each end.
        probes = [((5, -1, 13), True), ((10, -1, 10), True), ((12, -1, 13), True),
                  ((12, -1, 10), False), ((7, -1, 13), False)]
        connected = prepare(dict(plan=_bridged_plan("bridge", "pin")), doc)
        assert len(connected.shapes["first"].Solids) == 1
        _check_material(connected.publish(doc).Shape, 904, probes)
        report(True, "Connecting the bridge first yields one translated solid with the expected material")

        legacy = replay(json.dumps(dict(version=1, plan=masked)), doc).Shape
        _check_material(legacy, 904, probes)
        assert len(doc.Objects) == 1
        assert legacy.cut(connected.shape).Volume < 1e-6 and connected.shape.cut(legacy).Volume < 1e-6
        report(True, "An existing v1 graph with a later bridge replays to the same material in both directions")

        cutters = dict(output="drilled", nodes=[
            dict(id="blank", op="box", size=[12, 8, 6]),
            dict(id="bit", op="cylinder", radius=1, height=8, origin=[2, 4, -1]),
            dict(id="other", op="translate", input="bit", offset=[6, 0, 0]),
            dict(id="tools", op="union", left="bit", right="other"),
            dict(id="drilled", op="cut", left="blank", right="tools"),
        ])
        drilled = prepare(dict(plan=cutters), doc)
        assert len(drilled.shapes["tools"].Solids) == 2
        _check_material(drilled.shape, 576 - 12 * math.pi,
                        [((x, 4, z), x == 5) for x in (2, 5, 8) for z in (.01, 3, 5.99)])
        report(True, "Two separate cutters remain legal and remove material through the full thickness")
    finally:
        app.closeDocument(doc.Name)
