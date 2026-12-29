"""Headless material regressions. Run with FreeCAD's python.exe -I -B -X utf8."""
from __future__ import annotations

import math
import os
from pathlib import Path
import sys
import tempfile


def _crescent(radius, shift, length):
    # One disk minus its overlap with an equally sized, shifted disk.
    half = shift / 2
    return (2 * radius**2 * math.asin(half / radius)
            + shift * math.sqrt(radius**2 - half**2)) * length


def _pairs():
    """Correct candidates and errors preserving bounds, surface area and volume."""
    from FreeCAD import Vector
    import Part

    def prism(points, vector):
        wire = Part.makePolygon([Vector(*p) for p in [*points, points[0]]])
        return Part.Face(wire).extrude(Vector(*vector))

    def tube(dy):
        axis = Vector(1, 0, 0)
        base = Part.makeCylinder(12, 32, Vector(-37, 16, 7), axis)
        return base.cut(Part.makeCylinder(7, 36, Vector(-39, 16 + dy, 7), axis))

    yield "negative_x_sleeve", 1, tube(0), tube(0.1), _crescent(7, 0.1, 32)

    def recess(dx):
        block = Part.makeBox(54, 40, 18, Vector(-32, 11, -17))
        path = [(x + dx, y, 3) for x, y in [(-27, 23), (-9, 23), (-9, 37), (-27, 37)]]
        return block.cut(prism(path, (0, 0, -9)))

    yield "offset_recess", 1, recess(0), recess(0.1), 0.1 * 14 * 7

    def angle(dx):
        foot = Part.makeBox(41, 20, 5, Vector(4, -17, 6))
        upright = Part.makeBox(7, 20, 25, Vector(4, -17, 11))
        drill = Part.makeCylinder(2, 24, Vector(7.5 + dx, 5, 29), Vector(0, -1, 0))
        return foot.fuse(upright).cut(drill)

    yield "side_drilled_angle", 1, angle(0), angle(0.1), _crescent(2, 0.1, 20)

    def blind(floor, dy):
        blank = Part.makeCylinder(18, 28, Vector(-20, -6, 30), Vector(0, 0, -1))
        return blank.cut(Part.makeCylinder(5, 32 - floor, Vector(-13, -10 + dy, floor)))

    for turn, floor in enumerate((22, 15), 1):
        yield "deepen_eccentric_bore", turn, blind(floor, 0), blind(floor, 0.5), _crescent(5, 0.5, 30 - floor)

    def perforated(radius, dx):
        plate = Part.makeBox(64, 30, 14, Vector(7 - 32, -4 - 15, 8 - 7))
        cutters = [Part.makeCylinder(radius, 18, Vector(x, y, 17), Vector(0, 0, -1))
                   for x, y in ((-9, -7), (23 + dx, -1))]
        return plate.cut(Part.makeCompound(cutters))

    for turn, radius in enumerate((3, 4.5), 1):
        yield "offset_pair_revision", turn, perforated(radius, 0), perforated(radius, 0.1), _crescent(radius, 0.1, 14)

    def section(width):
        # Change the notch aspect ratio but retain its area and the outer perimeter.
        edge, level = 18 - width, 26 - 221 / width
        points = [(8, y, z) for y, z in [(-13, 4), (18, 4), (18, level), (edge, level), (edge, 26), (-13, 26)]]
        return prism(points, (-11, 0, 0))

    yield "reversed_section", 1, section(17), section(17.1), 0.1 * (221 / 17.1) * 11

    def side(depth, dx):
        base = Part.makeBox(49, 32, 27, Vector(-14, -18, 5))
        tool = Part.makeCylinder(4, depth, Vector(18+dx, 14, 17), Vector(0, -1, 0))
        return base.cut(tool)

    for turn, depth in enumerate((17, 24), 1):
        yield "side_depth_revision", turn, side(depth, 0), side(depth, .1), _crescent(4, .1, depth)

    def pad(dy):
        base = Part.makeBox(28, 38, 26, Vector(-23, 6, -8))
        post = Part.makeCylinder(6, 14, Vector(5, 30+dy, 2), Vector(1, 0, 0))
        return base.fuse(post)

    yield "additive_span", 1, pad(0), pad(.1), _crescent(6, .1, 14)

    def enclosed(dx):
        stock = Part.makeBox(42, 30, 26, Vector(-18, 6, -5))
        return stock.cut(Part.makeBox(24, 14, 12, Vector(-10+dx, 12, 1)))

    def connected(dy):
        a = Part.makeBox(12, 28, 20, Vector(-22, -14, 2))
        b = Part.makeBox(12, 28, 20, Vector(10, -14, 2))
        bridge = Part.makeBox(20, 8, 8, Vector(-10, -4+dy, 8))
        return a.fuse(bridge).fuse(b)

    # Keep every sampled point on its expected side, but shift the actual material.
    yield "enclosed_subtraction", 1, enclosed(0), enclosed(.002), 14*12*.002
    yield "joined_regions", 1, connected(0), connected(.002), 20*8*.002

    def attached(length, dy):
        stock = Part.makeBox(24, 18, 12, Vector(9, -21, 3))
        return stock.fuse(Part.makeBox(length, 8, 4, Vector(33, -16+dy, 7)))

    def vented(dy):
        stock = Part.makeBox(34, 24, 28, Vector(-12, 4, -6))
        core = Part.makeBox(16, 12, 14, Vector(-5, 10, 0))
        duct = Part.makeBox(15, 4, 3, Vector(9, 13+dy, 10))
        return stock.cut(core).cut(duct)

    for turn, length in enumerate((6, 10), 1):
        yield "attached_end_revision", turn, attached(length, 0), attached(length, .002), length*4*.002
    yield "offset_vent", 1, vented(0), vented(.002), 11*3*.002


