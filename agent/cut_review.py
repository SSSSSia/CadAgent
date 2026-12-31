"""Measure later intrusion into removed material along actual solid paths.

Ordinary cuts yield optional observations. A cut marked keep_clear must
survive a checked comparison both privately and after document recompute.
"""
from __future__ import annotations

import math

from core.feature_plan import PATTERN_OPS, FeatureError, compile_plan, decode
from core.local_changes import _volume


def _parents(nodes):
    """Trace only material dependencies from the output."""
    live = {nodes[-1]["id"]}
    parents = {}
    for node in reversed(nodes):
        if node["id"] in live:
            for key in ("input", "left", "right"):
                if key in node:
                    live.add(node[key])
                    parents.setdefault(node[key], []).append((key, node))
    return parents


def _route(nodes, name):
    """Map one direct cut to the output frame for optional observations."""
    parents = _parents(nodes)
    cuts = [(key, node) for key, node in parents.get(name, ()) if node["op"] == "cut" and key == "right"]
    if len(cuts) != 1:
        return
    _, cut = cuts[0]
    key = cut["id"]
    offset = [0.0]*3
    joined = False
    while key != nodes[-1]["id"]:
        if len(parents.get(key, ())) != 1:
            return
        role, node = parents[key][0]
        if node["op"] == "translate":
            offset = [a+b for a, b in zip(offset, node["offset"])]
        elif node["op"] in ("union", "add_arch"):
            joined = True
        elif node["op"] != "intersect" and not (node["op"] == "cut" and role == "left"):
            return
        key = node["id"]
    if joined:
        return cut, offset


def _unknown(key):
    return FeatureError("unverified_clearance", "Cannot verify the protected volume. "
                        "Keep a unique material path to the output and check solid validity.",
                        f"{key}.keep_clear", node=key, operation="cut")


def _placed_regions(nodes, parents, shapes, cut):
    """Transport the actual removed solids, never the full cutter or its bounds."""
    key = cut["id"]
    before, after = shapes[cut["left"]], shapes[key]
    if max(len(s.Faces) for s in (before, after)) > 512:
        raise ValueError
    removed = before.cut(after)
    volume = _volume(removed)
    if volume <= 1e-6 or not math.isclose(volume + _volume(after), _volume(before),
                                         abs_tol=1e-6, rel_tol=1e-9):
        raise ValueError
    # A second construction from the tool guards against an incomplete difference.
    clipped = before.common(shapes[cut["right"]])
    if (not math.isclose(_volume(clipped), volume, abs_tol=1e-6, rel_tol=1e-9)
            or _volume(removed.cut(clipped), allow_empty=True)
            or _volume(clipped.cut(removed), allow_empty=True)):
        raise ValueError
    return _transport(nodes, parents, shapes, key, removed)


def _transport(nodes, parents, shapes, key, shape):
    """Same rigid placement for actual removals and for driver localization."""
    regions = [shape]
    while key != nodes[-1]["id"]:
        (role, node), = parents[key]
        op = node["op"]
        if op in PATTERN_OPS or op in ("attach", "translate", "rotate"):
            # Read the rigid movement from the evaluated B-rep, including
            # non-identity input locations and turns about off-origin pivots.
            moved = shapes[node["id"]]
            targets = moved.childShapes() if op in PATTERN_OPS else (moved,)
            if len(targets) != node.get("count", 1) or len(targets)*len(regions) > 32:
                raise ValueError
            copies = []
            for target in targets:
                delta = target.Placement.multiply(shapes[key].Placement.inverse())
                for region in regions:
                    copy = region.copy()
                    copy.Placement = delta.multiply(region.Placement)
                    copies.append(copy)
            regions = copies
        elif op not in ("union", "intersect", "add_arch") and not (op == "cut" and role == "left"):
            raise ValueError
        key = node["id"]
    return regions


