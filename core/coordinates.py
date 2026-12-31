"""Right-handed workplanes and world-space anchors, independent of FreeCAD."""
from __future__ import annotations

import math

PLANE_ROTATE = {
    "XY": None,
    "XZ": ((1.0, 0.0, 0.0), 90.0),
    "YZ": ((1.0, 1.0, 1.0), 120.0),
}
AXES = {sign + axis: tuple((-1 if sign else 1) * int(axis == a) for a in "XYZ")
        for axis in "XYZ" for sign in ("", "-")}
BOX_ANCHORS = {"min": (False, False, False), "base": (True, True, False),
               "center": (True, True, True)}


def turn(point, origin, axis, degrees):
    """Rigid right-hand rotation about a signed world axis through a pivot."""
    k = "XYZ".index(axis[-1])
    a, b = (k+1) % 3, (k+2) % 3
    angle = degrees*AXES[axis][k]
    if angle % 90 == 0:
        c, s = ((1, 0), (0, 1), (-1, 0), (0, -1))[int(angle/90) % 4]
    else:
        c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    x, y = point[a]-origin[a], point[b]-origin[b]
    out = list(point)
    out[a] = origin[a] + c*x - s*y
    out[b] = origin[b] + s*x + c*y
    return tuple(out)


def rotate_vec(x, y, z, plane):
    if plane == "XY":
        return x, y, z
    if plane == "XZ":
        return x, -z, y
    if plane == "YZ":
        return z, x, y
    raise ValueError(f"Unknown workplane '{plane}'")


PLANE_NORMAL = {p: rotate_vec(0.0, 0.0, 1.0, p) for p in PLANE_ROTATE}


def to_local(x, y, z, plane, origin):
    x, y, z = x - origin[0], y - origin[1], z - origin[2]
    if plane == "XY":
        return x, y, z
    if plane == "XZ":
        return x, z, -y
    if plane == "YZ":
        return y, z, x
    raise ValueError(f"Unknown workplane '{plane}'")


def center_offset(dims, centered, *, radial=False):
    """Offset from the specified anchor to Part's corner or radial base centre."""
    if isinstance(centered, bool):
        centered = (centered,) * 3
    if (not isinstance(centered, (tuple, list)) or len(centered) != 3
            or not all(isinstance(flag, bool) for flag in centered)):
        raise ValueError("centered must be a bool or three axis booleans.")
    return tuple((int(radial and i < 2) - int(flag)) * (dims[i] / 2)
                 for i, flag in enumerate(centered))


def span(start, end):
    """Two world points determine both direction and positive length."""
    delta = [b - a for a, b in zip(start, end, strict=True)]
    length = math.hypot(*delta)
    if not math.isfinite(length) or length <= 0:
        raise ValueError("Start and end must define a finite, nonzero span.")
    return length, [v / length for v in delta]
