"""Conservative world-space checks on a compiled plan, before constructing any BREP.

An envelope encloses every possible point of a shape. Only extrema marked
tight are guaranteed to be attained. A successful check proves no feature:
the real output still has to pass the independent kernel measurements.
"""
from __future__ import annotations

import itertools
import math
from dataclasses import dataclass

from core.coordinates import AXES, rotate_vec, turn
from core.feature_plan import MAX_PATTERN_INSTANCES, PATTERN_OPS, FeatureError

_AXES = "XYZ"
_TOL = 1e-4  # same millimetre threshold as the independent design checks
_EXACT = (True, True, True)
_LOOSE = (False, False, False)


@dataclass(frozen=True)
class Envelope:
    lo: tuple
    hi: tuple
    tight: tuple = _EXACT
    members: tuple = ()

    def shifted(self, delta):
        def move(point):
            return tuple(x + d for x, d in zip(point, delta, strict=True))

        return Envelope(move(self.lo), move(self.hi), self.tight, tuple(m.shifted(delta) for m in self.members))

    def midpoint(self, i):
        return self.lo[i] / 2 + self.hi[i] / 2

    def intervals(self):
        return ", ".join(f"{axis}=[{a:.9g},{b:.9g}]" for axis, a, b in zip(_AXES, self.lo, self.hi))


def _bounds(points, tight=_EXACT):
    spans = list(zip(*points, strict=True))
    return Envelope(tuple(map(min, spans)), tuple(map(max, spans)), tight)


def _union(boxes, *, pattern=False):
    tight = tuple(all(b.tight[i] for b in boxes) for i in range(3))
    hull = _bounds((p for b in boxes for p in (b.lo, b.hi)), tight)
    return Envelope(hull.lo, hull.hi, tight, tuple(boxes) if pattern else ())


def _axis(node):
    direction = node.get("direction") or AXES[node["axis"]]
    return next((i for i in range(3) if abs(direction[i]) == 1 and
                 all(not direction[j] for j in range(3) if j != i)), None)


def _cylinder(node):
    d = node.get("direction") or AXES[node["axis"]]
    start = node["origin"]
    end = [x + v * node["height"] for x, v in zip(start, d)]
    # Radius projected onto each world axis. Avoid 1-d[i]**2 cancellation.
    r = [node["radius"] * math.hypot(d[(i+1) % 3], d[(i+2) % 3]) for i in range(3)]
    return Envelope(tuple(min(a, b) - t for a, b, t in zip(start, end, r)),
                    tuple(max(a, b) + t for a, b, t in zip(start, end, r)))


def _swept(node):
    def vertices():
        if node["op"] == "extrude":
            for u, v in node["profile"]:
                for depth in (0, node["distance"]):
                    yield rotate_vec(u, v, depth, node["plane"])
            return
        # Every component of a rotating polygon reaches its extreme at
        # a vertex and either an endpoint or one of the crossed quadrants.
        angle = node["angle"]
        stops = [0, angle, *(math.copysign(a, angle) for a in (90, 180, 270) if a < abs(angle))]
        for stop in stops:
            c, s = math.cos(math.radians(stop)), math.sin(math.radians(stop))
            for u, v in node["profile"]:
                if node["axis"] == "U":
                    yield rotate_vec(u, v*c, v*s, node["plane"])
                else:
                    yield rotate_vec(u*c, v, -u*s, node["plane"])

    return _bounds(vertices()).shifted(node["origin"])


def _rotated(node, seed, angle):
    k = _AXES.index(node["axis"][-1])
    corners = (turn(p, node["origin"], node["axis"], angle)
               for p in itertools.product(*zip(seed.lo, seed.hi)))
    # A rotated bounding box can have empty corners. Only right-angle
    # permutations preserve guaranteed supports on the other axes.
    tight = [v and (i == k or angle % 90 == 0) for i, v in enumerate(seed.tight)]
    if angle % 180 == 90:
        a, b = (k+1) % 3, (k+2) % 3
        tight[a], tight[b] = tight[b], tight[a]
    if seed.members:
        return _union([_rotated(node, m, angle) for m in seed.members], pattern=True)
    return _bounds(corners, tuple(tight))