def verify(check_material):
    import Part
    from FreeCAD import Vector
    from benchmark_material import check_sections
    from cad_benchmark_cases import FRESH_CASES, HOLDOUT_CASES, TRANSFER_CASES, SPATIAL_CASES, RELATION_CASES, assess

    cases = (*HOLDOUT_CASES, *FRESH_CASES, *TRANSFER_CASES, *SPATIAL_CASES, *RELATION_CASES)
    targets = {(case["id"], index): turn["expected"] for case in cases
               for index, turn in enumerate(case["turns"], 1) if "from_origin" not in turn["expected"]}
    directional, = [t["expected"] for c in cases for t in c["turns"] if "from_origin" in t["expected"]]
    block = Part.makeBox(20, 20, 20, Vector(-10, -10, -10))
    for start, valid in ((-11, True), (-7, False)):
        body = block.cut(Part.makeBox(14, 18, 14, Vector(-7, start, -7)))
        result = check_sections(body, directional["from_origin"])
        assert result["status"] == ("relations_match" if valid else "relations_mismatch")
        assert (not assess(body, directional)) is valid
        if valid:
            assert all(math.isclose(n, 0 if k == "-Y" else 3, abs_tol=1e-7)
                       for k, n in result["material_lengths_mm"].items())
    print("PASS directional_clearance opposite openings")

    tested = 0
    for name, turn, original, shifted, difference in _pairs():
        bounds = original.optimalBoundingBox(False, False), shifted.optimalBoundingBox(False, False)
        for key in ("XMin", "YMin", "ZMin", "XMax", "YMax", "ZMax"):
            if abs(getattr(bounds[0], key) - getattr(bounds[1], key)) > 1e-6:
                raise AssertionError((name, turn, key))
        for field in ("Volume", "Area"):
            if not math.isclose(getattr(original, field), getattr(shifted, field), rel_tol=0, abs_tol=1e-6):
                raise AssertionError((name, turn, field))
        for source, status, amount in ((original, "match", 0), (shifted, "mismatch", difference)):
            # Post-run scoring reads only the serialized candidate.
            with tempfile.TemporaryDirectory(prefix="synthetic_brep_") as temp:
                path = str(Path(temp) / "candidate.brep")
                source.exportBrep(path)
                shape = Part.Shape()
                shape.read(path)
            # Reproduce the legacy false positives, including its point samples.
            if assess(shape, targets[name, turn]):
                raise AssertionError((name, turn, "legacy control no longer equivalent"))
            result = check_material(shape, name, turn)
            if result["status"] != status or any(
                not math.isclose(result[key], amount, rel_tol=0, abs_tol=1e-5)
                for key in ("missing_mm3", "extra_mm3")
            ):
                raise AssertionError((name, turn, status, amount, result))
        if name == "deepen_eccentric_bore":
            result = check_material(original, name, 3 - turn)
            key, zero = ("extra_mm3", "missing_mm3") if turn == 1 else ("missing_mm3", "extra_mm3")
            if (result["status"] != "mismatch" or result[zero] != 0
                    or abs(result[key] - 7 * 25 * math.pi) > 1e-5):
                raise AssertionError((name, turn, "oriented differences", result))
        tested += 1
        print("PASS", name, turn)
    if tested != len(targets):
        raise AssertionError("Missing synthetic controls")


if __name__ == "__main__":
    if not sys.flags.isolated or "FreeCAD" in sys.modules:
        raise SystemExit("Run in a fresh FreeCAD Python interpreter with -I -B -X utf8.")
    with tempfile.TemporaryDirectory(prefix="cadagent_oracle_", ignore_cleanup_errors=True) as folder:
        for key in ("FREECAD_USER_HOME", "FREECAD_USER_DATA", "FREECAD_USER_TEMP", "CADAGENT_DATA_DIR",
                    "APPDATA", "LOCALAPPDATA", "USERPROFILE", "HOME"):
            os.environ[key] = folder
        import FreeCAD
        if FreeCAD.GuiUp or FreeCAD.listDocuments():
            raise SystemExit("Headless process required.")
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from benchmark_material import check_material
        verify(check_material)
