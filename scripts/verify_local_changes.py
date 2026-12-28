"""Local material checks on synthetic world-space Part shapes, without documents."""
from __future__ import annotations

import math


def run_local_checks(report):
    import FreeCAD
    from FreeCAD import Vector
    import Part

    from agent.feature_model import _build
    from core.feature_plan import FeatureError
    from core.local_changes import compare_changes, infer_regions

    if FreeCAD.GuiUp:
        raise RuntimeError("Run local material checks in a headless interpreter.")

    def reject(before, after, regions, code, title):
        try:
            compare_changes(before, after, regions)
        except FeatureError as exc:
            report(exc.diagnostic["code"] == code, title, exc.diagnostic["code"])
        else:
            report(False, title, "Unexpected approval")

    def box(x0, x1):
        return {"min": [x0, -5, 3], "max": [x1, 5, 9]}

    plate = Part.makeBox(40, 10, 6, Vector(-20, -5, 3))
    # Two disjoint residuals: after the first subtraction OCC can retain
    # an empty child alongside the uncut solid. Also protect a third patch.
    from core.local_changes import residual_volume
    a, b = (Part.makeBox(3, 2, 3, Vector(x, 0, 5)) for x in (-13, 11))
    c = Part.makeCylinder(1, 2, Vector(2, 0, 5))
    for order in ((a, b), (b, a)):
        report(residual_volume(Part.makeCompound([a, b]), order) == 0 and
               math.isclose(residual_volume(Part.makeCompound([a, b, c]), order), 2 * math.pi),
               "Independent residuals drop empty siblings and retain unauthorized material")
    old, new = [plate.cut(Part.makeCylinder(2, 8, Vector(x, 0, 2))) for x in (-10, 10)]
    empty = compare_changes(old, old.copy(), [box(0, 2)])
    report(empty == dict(added=None, removed=None, added_volume=0, removed_volume=0),
           "Identical copies have no added or removed material")
    expected = 24 * math.pi
    for regions in (None, [box(-12, -8), box(8, 12)]):
        change = compare_changes(old, new, regions)
        report(all(math.isclose(change[k + "_volume"], expected, abs_tol=1e-7)
                   and change[k].isInside(Vector(x, 0, 6), 1e-7, False)
                   for k, x in (("added", -10), ("removed", 10))),
               f"Same-volume bore displacement, restricted={bool(regions)}")
    reject(old, new, [box(8, 12)], "outside_regions", "Filling the old hole also needs permission")
    reject(old, new, [box(-12, -8)], "outside_regions", "The new hole also needs permission")
    changed = plate.cut(Part.makeBox(20, 4, 8, Vector(-10, -2, 2)))
    for regions in ([box(-10, 2), box(-4, 10)], [box(0, 10), box(-10, 0)]):
        diff = compare_changes(plate, changed, regions)
        report(diff["added"] is None and math.isclose(diff["removed_volume"], 480),
               "Union of touching or overlapping regions covers a through slot")
    for gap in (0.01, 1e-7):
        reject(plate, changed, [box(-10, -gap), box(0, 10)], "outside_regions",
               f"An unauthorized strip of {gap:g} mm between boxes cannot disappear")
    reject(plate, changed, [box(-10, 0), {"min": [0, -5, 3], "max": [10, 0, 9]}],
           "outside_regions", "Complete projections cannot excuse a missing quadrant")
    reject(plate, changed, [box(-10, 9), box(-10, 9)], "outside_regions",
           "Duplicating a region cannot compensate for uncovered material")
    reject(old, new, [box(0, 0)], "invalid_regions", "No zero-width authorization")
    reject(plate, Part.Shape(), None, "invalid_solid", "No null candidate")
    reject(plate, Part.makeCompound([plate, old]), None, "invalid_solid", "No overlapping solids")
    reject(plate, Part.makeCompound([plate, old.Edges[0]]), None, "invalid_solid", "No loose edges")

    def patterned(radius, polar):
        pattern = (dict(op="polar_pattern", origin=[0, 0, 0], axis="-Z", angle=150)
                   if polar else dict(op="linear_pattern", step=[-9, 1, 0]))
        return _build({"params": {"radius": radius}, "nodes": [
            dict(id="plate", op="box", origin=[-30, -30, 0], size=[60, 60, 10]),
            dict(id="tool", op="cylinder", origin=[11, 0, -1], radius="$radius", height=12),
            dict(id="holes", input="tool", count=4, **pattern),
            dict(id="drilled", op="cut", left="plate", right="holes"),
            dict(id="placed", op="translate", input="drilled", offset=[5, -7, 13]),
        ], "output": "placed"})

    for polar in (True, False):
        previous, candidate = [patterned(r, polar) for r in (2, 3)]
        regions = infer_regions(previous, candidate)
        delta = compare_changes(previous.shape, candidate.shape, regions)
        report(regions is not None and len(regions) == 8 and delta["added"] is None
               and math.isclose(delta["removed_volume"], 200 * math.pi, abs_tol=1e-7),
               f"Changed pattern seed follows all placements and final translation, polar={polar}")
        damaged = candidate.shape.cut(Part.makeBox(2, 2, 12, Vector(4, -15, 12)))
        reject(previous.shape, damaged, regions, "outside_regions",
               f"Array does not authorize damage between independent stations, polar={polar}")

    def attached(x, radius):
        return _build({"params": {"x": x, "radius": radius}, "nodes": [
            dict(id="stock", op="box", size=[40, 10, 6], origin=[-20, -5, 3]),
            dict(id="anchor", op="box", size=[2, 2, 6], origin=["$x", -1, 0]),
            dict(id="tool", op="cylinder", radius="$radius", height=8),
            dict(id="placed", op="attach", input="tool",
                 reference={"node": "anchor", "kind": "plane", "direction": "Z"}),
            dict(id="part", op="cut", left="stock", right="placed"),
        ], "output": "part"})

    first = attached(-11, 2)
    for x, r in ((9, 2), (-11, 3)):
        candidate = attached(x, r)
        regions = infer_regions(first, candidate)
        compare_changes(first.shape, candidate.shape, regions)
        report(regions is not None and len(regions) == 2
               and regions[-1]["min"] == [x + 1 - r, -r, 2]
               and regions[-1]["max"] == [x + 1 + r, r, 10],
               f"Attached cutter uses resolved world bounds after reference or input edit, x={x}")
        damaged = candidate.shape.cut(Part.makeBox(2, 2, 8, Vector(-1, -1, 2)))
        reject(first.shape, damaged, regions, "outside_regions",
               "Attachment does not authorize intervening material")
