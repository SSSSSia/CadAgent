"""Invert a measured straight bore into candidate scalar parameter edits.

No document or kernel access. The caller still rebuilds privately, checks the
actual material change, and requires a unique independently verified candidate.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import math

from core.coordinates import AXES
from core.feature_bindings import bindings, solve_binding
from core.feature_plan import MAX_PATTERN_INSTANCES, PATTERN_OPS, compile_plan

_MM = 1e-6


def _close(a, b):
    return math.isclose(a, b, rel_tol=0, abs_tol=_MM)


def _number(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("Invalid measurement")
    return value


@dataclass(frozen=True)
class _Bore:
    axis: int
    center: tuple
    radius: float
    low: float
    high: float
    inward: int  # +1 opens at the lower bound, -1 at the upper bound, 0 through.


def _measured(hole, bounds):
    axis = tuple("XYZ").index(hole["axis"])
    center = tuple(map(_number, hole["center"]))
    depth, radius = _number(hole["depth"]), _number(hole["radius"])
    (r, length), = hole["steps"]  # Stepped holes need a separate selector.
    if (len(center) != 3 or min(radius, depth) <= _MM or not _close(radius, _number(r))
            or not _close(depth, _number(length)) or type(hole["through"]) is not bool):
        raise ValueError("Unresolved bore profile")
    if any(i != axis and (center[i] - radius < lo - _MM or center[i] + radius > hi + _MM)
           for i, (lo, hi) in enumerate(bounds)):
        raise ValueError("Outside stock")
    lo, hi = bounds[axis]
    low, high = center[axis] - depth / 2, center[axis] + depth / 2
    at_low, at_high = _close(low, lo), _close(high, hi)
    if (low < lo - _MM or high > hi + _MM or not (at_low or at_high)
            or hole["through"] != (at_low and at_high)):
        raise ValueError("Cannot establish the opening from the measured bounds")
    return _Bore(axis, center, radius, low, high, int(at_low) - int(at_high))


def _targets(snapshot, change):
    if (change.get("kind") != "bore_group"
            or change.keys() - {"kind", "diameter", "depth", "axis", "count", "through", "positions", "centered"}
            or snapshot.get("unsupported") != [] or snapshot.get("solid_count") != 1
            or snapshot["hole_count"] != len(snapshot["holes"])):
        return []
    field, = change.keys() & {"diameter", "depth"}
    bounds = [tuple(map(_number, snapshot["bounds"][a])) for a in "XYZ"]
    if any(lo >= hi for lo, hi in bounds) or _number(change[field]) <= _MM:
        return []
    holes = [_measured(h, bounds) for h in snapshot["holes"]]
    if "through" in change:
        holes = [h for h in holes if (h.inward == 0) is change["through"]]
    if "axis" in change:
        holes = [h for h in holes if "XYZ"[h.axis] == change["axis"]]
    if "centered" in change:
        if change["centered"] is not True or "positions" in change:
            return []
        holes = [h for h in holes if all(
            i == h.axis or _close(h.center[i], (lo + hi)/2) for i, (lo, hi) in enumerate(bounds)
        )]
    if "positions" in change:
        axes = set("XYZ") - {change["axis"]}
        selected = []
        for position in change["positions"]:
            if set(position) != axes:
                return []
            match, = [h for h in holes if all(
                _close(h.center["XYZ".index(a)], _number(position[a])) for a in axes
            )]
            if match in selected:
                return []
            selected.append(match)
        holes = selected
    count = change.get("count", len(change["positions"]) if "positions" in change else 1)
    if type(count) is not int or not 1 <= count <= 64 or len(holes) != count:
        return []
    first = holes[0]
    if any(h.axis != first.axis or h.inward != first.inward or not _close(h.radius, first.radius)
           for h in holes):
        return []
    if field == "depth":
        lo, hi = bounds[first.axis]
        if count != 1 or not first.inward or change[field] >= hi - lo - _MM:
            return []
        if _close(change[field], first.high - first.low):
            return []
    elif _close(change[field], 2 * first.radius):
        return []
    return holes


@dataclass(frozen=True)
class _Tool:
    node: str
    axis: int
    start: tuple
    end: float
    radius: float

    def shifted(self, delta):
        return replace(self, start=tuple(x + d for x, d in zip(self.start, delta)),
                       end=self.end + delta[self.axis])

    def matches(self, bore):
        if self.axis != bore.axis or not _close(self.radius, bore.radius):
            return False
        if any(i != self.axis and not _close(x, bore.center[i]) for i, x in enumerate(self.start)):
            return False
        lo, hi = sorted((self.start[self.axis], self.end))
        if lo > bore.low + _MM or hi < bore.high - _MM:
            return False
        return ((bore.inward != 1 or _close(hi, bore.high))
                and (bore.inward != -1 or _close(lo, bore.low)))


def _pattern(node, seed):
    count = node["count"]
    if node["op"] == "linear_pattern":
        return [seed.shifted([i * d for d in node["step"]]) for i in range(count)]
    k = seed.axis
    sign = AXES[node["axis"]][k]
    if not sign:
        raise ValueError("Rotated cutter axis")
    u, v = (k + 1) % 3, (k + 2) % 3
    pivot = node["origin"]
    x, y = seed.start[u] - pivot[u], seed.start[v] - pivot[v]
    step = sign * math.radians(node["angle"]) / (count if abs(node["angle"]) == 360 else count - 1)
    result = []
    for i in range(count):
        c, s = math.cos(i * step), math.sin(i * step)
        start = list(seed.start)
        start[u], start[v] = pivot[u] + x*c - y*s, pivot[v] + x*s + y*c
        result.append(replace(seed, start=tuple(start)))
    return result


def _instances(nodes, name):
    node = nodes[name]
    if node["op"] == "translate":
        return [t.shifted(node["offset"]) for t in _instances(nodes, node["input"])]
    if node["op"] in PATTERN_OPS:
        seed, = _instances(nodes, node["input"])
        return _pattern(node, seed)
    if node["op"] != "cylinder":
        raise ValueError("Not a simple cylinder tool")
    direction = node["direction"] if "direction" in node else AXES[node["axis"]]
    k, = [i for i, value in enumerate(direction) if value]
    start = tuple(node["origin"])
    return [_Tool(name, k, start, start[k] + direction[k] * node["height"], node["radius"])]


def _cutters(nodes, output):
    """Follow the stock branch and transform only subtractive operands."""
    tools, shift = [], (0, 0, 0)
    item = nodes[output]
    while item["op"] in ("cut", "translate"):
        if item["op"] == "translate":
            shift = tuple(x + d for x, d in zip(shift, item["offset"]))
            item = nodes[item["input"]]
        else:
            tools.extend(t.shifted(shift) for t in _instances(nodes, item["right"]))
            if len(tools) > MAX_PATTERN_INSTANCES:
                raise ValueError("Too many instances")
            item = nodes[item["left"]]
    if item["op"] not in ("box", "extrude", "revolve", "cylinder") or any(t.node == item["id"] for t in tools):
        raise ValueError("Unsupported or shared stock")
    return tools


def _depth_patches(plan, fields, tool, bore, depth):
    """Move the measured floor. The opposite endpoint can overrun the opening."""
    k = tool.axis
    declared = next(n for n in plan["nodes"] if n["id"] == tool.node)
    direction = 1 if tool.end > tool.start[k] else -1
    floor_at_end = direction == bore.inward
    if "start" in declared:
        endpoint = "end" if floor_at_end else "start"
        weights = {f"{endpoint}[{k}]": 1}
    else:
        anchor = 0.5 if declared.get("anchor") == "center" else 0
        weights = {f"origin[{k}]": 1, "height": direction * (int(floor_at_end) - anchor)}
    # Center and length may share the same driver. Differentiate their
    # combined axial endpoint before inverting one scalar binding.
    rates, representative = {}, {}
    for path, weight in weights.items():
        row = fields.get((tool.node, path))
        if not row or not weight:
            continue
        if row["coefficient"] is None:
            terms = row.get("formula", {}).get("terms")
            if terms and all(k.startswith("@") for k in terms):
                # The entry plane can follow upstream stock dimensions. It
                # contributes no candidate driver of its own. _valid_patch
                # re-resolves the entire graph and rejects any upstream change.
                continue
            return
        if driver := row["driver"]:
            rates[driver] = rates.get(driver, 0) + weight * row["coefficient"]
            representative[driver] = row
    delta = bore.inward * (depth - (bore.high - bore.low))
    for driver, rate in rates.items():
        if rate:
            row = representative[driver]
            value = row["value"] + row["coefficient"] * delta / rate
            try:
                yield solve_binding(plan, tool.node, row["path"], value)
            except ValueError:
                continue


def _valid_patch(plan, nodes, changes, wanted, field):
    """Re-resolve every field, including shared drivers on unrelated nodes."""
    updated = {**plan, "params": {**plan["params"], **changes}}
    after = {n["id"]: n for n in compile_plan(updated)}
    tools = _cutters(after, plan["output"])
    selected = {tools[i].node: wanted[i].axis for i in wanted}
    for name, node in nodes.items():
        if name not in selected:
            if after[name] != node:
                return False
        elif field == "diameter":
            if after[name] != dict(node, radius=after[name]["radius"]):
                return False
        else:
            # Measurement tolerance is only for matching the old feature.
            # A depth driver may never move the axis, even by a tiny amount.
            if (after[name].get("direction") != node.get("direction")
                    or after[name]["radius"] != node["radius"]
                    or any(after[name]["origin"][i] != x for i, x in enumerate(node["origin"])
                           if i != selected[name])):
                return False
    return all(tool.matches(wanted[i]) if i in wanted else tool.node not in selected
               for i, tool in enumerate(tools))


def bore_candidates(plan, snapshot, change) -> list[dict]:
    """Return distinct changes patches, never guesses based on parameter names."""
    if not all(isinstance(item, dict) for item in (plan, snapshot, change)):
        return []
    try:
        holes = _targets(snapshot, change)
        if not holes:
            return []
        nodes = {n["id"]: n for n in compile_plan(plan)}
        tools = _cutters(nodes, plan["output"])
        selected = {}
        for hole in holes:
            index, = [i for i, tool in enumerate(tools) if tool.matches(hole)]
            selected[index] = hole
        if len(selected) != len(holes):
            return []
        if "diameter" in change:
            radius = change["diameter"] / 2
            wanted = {i: replace(h, radius=radius) for i, h in selected.items()}
            patch = {}
            for name in dict.fromkeys(tools[i].node for i in selected):
                one = solve_binding(plan, name, "radius", radius)
                if any(k in patch and patch[k] != v for k, v in one.items()):
                    return []
                patch.update(one)
            proposals = [patch]
        else:
            fields = {(r["node"], r["path"]): r for r in bindings(plan) if r["op"] == "cylinder"}
            (index, hole), = selected.items()
            depth = change["depth"]
            target = (replace(hole, high=hole.low + depth) if hole.inward == 1
                      else replace(hole, low=hole.high - depth))
            wanted = {index: target}
            proposals = _depth_patches(plan, fields, tools[index], hole, depth)
        field = "diameter" if "diameter" in change else "depth"
        return [patch for patch in proposals if _valid_patch(plan, nodes, patch, wanted, field)]
    except (KeyError, TypeError, ValueError, ArithmeticError, IndexError):
        return []
