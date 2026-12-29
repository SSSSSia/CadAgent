"""Select checks from independent user geometry before any generated plan exists."""
from __future__ import annotations

import itertools
import math

from core.design_intent import MAX_CHECKS
from core.material_checks import material_reference
from core.spatial_checks import _Spatial, _bounds


def _samples(part):
    # Try the mass center, then a bounded interior grid. A midpoint of
    # either a nonconvex face or an entire solid may itself be in air.
    yield [round(x, 9) for x in part.CenterOfMass]
    low, high = _bounds(part)
    for weights in itertools.product((.5, .2, .8), repeat=3):
        yield [round(a + w*(b-a), 9) for a, b, w in zip(low, high, weights)]


def _select(space, kind):
    margin = max(.001, 20*space.tol)
    if kind == "sealed_void":
        cavity, = [s for s in space.air_components() if space.bounded_air(s)]
        for point in _samples(cavity):
            if space._ball(point, margin, False)[0] and space._sealed(point):
                return dict(kind=kind, at=point)
    elif kind == "connected":
        body, = space.solids
        points = [p for p in _samples(body) if space._ball(p, margin, True)[0]]
        a, b = max(itertools.combinations(points, 2), key=lambda pair: math.dist(*pair))
        if math.dist(a, b) > 2*margin:
            return dict(kind=kind, at=a, to=b)
    raise ValueError("No unique, well-separated interior evidence")


def reference_points(rows, required):
    """All-or-nothing. Missing information falls back to ordinary declarations.

    Never inspect a candidate, model extraction, saved hypothesis or an
    unverified previous turn to choose a convenient passing location.
    """
    if (not 0 < len(required) <= MAX_CHECKS
            or any(s.get("kind") not in ("sealed_void", "connected") for s in required)
            or any(r.get("inherited") or r.get("kind") not in ("material", "solid_count") for r in rows)):
        return []
    try:
        material, = (r for r in rows if r["kind"] == "material")
        space = _Spatial(material_reference(material, []))
        if (len(space.shape.Faces) > 256 or any(
                r.get("kind") == "solid_count" and r.get("value") != len(space.solids) for r in rows)):
            return []
        specs = [_select(space, spec["kind"]) for spec in required]
        return specs if all(space.measure(s)["status"] == "pass" for s in specs) else []
    except Exception:
        return []  # No inferred requirement on unavailable or ambiguous evidence.
