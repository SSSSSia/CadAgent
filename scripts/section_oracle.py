"""Independent material oracle. No plugin imports, graph lookup or model text."""

from __future__ import annotations

import math

TOL = 1e-5


def _near(a, b):
    return math.isclose(a, b, rel_tol=0, abs_tol=TOL)


def _bounds(shape):
    b = shape.optimalBoundingBox(False, False)
    return [[getattr(b, k+suffix) for k in "XYZ"] for suffix in ("Min", "Length")]


def _box(data):
    import FreeCAD as App
    import Part
    return Part.makeBox(*data[1], App.Vector(*data[0]))


def _same(candidate, expected):
    for a, b in ((candidate, expected), (expected, candidate)):
        delta = a.cut(b)
        if delta.isNull() or not delta.isValid():
            raise ValueError("unreliable difference")
        if delta.Solids or abs(delta.Volume) > 1e-6:
            return False
    return True


def _reference(stock, tools):
    import Part
    result = _box(stock)
    if isinstance(tools, dict):
        return result.cut(Part.makeCylinder(tools["radius"], stock[1][2]))
    for tool in tools:
        result = result.cut(_box(tool))
    return result


def _free(shape, pair):
    """Infer the open design's free dimensions. Check the full missing volumes independently."""
    stock = _bounds(shape)
    lo, size = stock
    missing = _box(stock).cut(shape)
    if not missing.isValid() or len(missing.Solids) != (2 if pair else 1):
        return None
    tools = []
    for solid in missing.Solids:
        data = _bounds(solid)
        p, span = data
        if not _same(solid, _box(data)) or min(span) <= TOL:
            return None
        if not _near(p[2] + span[2], lo[2] + size[2]) or p[2] <= lo[2]+TOL:
            return None
        if pair and (not _near(p[1], lo[1]) or not _near(span[1], size[1])):
            return None
        for i in range(1 if pair else 2):
            if p[i] <= lo[i]+TOL or p[i]+span[i] >= lo[i]+size[i]-TOL:
                return None
        tools.append(data)
    if pair and not _near(tools[0][1][0], tools[1][1][0]):
        return None
    if not _same(shape, _reference(stock, tools)):
        return None
    return stock, tools


def assess(shape, expected):
    """Only fixed geometric criteria and an accepted prior BREP may affect the score."""
    case, turn, before = expected
    test = case["turns"][turn-1][1]
    if shape.isNull() or not shape.isValid() or len(shape.Solids) != 1:
        return ["invalid_or_multiple"]
    shape.check(True)
    if "stock" in case:
        expected_shape = _reference(case["stock"], test)
    elif turn == 1:
        return [] if _free(shape, test == "open_pair") else ["relation"]
    else:
        if before is None:
            return ["missing_prior"]
        stock, tools = _free(before, test == "half_width")
        for p, span in tools:
            if test == "half_width":
                p[0] += span[0]/4
                span[0] /= 2
            elif test == "double_floor":
                offset = p[2]-stock[0][2]
                if span[2] <= offset + TOL:
                    return ["infeasible_prior"]
                p[2] += offset
                span[2] -= offset
            else:
                raise ValueError("unknown scoring rule")
        expected_shape = _reference(stock, tools)
    return [] if _same(shape, expected_shape) else ["material"]