def _pattern(node, seed):
    boxes = [seed]
    count = node["count"]
    if node["op"] == "linear_pattern":
        for i in range(1, count):
            boxes.append(seed.shifted([d * i for d in node["step"]]))
    else:
        total = node["angle"]
        step = total / (count if abs(total) == 360 else count - 1)
        for i in range(1, count):
            boxes.append(_rotated(node, seed, step*i))
    return _union(boxes, pattern=True)


def _reject(node, code, message, field=None, *, conflict=""):
    name = node["id"]
    exc = FeatureError(code, "Preflight, before kernel evaluation. " + message,
                       f"{name}.{field}" if field else name, node=name, operation=node["op"])
    exc.diagnostic["stage"] = "preflight"
    if conflict:
        exc.diagnostic["conflict"] = conflict
    raise exc


def _overlap(left, right):
    lo = tuple(map(max, left.lo, right.lo))
    hi = tuple(map(min, left.hi, right.hi))
    return Envelope(lo, hi, _LOOSE)


def _boolean(node, left, right):
    op = node["op"]
    if op == "union":
        return _union((left, right))
    checks = right.members if op == "cut" and right.members else (right,)
    for index, tool in enumerate(checks, 1):
        overlap = _overlap(left, tool)
        # Keep near-contact and tiny intersections for the kernel. Even
        # tangent cylinders can have overlapping bounding boxes.
        gaps = [axis for axis, lo, hi in zip(_AXES, overlap.lo, overlap.hi) if lo - hi > _TOL]
        if gaps:
            which = f" instance {index} of {len(checks)}" if len(checks) > 1 else ""
            why = f"Cut{which} removed no material" if op == "cut" else "No intersection"
            _reject(node, "empty_cut" if op == "cut" else "invalid_solid",
                    f"{why}. Separated along {','.join(gaps)}. {node['left']}: {left.intervals()}. "
                    f"{node['right']}: {tool.intervals()} mm. Check placements, directions and span.", "right")
    if op == "intersect":
        # A tiny negative overlap can arise from roundoff. Never infer any
        # bounds downstream if there is no well-ordered intersection.
        return overlap if all(a < b for a, b in zip(overlap.lo, overlap.hi)) else None
    # A trim may change any extremum it reaches. Interior cuts cannot.
    tight = tuple(t and a + _TOL < c and d < b - _TOL
                  for a, b, c, d, t in zip(left.lo, left.hi, right.lo, right.hi, left.tight))
    return Envelope(left.lo, left.hi, tight)


def limiting_intersections(source, axis, nodes, known):
    """Trace material inputs in the same frame, excluding cutters and reference edges.

    Only report reductions of *planned envelopes*. An actual intersection
    may be much smaller or empty, even when both envelopes overlap.
    """
    i = _AXES.index(axis)
    todo, seen, trims = [source], set(), []
    while todo and len(trims) < 3:
        key = todo.pop()
        if key in seen or not (box := known.get(key)):
            continue
        seen.add(key)
        node = nodes[key]
        op = node["op"]
        if op in ("translate", "attach", "add_arch", "linear_pattern"):
            todo.append(node["input"])
        elif op == "cut":
            todo.append(node["left"])
        elif op in ("union", "intersect"):
            left, right = node["left"], node["right"]
            todo.extend((right, left))
            if op == "intersect":
                span = box.hi[i] - box.lo[i]
                for name in (left, right):
                    before = known.get(name)
                    if before and (length := before.hi[i] - before.lo[i]) > span + _TOL:
                        trims.append(dict(node=key, source=name, before=length, after=span))
    return trims[:3]


