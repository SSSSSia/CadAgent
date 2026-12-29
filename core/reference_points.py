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


def _removed_point(space, material, bores):
    """Pick a strict interior point in one connected removal, in the original frame.

    External air alone is not a witness for the requested cavity. Require
    a positive volume from the original stock, not a free spot near the exit.
    """
    from core.local_changes import _volume

    base, *rest = material["regions"]
    if bores or not rest or any(r.get("operation") != "cut" for r in rest):
        raise ValueError("No unique cut-only stock")
    stock = material_reference({"kind": "material", "regions": [base]}, [])
    removed = stock.cut(space.shape)
    if not math.isclose(_volume(removed) + _volume(space.shape), _volume(stock),
                        rel_tol=1e-9, abs_tol=1e-6):
        raise ValueError("Uncertain removed material")
    region, = removed.Solids
    occupied = _Spatial(region)
    margin = max(.001, 20 * max(space.tol, occupied.tol))
    for p in _samples(region):
        if occupied._ball(p, margin, True)[0] and space._ball(p, margin, False)[0]:
            return p
    raise ValueError("No independent interior witness")


def measure_relation(shape, relation, specs):
    """Check one literal requirement separately from total material equivalence."""
    material, = [r for r in specs if r["kind"] == "material"]
    bores = [r for r in specs if r["kind"] == "bore_group"]
    original = _Spatial(material_reference(material, bores))
    if relation in ("open_void", "sealed_void"):
        probe = dict(kind=relation, at=_removed_point(original, material, bores))
    elif relation == "connected":
        probe = _select(original, relation)
    else:
        raise ValueError("Unsupported relationship")
    if original.measure(probe)["status"] != "pass":
        return dict(status="fail", measured="给定的几何定义与所要求的空间关系冲突")
    live = _Spatial(shape)
    reading = live.measure(probe)
    status = reading["status"]
    if relation == "connected":
        if len(live.solids) != 1:
            status = "fail"
        text = f"两点位于同一实体，实测 {len(live.solids)} 个实体" if status == "pass" else "无法证实整体连接"
    else:
        sealed = reading["measured"].get("sealed")
        result = "与外界隔绝" if sealed is True else "与外界连通" if sealed is False else "无法定位空区"
        text = f"参考点 ({', '.join(f'{x:.8g}' for x in probe['at'])}) mm，{result}"
    return dict(status=status, measured=text, probe=probe)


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
