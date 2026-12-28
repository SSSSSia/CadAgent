"""Headless regressions for semantic face/edge selection, edits and persistence."""
from __future__ import annotations

import math
from pathlib import Path
import tempfile


def _require(condition, detail):
    if not condition:
        raise AssertionError(detail)


def _center(shape, expected):
    actual = tuple(shape.CenterOfMass)
    _require(shape.isValid() and math.dist(actual, expected) < 1e-6, f"Center {actual}, expected {expected}")


def _reordered():
    import Part
    from FreeCAD import Vector
    from agent.feature_model import _evaluate

    box = Part.makeBox(12, 8, 5, Vector(3, -2, 4))
    reordered = Part.makeSolid(Part.makeShell(list(reversed(box.Faces))))
    _require(reordered.isValid() and not reordered.Faces[0].isSame(box.Faces[0]),
             "Fixture must genuinely reorder the faces")
    seed = Part.makeBox(2, 4, 6)
    for base in (box, reordered):
        for selector, target in (
            ({"kind": "plane", "direction": "-Z", "adjacent": {"kind": "line", "direction": "X"}},
             (9, 2, 4)),
            ({"kind": "line", "direction": "-Y", "position": [15, 1, 9], "distance": 1,
              "adjacent": {"kind": "plane", "direction": "Z"}}, (15, 2, 9)),
        ):
            node = {"op": "attach", "id": "placed", "input": "seed", "anchor": [0, 0, 0],
                    "offset": [3, -2, 1], "reference": {"node": "base", **selector}}
            result = _evaluate(node, {"seed": seed, "base": base})
            _center(result, (target[0] + 4, target[1], target[2] + 4))
            _center(seed, (1, 2, 3))


def _round_references():
    from agent.feature_model import _build
    from core.feature_plan import FeatureError

    base = {"id": "base", "op": "cylinder", "origin": [4, 3, 1], "axis": "X", "radius": 3, "height": 5}
    marker = {"id": "seed", "op": "box", "size": [1, 2, 3], "origin": [15, 5, -2]}

    def place(**filters):
        node = {"id": "placed", "op": "attach", "input": "seed", "reference": {"node": "base", **filters}}
        return _build({"nodes": [base, marker, node], "output": "placed"}).shape

    _center(place(kind="cylinder", direction="-X", radius=3, adjacent={"kind": "circle", "radius": 3}),
            (6.5, 3, 1))
    _center(place(kind="circle", direction="X", radius=3, adjacent={"kind": "plane", "direction": "-X"}),
            (4, 3, 1))
    for selector in ({"kind": "line"}, {"kind": "cylinder", "adjacent": {"kind": "cylinder"}},
                     {"kind": "circle", "adjacent": {"kind": "circle"}}):
        try:
            place(**selector)
        except FeatureError as exc:
            _require(exc.diagnostic["code"] == "missing_reference", str(exc))
        else:
            raise AssertionError("A seam or self-adjacency was used as a reference")
    # A quadrant arc has length centroid (2r/pi, 2r/pi), neither its
    # parameter midpoint nor the center of the underlying full circle.
    base = {"id": "base", "op": "revolve", "profile": [[0, 0], [3, 0], [3, 5], [0, 5]],
            "axis": "V", "plane": "XZ", "angle": 90}
    expected = (6 / math.pi, 6 / math.pi, 5)
    _center(place(kind="circle", direction="-Z", position=list(expected), distance=0,
                  adjacent={"kind": "line", "direction": "Z"}), expected)


def _cut_plan():
    return {
        "params": {"h": 8, "depth": 3},
        "nodes": [
            {"id": "plate", "op": "box", "size": [20, 14, "$h"], "origin": [3, -4, 1]},
            {"id": "hole", "op": "cylinder", "radius": 2, "height": 22, "origin": [7, 2, 0]},
            {"id": "base", "op": "cut", "left": "plate", "right": "hole"},
            {"id": "seed", "op": "cylinder", "radius": 1, "height": 5},
            {"id": "placed", "op": "attach", "input": "seed", "anchor": [0, 0, 0],
             "offset": [0, 0, {"terms": {"depth": -1}}],
             "reference": {"node": "base", "kind": "plane", "direction": "Z",
                           "adjacent": {"kind": "cylinder", "radius": 2}}},
            {"id": "out", "op": "cut", "left": "base", "right": "placed"},
        ],
        "output": "out",
    }