def anchor_point(box, at):
    """A declarative world-space anchor, independent of topology and mass."""
    return tuple({"min": box.lo[i], "center": box.midpoint(i), "max": box.hi[i]}[key]
                 for i, key in enumerate(at))


def placement_offset(node, known):
    """Only deterministic translations can position pre-build measurements."""
    if node["op"] == "translate":
        return node["offset"]
    if node["op"] != "attach" or node["reference"]["kind"] != "bounds":
        return None
    ref = node["reference"]
    dest = known[ref["node"]]
    if not dest or not all(dest.tight):
        return None
    source = node.get("source")
    if source and source["kind"] != "bounds":
        return None
    anchor = node.get("anchor")
    if anchor is None:
        seed = known[node["input"]]
        if not seed or not all(seed.tight):
            return None
        anchor = anchor_point(seed, source["at"] if source else ["center"] * 3)
    target = anchor_point(dest, ref["at"])
    return tuple(t + d - a for t, d, a in zip(target, node["offset"], anchor, strict=True))


def _propagate(node, known):
    op = node["op"]
    if op == "box":
        start = tuple(node["origin"])
        return Envelope(start, tuple(a + b for a, b in zip(start, node["size"])))
    if op == "cylinder":
        return _cylinder(node)
    if op == "arc_sweep":
        from core.arc_sweep import Arc
        return Envelope(*Arc.from_node(node).bounds())
    if op in ("extrude", "revolve"):
        return _swept(node)
    if "input" in node:
        seed = known[node["input"]]
        if seed is None:
            return None
        if op == "add_arch":
            from core.arch_feature import Arch
            return _union((seed, Envelope(*Arch.from_node(node).bounds())))
        if op == "rotate":
            return _rotated(node, seed, node["angle"])
        if op in ("translate", "attach"):
            delta = placement_offset(node, known)
            return seed.shifted(delta) if delta is not None else None
        return _pattern(node, seed)
    left, right = known[node["left"]], known[node["right"]]
    if left is not None and right is not None:
        return _boolean(node, left, right)
    if op in ("cut", "intersect"):
        bound = left or (right if op == "intersect" else None)
        if bound:
            return Envelope(bound.lo, bound.hi, _LOOSE)
    return None


def _targets(node, envelope, rows):
    """Only reject values outside a proven interval or disagreeing with exact extrema."""
    for row in rows:
        kind, axis = row["kind"], row.get("axis")
        if kind not in ("extent", "min", "max", "center", "face_span", "end_centers") or axis not in tuple(_AXES):
            continue
        i = _AXES.index(axis)
        lo, hi, tight = envelope.lo[i], envelope.hi[i], envelope.tight[i]
        if kind == "face_span":
            start = row["point"][i]
            values = (("max" if row["distance"] < 0 else "min", start),
                      ("extent", abs(row["distance"])))
        elif kind == "end_centers":
            a, b = sorted(p[i] for p in row["points"])
            values = (("min", a), ("max", b))
        else:
            values = ((kind, row["value"]),)
        for field, expected in values:
            low, high = {"min": (lo, lo if tight else hi), "max": (hi if tight else lo, hi),
                         "extent": (hi - lo if tight else 0, hi - lo),
                         "center": (envelope.midpoint(i),)*2 if tight else (lo, hi)}[field]
            if expected < low - _TOL or expected > high + _TOL:
                _reject(node, "target_mismatch",
                        f"Expected {axis} {field} {expected:.9g} mm. {node['id']} can only give "
                        f"[{low:.9g},{high:.9g}] mm. World envelope {envelope.intervals()}. "
                        "Check size, anchor, origin and signed direction.", conflict="bounds")


