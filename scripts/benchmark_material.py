"""Independent world-space material and directional references for fixed benchmark suites.

Only synthetic drawing dimensions are used. Never consume generated code, the
feature plan, an execution fixture, or a host review as a reference.
"""
from __future__ import annotations

import math

MATERIAL_TOLERANCE_MM3 = 1e-4  # Absolute tolerance on missing + extra material.
_TURNS = {
    "negative_x_sleeve": 1, "offset_recess": 1, "side_drilled_angle": 1,
    "deepen_eccentric_bore": 2, "offset_pair_revision": 2, "reversed_section": 1,
    "side_depth_revision": 2, "additive_span": 1,
    "enclosed_subtraction": 1, "joined_regions": 1,
    "attached_end_revision": 2, "offset_vent": 1,
}


def _reference(case_id, turn):
    """Return a private Part shape and a separate analytic volume in mm³."""
    from FreeCAD import Vector
    import Part

    if case_id == "negative_x_sleeve":
        direction = Vector(-1, 0, 0)
        tube = Part.makeCylinder(12, 32, Vector(-5, 16, 7), direction)
        opening = Part.makeCylinder(7, 34, Vector(-4, 16, 7), direction)
        return tube.cut(opening), math.pi * (12**2 - 7**2) * 32

    if case_id == "offset_recess":
        stock = Part.makeBox(54, 40, 18, Vector(-32, 11, -17))
        # Top at +1, floor at -6. Overshoot only the open side.
        pocket = Part.makeBox(18, 14, 8, Vector(-27, 23, -6))
        return stock.cut(pocket), 54 * 40 * 18 - 18 * 14 * 7

    if case_id == "side_drilled_angle":
        # One XZ boundary swept through the full width of the bracket.
        outline = [(4, 6), (45, 6), (45, 11), (11, 11), (11, 36), (4, 36), (4, 6)]
        wire = Part.makePolygon([Vector(x, -17, z) for x, z in outline])
        bracket = Part.Face(wire).extrude(Vector(0, 20, 0))
        hole = Part.makeCylinder(2, 22, Vector(7.5, -18, 29), Vector(0, 1, 0))
        return bracket.cut(hole), (41 * 5 + 7 * 25 - math.pi * 2**2) * 20

    if case_id == "deepen_eccentric_bore":
        depth = (8, 15)[turn - 1]
        stock = Part.makeCylinder(18, 28, Vector(-20, -6, 2))
        bore = Part.makeCylinder(5, depth + 1, Vector(-13, -10, 31), Vector(0, 0, -1))
        return stock.cut(bore), math.pi * (18**2 * 28 - 5**2 * depth)

    if case_id == "offset_pair_revision":
        radius = (6, 9)[turn - 1] / 2
        plate = Part.makeBox(64, 30, 14, Vector(-25, -19, 1))
        for x, y in ((-9, -7), (23, -1)):
            plate = plate.cut(Part.makeCylinder(radius, 16, Vector(x, y, 0)))
        return plate, (64 * 30 - 2 * math.pi * radius**2) * 14

    if case_id == "reversed_section":
        # The local YZ polygon is a 31 × 22 rectangle less a 17 × 13 corner.
        # A negative X sweep ends at 8 - 11 = -3.
        stock = Part.makeBox(11, 31, 22, Vector(-3, -13, 4))
        notch = Part.makeBox(13, 18, 14, Vector(-4, 1, 13))
        return stock.cut(notch), (31 * 22 - 17 * 13) * 11

    if case_id == "side_depth_revision":
        floor = (-3, -10)[turn-1]
        stock = Part.makeBox(49, 32, 27, Vector(-14, -18, 5))
        tool = Part.makeCylinder(4, 15-floor, Vector(18, floor, 17), Vector(0, 1, 0))
        return stock.cut(tool), 49*32*27 - math.pi*4**2*(14-floor)

    if case_id == "additive_span":
        # Use a prismatic profile and a reversed span overlapping the base.
        yz = [(6, -8), (44, -8), (44, 18), (6, 18), (6, -8)]
        wire = Part.makePolygon([Vector(5, y, z) for y, z in yz])
        stock = Part.Face(wire).extrude(Vector(-28, 0, 0))
        post = Part.makeCylinder(6, 16, Vector(19, 30, 2), Vector(-1, 0, 0))
        return stock.fuse(post), 28*38*26 + math.pi*6**2*14

    if case_id == "enclosed_subtraction":
        stock = Part.makeBox(42, 30, 26, Vector(-18, 6, -5))
        pocket = Part.makeBox(24, 14, 12, Vector(-10, 12, 1))
        return stock.cut(pocket), 42*30*26 - 24*14*12

    if case_id == "joined_regions":
        # Cut a single large prism from four sides, independently of a union graph.
        full = Part.makeBox(44, 28, 20, Vector(-22, -14, 2))
        for y in (-15, 4):
            full = full.cut(Part.makeBox(20, 11, 22, Vector(-10, y, 1)))
        for z in (1, 16):
            full = full.cut(Part.makeBox(20, 10, 7, Vector(-10, -5, z)))
        return full, 2*12*28*20 + 20*8*8

    if case_id == "attached_end_revision":
        length = (6, 10)[turn-1]
        # Start with the full envelope. Trim four margins away at the end.
        full = Part.makeBox(24+length, 18, 12, Vector(9, -21, 3))
        for y in (-22, -8):
            full = full.cut(Part.makeBox(length+1, 6, 14, Vector(33, y, 2)))
        for z in (2, 11):
            full = full.cut(Part.makeBox(length+1, 10, 5, Vector(33, -17, z)))
        return full, 24*18*12 + length*8*4

    if case_id == "offset_vent":
        # Sweep a single connected negative volume from the far side.
        shell = Part.makeBox(34, 24, 28, Vector(-12, 4, -6))
        core = Part.makeBox(16, 12, 14, Vector(-5, 10, 0))
        corners = [Vector(23, y, z) for y, z in ((13, 10), (17, 10), (17, 13), (13, 13), (13, 10))]
        exit_tool = Part.Face(Part.makePolygon(corners)).extrude(Vector(-12, 0, 0))
        return shell.cut(core.fuse(exit_tool)), 34*24*28 - 16*12*14 - 11*4*3

    raise ValueError("No independent reference")


