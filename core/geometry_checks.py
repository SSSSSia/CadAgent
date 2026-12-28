"""Validate requested measurements against the generated BREP, before display."""

from __future__ import annotations

import math

from core.geometry_analyzer import extract_holes

_TOL = 1e-4  # absolute tolerance in mm, independent of model scale
_HOLE_KEYS = {"center", "diameter", "axis", "through", "depth"}


class GeometryMismatch(ValueError):
    """A measurable disagreement, distinct from a malformed check request."""

    def __init__(self, field, expected, message):
        super().__init__(message)
        self.field = field
        self.expected = expected


def _number(value):
    return type(value) in (float, int) and math.isfinite(value)


def _xyz(value, name):
    if not (isinstance(value, (list, tuple)) and len(value) == 3 and all(map(_number, value))):
        raise ValueError(f"{name} must be three finite world coordinates (X, Y, Z) in mm.")


def _matches(key, expected, actual):
    if key in ("through", "axis"):
        return expected == actual
    if key in ("center", "size"):
        return all(abs(a - b) <= _TOL for a, b in zip(expected, actual))
    return abs(expected - actual) <= _TOL


def _check_holes(shape, specs):
    from core.doc_analyzer import _extract_shape_info

    if not isinstance(specs, list):
        raise ValueError("holes must be a list of expected hole dictionaries.")
    for i, spec in enumerate(specs):
        if not isinstance(spec, dict) or spec.keys() - _HOLE_KEYS:
            raise ValueError(f"holes[{i}] must be a dictionary with keys from {sorted(_HOLE_KEYS)}.")
        if "center" in spec:
            _xyz(spec["center"], f"holes[{i}].center")
        for key in ("diameter", "depth"):
            if key in spec and (not _number(spec[key]) or spec[key] <= 0):
                raise ValueError(f"holes[{i}].{key} must be a positive measurement in mm.")
        if "axis" in spec and spec["axis"] not in ("X", "Y", "Z"):
            raise ValueError(f"holes[{i}].axis must be X, Y or Z.")
        if "through" in spec and not isinstance(spec["through"], bool):
            raise ValueError(f"holes[{i}].through must be True or False.")

    info = _extract_shape_info(shape)
    if any(
        f.geom_type == "Cylinder"
        and (f.cylinder_side is None or (f.cylinder_side == "inner" and not f.axial_range))
        for solid in info.solids
        for f in solid.faces
    ):
        raise ValueError("Cannot verify all holes. Only full cylindrical walls along X/Y/Z are measured.")
    actual = [
        dict(
            center=h.center,
            diameter=2 * h.radius,
            axis="XYZ"[h.axis.index(1)],
            through=h.through,
            depth=h.depth,
        )
        for h in extract_holes(info)
    ]
    if len(actual) != len(specs):
        raise GeometryMismatch(
            "holes",
            specs,
            f"Hole count: expected {len(specs)}, measured {len(actual)}. "
            "Check cutter placement and include all bores, counting each stepped hole once.",
        )

    # Partial specifications can overlap. Reassign earlier matches when a
    # later specification needs a particular bore, without reusing a hole.
    candidates = [
        [j for j, hole in enumerate(actual) if all(_matches(k, v, hole[k]) for k, v in spec.items())]
        for spec in specs
    ]
    assigned = {}

    def assign(i, seen):
        # Prefer unused bores for large groups of identical specifications.
        for j in candidates[i]:
            if j not in assigned:
                assigned[j] = i
                return True
        for j in candidates[i]:
            if j in seen:
                continue
            seen.add(j)
            if assign(assigned[j], seen):
                assigned[j] = i
                return True
        return False

    for i in sorted(range(len(specs)), key=lambda n: len(candidates[n])):
        spec = specs[i]
        if not candidates[i]:
            nearest = min(
                actual,
                key=lambda h: (
                    math.dist(h["center"], spec["center"])
                    if "center" in spec
                    else sum(not _matches(k, v, h[k]) for k, v in spec.items())
                ),
            )
            raise GeometryMismatch(
                "holes",
                specs,
                f"No match for holes[{i}]={spec}. Closest measured: {nearest}. "
                "Use world XYZ midpoints. through=None means unverified.",
            )
        if not assign(i, set()):
            raise GeometryMismatch(
                "holes",
                specs,
                f"No distinct match for holes[{i}]={spec}. Matching bores are "
                "already counted. Check for duplicate centers or overlapping cutters.",
            )


def check_geometry(result, *, size=None, center=None, solid_count=None, holes=None, volume=None) -> str:
    """Check a Workplane or FreeCAD Shape against specified world-space measurements.

    size and center refer to the global bounding box. volume is in mm³. holes lists *all*
    expected bores, in any order. Each may specify center (XYZ midpoint),
    diameter (smallest stage), axis (X/Y/Z), through (bool) and total depth.
    Unspecified measurements are skipped. Any mismatch raises ValueError.
    """
    # val() preserves compounds so solid_count can test multi-solid results.
    shape = result.val() if callable(getattr(result, "val", None)) else result
    if not callable(getattr(shape, "isNull", None)) or shape.isNull():
        raise ValueError("check_geometry needs a non-empty Workplane or FreeCAD Shape.")
    checked = []
    if size is not None or center is not None:
        # Avoid display mesh deflection when the kernel offers exact bounds.
        bb = (
            shape.optimalBoundingBox(False, False)
            if hasattr(shape, "optimalBoundingBox")
            else shape.BoundBox
        )
        spans = [(getattr(bb, a + "Min"), getattr(bb, a + "Max")) for a in "XYZ"]
        for name, expected, measured in (
            ("size", size, tuple(b - a for a, b in spans)),
            ("center", center, tuple((a + b) / 2 for a, b in spans)),
        ):
            if expected is not None:
                _xyz(expected, name)
                if not _matches(name, expected, measured):
                    raise GeometryMismatch(
                        name,
                        expected,
                        f"World bounding box {name}: expected {expected}, "
                        f"measured {measured} mm. Check dimensions and placement.",
                    )
                checked.append(name)
    if volume is not None:
        if not _number(volume) or volume <= 0:
            raise ValueError("volume must be a positive finite value in mm3.")
        measured = shape.Volume
        if not math.isclose(measured, volume, abs_tol=1e-4, rel_tol=0):
            raise GeometryMismatch(
                "volume", volume, f"Expected volume={volume}, measured {measured:.9f} mm3."
            )
        checked.append("volume")
    if solid_count is not None:
        if type(solid_count) is not int or solid_count < 0:
            raise ValueError("solid_count must be a non-negative integer.")
        count = len(shape.Solids)
        if count != solid_count:
            raise GeometryMismatch(
                "solid_count",
                solid_count,
                f"Expected solid_count={solid_count}, measured {count}. "
                "Check overlap, unions and disconnected parts.",
            )
        checked.append("solid_count")
    if holes is not None:
        _check_holes(shape, holes)
        checked.append(f"holes={len(holes)}")
    if not checked:
        return "No geometry checks requested."
    return "Geometry checks passed: " + ", ".join(checked)
