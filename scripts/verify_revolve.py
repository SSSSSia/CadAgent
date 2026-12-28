"""Headless FreeCAD regression checks for the declarative revolve operation."""
from __future__ import annotations

import math


def _measure(shape, volume, area):
    if shape.isNull() or not shape.isValid() or len(shape.Solids) != 1:
        raise AssertionError("Expected a single valid solid")
    shape.check(True)  # Include OCC's boolean-operation self-intersection checks.
    for field, expected in (("Volume", volume), ("Area", area)):
        actual = getattr(shape, field)
        if not math.isclose(actual, expected, abs_tol=1e-6, rel_tol=0):
            raise AssertionError(f"{field} {actual:.9g}, expected {expected:.9g}")


def _probe(shape, point, material):
    if shape.isInside(point, 1e-7, False) != material:
        raise AssertionError(f"Expected {'material' if material else 'void'} at {point}")


def _stepped_sweep(plane, axis, u, v, side, angle):
    """Compare with two axial cylinders and a pair of radial end faces."""
    from FreeCAD import Vector
    from agent.feature_model import _build

    section = [(0, 0), (5, 0), (5, 3), (3, 3), (3, 7), (0, 7), (0, 0)]
    if axis == "U":
        axial, radial, radius, length = u, v, 7, 5
        profile = [[x, side * y] for x, y in section]
    else:
        axial, radial, radius, length = v, u, 5, 7
        profile = [[side * x, y] for x, y in section]
    node = {"id": "step", "op": "revolve", "plane": plane, "axis": axis,
            "origin": [7, -3, 11], "profile": profile, "angle": angle}
    shape = _build({"nodes": [node], "output": "step"}).shape
    # First three axial mm have the large radius. The rest have radius 3.
    fraction = abs(angle) / 360
    volume = fraction * math.pi * (radius**2 * 3 + 3**2 * (length - 3))
    area = fraction * math.tau * (radius**2 + 3 * radius + 3 * (length - 3))
    if fraction < 1:
        area += 2 * (5 * 3 + 3 * 4)
    _measure(shape, volume, area)

    # Mid-quadrant probes independently use the right-hand rule in world space.
    pivot = Vector(7, -3, 11)
    arm = radial * (side / math.sqrt(2))
    normal = axial.cross(arm) * (1 if angle > 0 else -1)
    for height, r, material in ((2.9, radius - 0.1, True), (3.1, radius - 0.1, False),
                                (length - 0.1, 2.9, True), (length - 0.1, 3.1, False)):
        center = pivot + axial * height
        _probe(shape, center + (arm + normal) * r, material)
        _probe(shape, center + (arm - normal) * r, material and fraction == 1)


def _clipped_sector(shape, outer, side):
    """Quarter annulus cut to four mm in height by a separate box."""
    from FreeCAD import Vector

    end = math.pi * (outer**2 - 2**2) / 4
    area = 2 * end + 4 * (math.pi * (outer + 2) / 2 + 2 * (outer - 2))
    _measure(shape, 4 * end, area)
    for r, z, material in ((1.9, -3, False), (2.1, -3, True), (outer - 0.1, -3, True),
                           (outer + 0.1, -3, False), (4, -5.1, False), (4, -4.9, True),
                           (4, -1.1, True), (4, -0.9, False)):
        d = r / math.sqrt(2)
        _probe(shape, Vector(8 + d, 4 + side * d, z), material)
    _probe(shape, Vector(11, 4 - side * 3, -3), False)


def _sweep_tolerance():
    """Compare acceptance with OCC itself, without assuming a minimum angle."""
    from FreeCAD import Vector
    import Part
    from agent.feature_model import _build
    from core.feature_plan import FeatureError

    rejected = accepted = 0
    for inner, angle in ((0, 1e-7), (0, 1e-5), (4, 1e-5), (0, 1e-4), (0, 359.999999999)):
        profile = [[inner, 0], [5, 0], [5, 3], [inner, 3]]
        points = [Vector(x, y, 0) for x, y in profile]
        face = Part.Face(Part.makePolygon([*points, points[0]]))
        raw = face.revolve(Vector(0, 0, 0), Vector(0, 1, 0), angle)
        try:
            raw.check(True)
            valid = True
        except ValueError:
            valid = False
        node = {"id": "sector", "op": "revolve", "axis": "V", "profile": profile, "angle": angle}
        try:
            model = _build({"nodes": [node], "output": "sector"})
        except FeatureError as exc:
            if valid or exc.diagnostic != {
                "code": "invalid_solid", "path": "sector", "node": "sector", "operation": "revolve",
            }:
                raise
            if raw.isValid():
                rejected += 1  # Only the stricter check caught this overlap.
        else:
            if not valid:
                raise AssertionError(f"Accepted overlapping sweep faces at {angle} degrees")
            fraction = angle / 360
            end = fraction * math.pi * (5**2 - inner**2)
            area = 2 * end + 3 * (fraction * math.tau * (5 + inner) + 2 * (5 - inner))
            _measure(model.shape, 3 * end, area)
            accepted += 1
    if not rejected or not accepted:
        raise AssertionError("Expected both a strict-only rejection and a valid narrow sector")


