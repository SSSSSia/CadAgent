"""Optional evidence of later material inside a previously removed volume.

This is not a design constraint. Refill may be intentional. A positive
observation needs an unambiguous actual material path and checked B-reps.
"""
from __future__ import annotations

import math

from core.feature_plan import compile_plan, decode
from core.local_changes import _volume


def _route(nodes, name):
    """Map one direct cut to the output frame, ignoring non-material links."""
    live = {nodes[-1]["id"]}
    parents = {}
    for node in reversed(nodes):
        if node["id"] in live:
            for key in ("input", "left", "right"):
                if key in node:
                    live.add(node[key])
                    parents.setdefault(node[key], []).append((key, node))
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
        elif node["op"] == "union":
            joined = True
        elif node["op"] != "intersect" and not (node["op"] == "cut" and role == "left"):
            return
        key = node["id"]
    if joined:
        return cut, offset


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
              if field == "at" and checks[i]["kind"] in ("void", "sealed_void", "opening", "sections")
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
