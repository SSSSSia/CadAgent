"""Validate a single simple polygon in local workplane coordinates."""
from __future__ import annotations

import math

_MAX_VERTICES = 128


def _point(value):
    if (not isinstance(value, (list, tuple)) or len(value) != 2
            or any(type(x) not in (float, int) for x in value)):
        raise ValueError("Each profile point must contain two numeric coordinates.")
    try:
        point = [float(x) for x in value]
    except OverflowError:
        raise ValueError("Profile coordinates must be finite.") from None
    if not all(map(math.isfinite, point)):
        raise ValueError("Profile coordinates must be finite.")
    return point


def _integer_points(points):
    # Float denominators are powers of two. A common scale makes orientation
    # and area exact even for small features far from the workplane origin.
    ratios = [(x.as_integer_ratio(), y.as_integer_ratio()) for x, y in points]
    scale = max(d for pair in ratios for _, d in pair)
    return [(x * (scale // dx), y * (scale // dy)) for (x, dx), (y, dy) in ratios]


def _turn(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _intersect(a, b, c, d):
    # Closed intervals catch touches and collinear overlaps, including when
    # a vertex lands exactly on the interior of a non-adjacent edge.
    for axis in (0, 1):
        if (max(a[axis], b[axis]) < min(c[axis], d[axis])
                or max(c[axis], d[axis]) < min(a[axis], b[axis])):
            return False
    return (_turn(a, b, c) * _turn(a, b, d) <= 0
            and _turn(c, d, a) * _turn(c, d, b) <= 0)


def validate_profile(points) -> list[list[float]]:
    """Return an open vertex list in the input winding, with implicit closure."""
    if not isinstance(points, (list, tuple)) or not 3 <= len(points) <= _MAX_VERTICES + 1:
        raise ValueError("A profile needs 3 to 128 vertices and an optional closing point.")
    result = [_point(p) for p in points]
    if result[-1] == result[0]:
        result.pop()
    n = len(result)
    if not 3 <= n <= _MAX_VERTICES or len(set(map(tuple, result))) != n:
        raise ValueError("A profile needs 3 to 128 distinct vertices without repetitions.")

    vertices = _integer_points(result)
    edges = list(zip(vertices, vertices[1:] + vertices[:1]))
    for i, (a, b) in enumerate(edges):
        prev = vertices[i - 1]
        # Neighbours may continue in a straight line, but cannot double back.
        if _turn(prev, a, b) == 0 and any(
            (a[k] - prev[k]) * (b[k] - a[k]) < 0 for k in (0, 1)
        ):
            raise ValueError("Adjacent profile edges overlap.")
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            if _intersect(a, b, *edges[j]):
                raise ValueError("Non-adjacent profile edges intersect or touch.")
    if sum(a[0] * b[1] - b[0] * a[1] for a, b in edges) == 0:
        raise ValueError("Profile area must be nonzero.")
    return result
