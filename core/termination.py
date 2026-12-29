"""Solve one signed end of a single, already declared prismatic tool.

No geometry here. The caller must independently prove both the swept profile
and the intended removed material before using the revised graph.
"""
from __future__ import annotations

import json
import math

from core.coordinates import AXES, BOX_ANCHORS, PLANE_NORMAL
from core.feature_bindings import bindings, solve_binding
from core.feature_dimensions import parent_edges
from core.feature_plan import compile_plan
from core.feature_repair import repair_plan
from core.spatial_checks import EPS
from core.spatial_repair import check_patch


def _increments(raw, node, axis, gap):
    """Move a single endpoint, keeping the opposite end fixed in world space."""
    i = "XYZ".index(axis[1])
    sign = 1 if axis[0] == "+" else -1
    delta = gap * sign
    origin = f"origin[{i}]"
    if node["op"] == "box":
        centered = BOX_ANCHORS[raw.get("anchor", "min")][i]
        shift = delta / 2 if centered else min(delta, 0)
        changes = {f"size[{i}]": gap}
    elif node["op"] == "cylinder":
        if "direction" in node:
            if abs(node["direction"][i]) != 1 or any(
                    d for j, d in enumerate(node["direction"]) if j != i):
                return {}
            field = "end" if node["direction"][i] == sign else "start"
            return {f"{field}[{i}]": delta}
        direction = AXES[node["axis"]][i]
        if not direction:
            return {}
        shift = delta / 2 if raw.get("anchor") == "center" else delta if direction != sign else 0
        changes = {"height": gap}
    elif node["op"] == "extrude":
        normal = PLANE_NORMAL[node["plane"]][i]
        if not normal:
            return {}
        shift = delta if node["distance"] * normal * sign < 0 else 0
        changes = {"distance": math.copysign(gap, node["distance"])}
    else:
        return {}
    if shift:
        changes[origin] = shift
    return changes


def extend_endpoint(plan, name, axis, gap):
    """One solution, no new field, no shared drivers, no parameter unlinking."""
    if not math.isfinite(gap) or gap <= EPS or axis not in ("+X", "-X", "+Y", "-Y", "+Z", "-Z"):
        return None
    nodes = {n["id"]: n for n in compile_plan(plan)}
    out = nodes[plan["output"]]
    if (out["op"] != "cut" or out["right"] != name or
            sum(parent == name for n in nodes.values() for _, parent in parent_edges(n)) != 1):
        return None
    raw = next(n for n in plan["nodes"] if n["id"] == name)
    changes = _increments(raw, nodes[name], axis, gap)
    if not changes:
        return None
    fields = {r["path"]: r for r in bindings(plan) if r["node"] == name}
    edits, params, events = [], {}, []
    for path, increment in changes.items():
        field = fields.get(path)
        if field is None:
            return None  # do not invent an implicit origin
        before = field["value"]
        value = before + increment
        event = dict(node=name, path=path, before=before, after=value)
        if field["driver"]:
            params.update(solve_binding(plan, name, path, value, isolated=True))
            event["driver"] = field["driver"]
        elif field["coefficient"] == 0 and "formula" not in field:
            edits.append(dict(node=name, path=path, value=value))
        else:
            return None
        events.append(event)
    revised = repair_plan(json.dumps(plan, allow_nan=False), dict(edits=edits, params=params))
    check_patch(plan, revised, (name,))
    return revised, events