def _blind_cut(shape, height, depth):
    from FreeCAD import Vector

    # Rectangle minus an off-center disk. Its top face centroid differs
    # from both its bounding-box center and its underlying surface origin.
    removed = 4 * math.pi
    x = (280 * 13 - removed * 7) / (280 - removed)
    y = (280 * 3 - removed * 2) / (280 - removed)
    floor = 1 + height - depth
    _require(shape.isValid() and len(shape.Solids) == 1, "Invalid cut output")
    shape.check(True)
    expected = (280 - removed) * height - math.pi * depth
    _require(abs(shape.Volume - expected) < 1e-6, "Wrong blind cut volume")
    for dx, dy, dz, material in ((0, 0, -0.1, True), (0, 0, 0.1, False),
                                 (0.99, 0, 0.1, False), (-1.01, 0, 0.1, True),
                                 (0, 0.99, 0.1, False), (0, -1.01, 0.1, True)):
        point = Vector(x + dx, y + dy, floor + dz)
        _require(shape.isInside(point, 1e-7, False) == material, f"Unexpected material at {point}")


def _persisted_cut():
    import FreeCAD
    from agent.feature_model import prepare

    with tempfile.TemporaryDirectory(prefix="reference_check_") as directory:
        path = str(Path(directory) / "attachment.FCStd")
        doc = FreeCAD.newDocument("Attachment")
        try:
            initial = prepare({"plan": _cut_plan()}, doc)
            _blind_cut(initial.publish(doc).Shape, 8, 3)
            edited = prepare({"changes": {"h": 10}}, doc, cached=initial)
            _require(edited.rebuilt == ["plate", "base", "placed", "out"], "Missing reference dependency")
            _blind_cut(edited.publish(doc).Shape, 10, 3)
            _blind_cut(initial.shape, 8, 3)
            doc.saveAs(path)
        finally:
            FreeCAD.closeDocument(doc.Name)
        doc = FreeCAD.openDocument(path)
        try:
            edited = prepare({"changes": {"depth": 2}}, doc)
            _require(edited.rebuilt == ["placed", "out"], "Offset edit rebuilt unrelated inputs")
            _blind_cut(edited.publish(doc).Shape, 10, 2)
            _require(len(doc.Objects) == 1, "Reopen edit created an extra output")
        finally:
            FreeCAD.closeDocument(doc.Name)


def _reject_unsafe_edits():
    import FreeCAD
    from agent.feature_model import prepare
    from core.feature_plan import FeatureError

    plan = {
        "params": {"r": 3, "d": 0},
        "nodes": [
            {"id": "base", "op": "cylinder", "radius": "$r", "height": 7, "origin": [4, 5, 0]},
            {"id": "marker", "op": "box", "size": [1, 1, 1]},
            {"id": "placed", "op": "attach", "input": "marker",
             "reference": {"node": "base", "kind": "circle", "radius": 3,
                           "position": [4, 5, 7], "distance": "$d"}},
        ],
        "output": "placed",
    }
    doc = FreeCAD.newDocument("ReferenceRejection")
    try:
        initial = prepare({"plan": plan}, doc)
        obj = initial.publish(doc)
        for patch, code in (({"r": 4}, "missing_reference"), ({"d": 8}, "ambiguous_reference")):
            try:
                prepare({"changes": patch}, doc, cached=initial)
            except FeatureError as exc:
                _require(exc.diagnostic == {"code": code, "path": "placed.reference",
                                            "node": "placed", "operation": "attach"}, str(exc))
            else:
                raise AssertionError(f"Expected {code}")
            _require(obj.CadAgentPlan == initial.record, "Rejected edit changed the saved graph")
            _center(obj.Shape, (4, 5, 7))
            _center(initial.shapes["marker"], (0.5, 0.5, 0.5))
    finally:
        FreeCAD.closeDocument(doc.Name)


def run_reference_checks(report):
    import FreeCAD

    if FreeCAD.GuiUp or FreeCAD.listDocuments():
        raise RuntimeError("Run reference checks headlessly with no open documents")
    for label, check in (
        ("Plane and line attachments survive reversed face order and explicit world anchors", _reordered),
        ("Cylinder, circle and arc centroids, topology filters and seam exclusion", _round_references),
        ("Off-center area centroid drives a blind cut across edits and FCStd reopen", _persisted_cut),
        ("Missing or ambiguous references preserve prior document and cached geometry", _reject_unsafe_edits),
    ):
        try:
            check()
        except Exception as exc:
            report(False, label, str(exc))
        else:
            report(True, label)