def section_observations(model, shape):
    """Informational, never an acceptance rule.

    Transport actual missing material into the output frame. Subtract final
    material again so a later union cannot be described as an open region.
    Split a pattern cutter into its actual disjoint instances when possible.
    """
    from core.section_checks import bounds, length, rectangle

    if not model:
        return []
    try:
        nodes = compile_plan(decode(model.record))
        cuts = [n for n in nodes if n["op"] == "cut"]
        parents = _parents(nodes)
        if not 1 <= len(cuts) <= 8 or len(shape.Faces) > 512:
            return []
    except Exception:
        return []
    rows = []
    for cut in cuts:
        try:
            tool = model.shapes[cut["right"]]
            if len(tool.Solids) > 32 or len(tool.Faces) > 192:
                continue
            for solid in tool.Solids:
                rectangle(solid)
            groups = _placed_regions(nodes, parents, model.shapes, cut)
            if len(rows)+sum(len(g.Solids) for g in groups) > 32:
                return []
            readings = []
            for group in groups:
                if len(tool.Solids) != len(group.Solids):
                    raise ValueError
                for solid in sorted(group.Solids, key=bounds):
                    rectangle(solid)
                    left = solid.cut(shape)
                    if (len(left.Solids) != 1 or not math.isclose(
                            _volume(left) + _volume(solid.common(shape), allow_empty=True),
                            solid.Volume, abs_tol=1e-6, rel_tol=1e-9)):
                        raise ValueError
                    spans = rectangle(left.Solids[0])
                    readings.append(dict(source=cut["id"], instance=len(readings)+1,
                                         min_mm=[lo for lo, _ in spans], max_mm=[hi for _, hi in spans],
                                         size_mm=[length(s) for s in spans]))
            rows.extend(readings)
        except Exception:
            continue  # Discard the entire uncertain group, never a partial array.
    return rows


def protected_regions(nodes, shapes):
    cuts = [n for n in nodes if n.get("keep_clear")]
    if not cuts:
        return ()
    if len(cuts) > 8:
        raise FeatureError("limit", "Protect at most eight cuts per graph.")
    parents = _parents(nodes)
    result = []
    for cut in cuts:
        key = cut["id"]
        try:
            regions = _placed_regions(nodes, parents, shapes, cut)
        except Exception as exc:
            raise _unknown(key) from exc
        if len(result) + len(regions) > 32:
            raise FeatureError("limit", "Protect at most 32 placed cut regions.")
        result.extend((key, i, region) for i, region in enumerate(regions, 1))
    return tuple(result)


def verify_clearances(regions, shape):
    """Return per-instance evidence only when all protected differences agree."""
    rows = []
    for key, index, region in regions:
        try:
            if not rows:
                _volume(shape)
            volume = _volume(region)
            inside = _volume(region.common(shape), allow_empty=True)
            outside = _volume(region.cut(shape), allow_empty=True)
            if not math.isclose(inside + outside, volume, abs_tol=1e-6, rel_tol=1e-9) or 0 < inside <= 1e-6:
                raise ValueError
        except Exception as exc:
            raise _unknown(key) from exc
        reading = dict(source=key, instance=index, removed_mm3=volume, refilled_mm3=inside)
        if inside:
            issue = FeatureError("clearance_refilled",
                                 f"Protected cut {key} instance {index} contains {inside:.9g} mm3 of later material "
                                 f"within {volume:.9g} mm3 removed. Keep the cut and fix later features.",
                                 f"{key}.keep_clear", node=key, operation="cut")
            issue.diagnostic["clearance"] = reading
            raise issue
        rows.append(reading)
    return rows


def _measure(model, shape, route, at):
    from FreeCAD import Vector

    cut, offset = route
    before, after = model.shapes[cut["left"]], model.shapes[cut["id"]]
    if max(len(s.Faces) for s in (before, after, shape)) > 256:
        return
    removed = before.cut(after)
    volume = _volume(removed)
    if not math.isclose(volume + after.Volume, before.Volume, abs_tol=1e-6, rel_tol=1e-9):
        return
    removed.translate(Vector(*offset))
    if not any(s.isInside(Vector(*at), 1e-6, False) for s in removed.Solids):
        return
    inside = _volume(removed.common(shape), allow_empty=True)
    if not 1e-6 < inside <= volume + 1e-6:
        return
    outside = _volume(removed.cut(shape), allow_empty=True)
    if math.isclose(inside + outside, volume, abs_tol=1e-6, rel_tol=1e-9):
        return dict(removed_mm3=volume, refilled_mm3=inside)


def refilled_regions(model, shape, brief):
    """Report confirmed overlaps only. No inference from missing or failed observations."""
    if not model or not brief.witnesses:
        return []
    checks = brief.data["checks"]
    points = {source: checks[i]["at"] for i, field, source in brief.witnesses
              if field == "at" and checks[i]["kind"] in ("void", "sealed_void", "open_void", "opening", "sections", "clear_path")
              and source.startswith("@") and source[1:].isidentifier()}
    if not points:
        return []
    rows = []
    nodes = compile_plan(decode(model.record))
    # Bound optional solid Booleans independently from mandatory measurements.
    for source, point in list(points.items())[:3]:
        route = _route(nodes, source[1:])
        if route:
            try:
                reading = _measure(model, shape, route, point)
            except Exception:
                continue
            if reading:
                rows.append(dict(source=source, **reading))
    return rows
