"""Solve one signed end of a single, already declared prismatic tool.

No geometry here. The caller must independently prove both the swept profile
and the intended removed material before using the revised graph.
"""
from __future__ import annotations

import json
import math

from core.coordinates import AXES, BOX_ANCHORS, PLANE_NORMAL
from core.feature_bindings import _scalars, bindings
from core.feature_dimensions import parent_edges
from core.feature_plan import FeatureError, compile_plan
from core.feature_repair import repair_plan
from core.spatial_checks import EPS
from core.spatial_repair import check_patch, outside_drivers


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
    return _adjust(plan, name, axis, gap, slide=False)


def slide_tool(plan, name, axis, gap):
    return _adjust(plan, name, axis, gap, slide=True)


def _adjust(plan, name, axis, gap, *, slide):
    """One solution, no new field, no shared outside drivers or parameter unlinking."""
    if not math.isfinite(gap) or gap <= EPS or axis not in ("+X", "-X", "+Y", "-Y", "+Z", "-Z"):
        return None
    nodes = {n["id"]: n for n in compile_plan(plan)}
    out = nodes[plan["output"]]
    if (out["op"] != "cut" or out["right"] != name or
            sum(parent == name for n in nodes.values() for _, parent in parent_edges(n)) != 1):
        return None
    raw = next(n for n in plan["nodes"] if n["id"] == name)
    if slide and raw["op"] in ("box", "cylinder", "extrude"):
        i = "XYZ".index(axis[1])
        origins = ("start", "end") if "start" in raw else ("origin",)
        changes = {f"{key}[{i}]": gap if axis[0] == "+" else -gap for key in origins}
    else:
        changes = _increments(raw, nodes[name], axis, gap)
    if not changes:
        return None
    fields = {r["path"]: r for r in bindings(plan) if r["node"] == name}
    factors = {path: terms for path, terms, _ in _scalars(raw)}
    fixed = outside_drivers(plan, (name,)) | {
        key for path, terms in factors.items() if path not in changes for key in terms
    }
    edits, params, events = [], {}, []
    for path, increment in changes.items():
        field = fields.get(path)
        if field is None:
            return None  # do not invent an implicit origin
        before = field["value"]
        value = before + increment
        event = dict(node=name, path=path, before=before, after=value)
        # Upstream dimensions and other-branch parameters are constants.
        # A single local driver may move both the origin and the span. Its
        # implied value must agree at every affected input.
        free = {k: v for k, v in factors[path].items() if k not in fixed and not k.startswith("@")}
        if field["driver"] in fixed:
            raise FeatureError("shared_driver", "This parameter also drives other inputs.", "changes")
        if len(free) == 1:
            (key, slope), = free.items()
            desired = plan["params"][key] + increment / slope
            if not math.isfinite(desired) or (key in params and not math.isclose(
                    params[key], desired, rel_tol=0, abs_tol=1e-9)):
                return None
            params[key] = desired
            event["driver"] = key
        elif not factors[path] and field["coefficient"] == 0 and "formula" not in field:
            edits.append(dict(node=name, path=path, value=value))
        else:
            return None
        events.append(event)
    revised = repair_plan(json.dumps(plan, allow_nan=False), dict(edits=edits, params=params))
    check_patch(plan, revised, (name,))
    for row in bindings(revised):
        if row["node"] == name:
            path = row["path"]
            target = fields[path]["value"] + changes.get(path, 0)
            if not math.isclose(row["value"], target, rel_tol=0, abs_tol=1e-9):
                return None
    return revised, events