def _parameter_updates(doc, report):
    from agent.feature_model import prepare
    from core.feature_plan import FeatureError

    plan = {
        "params": {"sweep": 90, "radius": 6},
        "nodes": [
            {"id": "ring", "op": "revolve", "plane": "XZ", "origin": [8, 4, -5],
             "axis": "V", "angle": "$sweep",
             "profile": [[2, -2], ["$radius", -2], ["$radius", 6], [2, 6]]},
            {"id": "clip", "op": "box", "origin": [-4, -8, -5], "size": [24, 24, 4]},
            {"id": "result", "op": "intersect", "left": "ring", "right": "clip"},
        ],
        "output": "result",
    }
    model = prepare({"plan": plan}, doc)
    obj = model.publish(doc)
    _clipped_sector(obj.Shape, 6, 1)
    report(True, "Revolved annulus intersects the clipping box at both axial limits")

    for patch, outer in (({"sweep": -90}, 6), ({"radius": 8}, 8)):
        updated = prepare({"changes": patch}, doc, cached=model)
        if updated.rebuilt != ["ring", "result"] or updated.shapes["clip"] is not model.shapes["clip"]:
            raise AssertionError("The unchanged box should be reused")
        updated.publish(doc)
        _clipped_sector(obj.Shape, outer, -1)
        model = updated
        report(True, f"Revolve parameter {next(iter(patch))} updates the sector and intersection")

    for patch, code in (({"sweep": 361}, "invalid_value"), ({"radius": -1}, "invalid_profile")):
        try:
            prepare({"changes": patch}, doc, cached=model)
        except FeatureError as exc:
            if exc.diagnostic["code"] != code or exc.diagnostic["node"] != "ring":
                raise
        else:
            raise AssertionError("Expected invalid sweep or axis-crossing section to be rejected")
    if obj.CadAgentPlan != model.record or len(doc.Objects) != 1:
        raise AssertionError("Rejected update changed the saved model")
    _clipped_sector(obj.Shape, 8, -1)
    report(True, "Invalid angle and crossing profile leave the previous sector intact")


def run_revolve_checks(report):
    """Call from verify_freecad_behavior with its report(ok, label, detail) callback."""
    import FreeCAD
    from FreeCAD import Vector

    if FreeCAD.GuiUp or FreeCAD.listDocuments():
        raise RuntimeError("Run in a fresh headless FreeCAD process with no documents")
    x, y, z = Vector(1, 0, 0), Vector(0, 1, 0), Vector(0, 0, 1)
    for plane, u, v in (("XY", x, y), ("XZ", x, z), ("YZ", y, z)):
        for axis in ("U", "V"):
            label = f"Revolve {plane}/{axis} through signed quarter and full turns on both sides"
            failures = []
            for side in (-1, 1):
                for angle in (-360, -90, 90, 360):
                    try:
                        _stepped_sweep(plane, axis, u, v, side, angle)
                    except Exception as exc:
                        failures.append(f"side={side}, angle={angle}: {exc}")
            report(not failures, label, " | ".join(failures))

    label = "Revolve rejects kernel-tolerance overlaps and retains valid narrow sectors"
    try:
        _sweep_tolerance()
    except Exception as exc:
        report(False, label, str(exc))
    else:
        report(True, label)

    doc = FreeCAD.newDocument("RevolveVerification")
    try:
        _parameter_updates(doc, report)
    except Exception as exc:
        report(False, "Revolve parameter and intersection checks", str(exc))
    finally:
        FreeCAD.closeDocument(doc.Name)