def _volume(shape, *, difference=False):
    if shape.isNull() or not shape.isValid():
        raise ValueError("Invalid shape")
    pending = [shape]
    volumes = []
    while pending:
        item = pending.pop()
        if item.ShapeType == "Solid":
            volume = item.Volume
            if not math.isfinite(volume) or volume <= 0:
                raise ValueError("Invalid solid volume")
            volumes.append(volume)
        elif item.ShapeType in ("Compound", "CompSolid"):
            children = item.childShapes()
            if not children and (not difference or item.ShapeType != "Compound"):
                raise ValueError("Empty input")
            pending.extend(children)
        else:
            raise ValueError("Non-solid material")
    # OCC may nest one or more empty compounds after an exact subtraction.
    # BOPCheck rejects empty inputs, so allow only a valid empty difference.
    if not volumes:
        if difference and shape.Volume == 0:
            return 0.0
        raise ValueError("Inconsistent empty difference")
    shape.check(True)
    total = math.fsum(volumes)
    if not math.isclose(total, shape.Volume, rel_tol=0, abs_tol=MATERIAL_TOLERANCE_MM3):
        raise ValueError("Inconsistent solid volumes")
    return total


def check_sections(shape, requirement):
    """An unscaled design has no unique material reference. Check six ray sections instead."""
    from FreeCAD import Vector
    import Part

    result = {"status": "unknown"}
    try:
        _volume(shape)
        shape.check(True)
        origin = Vector()
        box = shape.optimalBoundingBox(False, False)
        if (len(shape.Solids) != 1 or not box.isInside(origin)
                or shape.isInside(origin, 1e-7, True) or shape.distToShape(Part.Vertex(origin))[0] <= 1e-6):
            return {"status": "relations_mismatch"}
        directions = [requirement["clear"], *requirement["walls"]]
        spans = {}
        for key in directions:
            xyz = [0, 0, 0]
            xyz["XYZ".index(key[1])] = 1 if key[0] == "+" else -1
            v = Vector(*xyz)
            length = box.DiagonalLength + 1
            section = Part.makeLine(origin, v * length).section(shape)
            hits = sorted({vertex.Point.Length for vertex in section.Vertexes})
            ends = [0, *hits, length]
            spans[key] = sum(b-a for a, b in zip(ends, ends[1:])
                             if b-a > 1e-6 and shape.isInside(v*((a+b)/2), 1e-7, False))
            if (key == requirement["clear"] and hits) or (key != requirement["clear"] and spans[key] <= 1e-6):
                return {"status": "relations_mismatch"}
        return {"status": "relations_match", "material_lengths_mm": spans}
    except Exception:
        return result


def check_material(shape, case_id, turn) -> dict:
    """Compare both oriented differences. Return no kernel errors or source data."""
    result = dict(status="not_applicable", missing_mm3=None, extra_mm3=None)
    if (type(case_id) is not str or type(turn) is not int
            or not 1 <= turn <= _TURNS.get(case_id, 0)):
        return result
    result["status"] = "unknown"
    if shape is None:
        return result
    try:
        reference, analytic = _reference(case_id, turn)
        candidate = shape.copy()
        expected = _volume(reference)
        actual = _volume(candidate)
        if (not math.isclose(expected, analytic, rel_tol=0, abs_tol=MATERIAL_TOLERANCE_MM3)
                or len(reference.Solids) != 1):
            return result
        missing = _volume(reference.cut(candidate), difference=True)
        extra = _volume(candidate.cut(reference), difference=True)
        if (missing > expected + MATERIAL_TOLERANCE_MM3 or extra > actual + MATERIAL_TOLERANCE_MM3
                or abs((missing - extra) - (expected - actual)) > MATERIAL_TOLERANCE_MM3):
            return result
        ok = missing + extra <= MATERIAL_TOLERANCE_MM3 and len(candidate.Solids) == 1
        result.update(status="match" if ok else "mismatch", missing_mm3=missing, extra_mm3=extra)
    except Exception:
        # Failed booleans and unreadable BREPs never count as zero error.
        pass
    return result