def _passage(nodes, known, rows):
    """Disprove a requested axial passage for one isolated straight cutter.

    Prove constant stock depth over the *entire* tool footprint first.
    Never extrapolate the stock AABB to a stepped, hollow or angled section.
    """
    result = nodes[-1]
    if result["op"] != "cut":
        return
    index = {node["id"]: node for node in nodes}
    stock, tool = index[result["left"]], index[result["right"]]
    if stock["op"] not in ("box", "cylinder") or tool["op"] != "cylinder":
        return
    k = _axis(tool)
    if k is None:
        return
    u, v = (k+1) % 3, (k+2) % 3
    a, b = known[stock["id"]], known[tool["id"]]
    if stock["op"] == "box":
        if any(a.lo[j] + _TOL >= b.lo[j] or b.hi[j] >= a.hi[j] - _TOL for j in (u, v)):
            return
    else:
        if _axis(stock) != k:
            return
        gap = math.hypot(*(a.midpoint(j)-b.midpoint(j) for j in (u, v)))
        if gap + tool["radius"] >= stock["radius"] - _TOL:
            return
    depth = min(a.hi[k], b.hi[k]) - max(a.lo[k], b.lo[k])
    if depth <= _TOL:
        return
    axis = _AXES[k]
    low, high = b.lo[k] - a.lo[k], a.hi[k] - b.hi[k]
    for row in rows:
        if row["kind"] != "bore_group" or row.get("axis", axis) != axis or row.get("count", 1) < 1:
            continue
        if (row.get("through") is True and max(low, high) > _TOL or
                row.get("through") is False and max(low, high) < -_TOL or
                "depth" in row and abs(row["depth"] - depth) > _TOL):
            _reject(tool, "target_mismatch", f"Expected {axis} passage {row.get('through', 'unspecified')}, "
                    f"depth {row.get('depth', 'unspecified')}. Stock {stock['id']} "
                    f"{axis}=[{a.lo[k]:.9g},{a.hi[k]:.9g}], cutter {tool['id']} "
                    f"{axis}=[{b.lo[k]:.9g},{b.hi[k]:.9g}]. Their overlap is {depth:.9g} mm. "
                    "Check start, end or axial height.", conflict="passage")


def envelope_for(node, known):
    """Only tight axes may serve as dimension drivers. Never extrapolate a loose bound."""
    box = _propagate(node, known)
    if box and not all(map(math.isfinite, (*box.lo, *box.hi))):
        _reject(node, "invalid_value", "Non-finite world coordinates. Check dimensions and offsets.")
    return box


def preflight(nodes, requirements=()):
    """Accept compiled nodes only. Return conservative bounds for diagnostics and tests."""
    # Count pattern applications before inspecting placements. The same
    # array may be referenced several times, including by a cached cut.
    counts = {}
    uses = 0
    for node in nodes:
        if node["op"] in PATTERN_OPS:
            counts[node["id"]] = node["count"]
        elif node["op"] in ("translate", "rotate", "attach"):
            counts[node["id"]] = counts.get(node["input"], 0)
        elif node["op"] == "cut":
            uses += counts.get(node["right"], 0)
            if uses > MAX_PATTERN_INSTANCES:
                raise FeatureError("limit", "Multi-solid cut budget exceeded.", f"{node['id']}.right",
                                   node=node["id"], operation="cut")
    known = {}
    for node in nodes:
        known[node["id"]] = envelope_for(node, known)
    last = nodes[-1]
    final = known[last["id"]]
    if final is not None and requirements:
        _targets(last, final, requirements)
        _passage(nodes, known, requirements)
        if last["op"] == "union" and any(
                row["kind"] == "solid_count" and row["value"] == 1 for row in requirements):
            left, right = known[last["left"]], known[last["right"]]
            overlap = _overlap(left, right)
            if any(a-b > _TOL for a, b in zip(overlap.lo, overlap.hi)):
                _reject(last, "target_mismatch", f"Separated union inputs {last['left']} ({left.intervals()}) "
                        f"and {last['right']} ({right.intervals()}) cannot form one solid.", "right",
                        conflict="gap")
    return known
