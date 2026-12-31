"""Choose interior samples from a proposed feature graph before any CAD operation.

This module has no access to the candidate or its measurements. Signed margins
only guide placement. They never certify the resulting shape, connectivity,
rays, gaps, requested dimensions or the user's intent.
"""
from __future__ import annotations

import itertools
import math
import re

from core.arc_sweep import Arc
from core.arch_feature import Arch
from core.coordinates import AXES, to_local, turn
from core.feature_plan import FeatureError, PATTERN_OPS, compile_plan
from core.plan_preflight import Envelope, placement_offset, preflight
from core.spatial_relations import MATERIAL


class Unavailable(ValueError):
    """A bounded search or an ambiguous material path cannot establish a point."""


def _subtract(a, b):
    return tuple(x-y for x, y in zip(a, b))


def _polygon(vertices, u, v):
    """Signed distance to the nearest edge of the simple, validated UV loop."""
    inside = False
    distance = math.inf
    x, y = vertices[-1]
    for a, b in vertices:
        if (y > v) != (b > v) and u < x + (a-x) * (v-y)/(b-y):
            inside = not inside
        dx, dy = a-x, b-y
        t = min(1, max(0, ((u-x)*dx + (v-y)*dy)/(dx*dx + dy*dy)))
        distance = min(distance, math.hypot(u-x-t*dx, v-y-t*dy))
        x, y = a, b
    return distance if inside else -distance


def _primitive(node, point):
    op = node["op"]
    delta = _subtract(point, node["origin"])
    if op == "box":
        return min(*delta, *_subtract(node["size"], delta))
    if op == "cylinder":
        direction = node.get("direction") or AXES[node["axis"]]
        depth = sum(x*d for x, d in zip(delta, direction))
        radial = math.hypot(*(x-depth*d for x, d in zip(delta, direction)))
        return min(depth, node["height"]-depth, node["radius"]-radial)
    u, v, w = to_local(*point, node["plane"], node["origin"])
    profile = node["profile"]
    if op == "extrude":
        start, end = sorted((0, node["distance"]))
        return min(w-start, end-w, _polygon(profile, u, v))
    if abs(node["angle"]) != 360:
        raise Unavailable("A partial sweep needs a literal world point.")
    # Project to the same side of the axis as the generating profile.
    if node["axis"] == "U":
        v = math.hypot(v, w) * (-1 if min(p[1] for p in profile) < 0 else 1)
    else:
        u = math.hypot(u, w) * (-1 if min(p[0] for p in profile) < 0 else 1)
    return _polygon(profile, u, v)


def _unplace(node, point, index):
    if node["op"] == "linear_pattern":
        return _subtract(point, (d*index for d in node["step"]))
    angle = node["angle"]
    n = node["count"] - int(abs(angle) < 360)
    return turn(point, node["origin"], node["axis"], -angle*index/n)


def _overlap(a, b):
    return Envelope(tuple(map(max, a.lo, b.lo)), tuple(map(min, a.hi, b.hi)))


def _children(node):
    # Dimension references and attachment selectors do not contribute material.
    for field in ("input", "left", "right"):
        if field in node:
            yield node[field]


class Regions:
    """A limited, deterministic analytic sampler over the initial declaration."""

    def __init__(self, plan, *, submitted=False):
        if not isinstance(plan, dict):
            raise Unavailable("Feature selectors need apply_features with a complete plan.")
        try:
            if submitted:
                from core.feature_bindings import compile_submission
                nodes = compile_submission(plan)
            else:
                nodes = compile_plan(plan)
            self.bounds = preflight(nodes)
        except FeatureError:
            raise
        except (ValueError, ArithmeticError, TypeError) as exc:
            raise FeatureError("invalid_plan", "Repair the graph before generating points.") from exc
        # Translate determinate bounds placements only in this private sampler.
        # Do not guess the centroid or orientation of an unevaluated B-rep.
        self.nodes = {}
        for n in nodes:
            if n["op"] == "attach" and (offset := placement_offset(n, self.bounds)) is not None:
                n = dict(id=n["id"], op="translate", input=n["input"], offset=offset)
            self.nodes[n["id"]] = n
        self.output = nodes[-1]["id"]
        self.arcs = {n["id"]: Arc.from_node(n) for n in nodes if n["op"] == "arc_sweep"}
        self.arches = {n["id"]: Arch.from_node(n) for n in nodes if n["op"] == "add_arch"}
        self.work = 0
        self.cache = {}
        self.parents = {name: [] for name in self.nodes}
        # Count material paths only, from the final output backwards.
        live = {self.output}
        for node in reversed(self.nodes.values()):
            if node["id"] not in live:
                continue
            for source in _children(node):
                self.parents[source].append(node)
                live.add(source)

    def _margin(self, name, point, index=None):
        node = self.nodes[name]
        self.work += 1 + len(node.get("profile", ()))
        if self.work > 200_000:
            raise Unavailable("Sample search limit reached. Use explicit world coordinates.")
        op = node["op"]
        if op in ("box", "cylinder", "extrude", "revolve"):
            return _primitive(node, point)
        if op == "arc_sweep":
            return self.arcs[name].margin(point)
        if op == "add_arch":
            return max(self.arches[name].margin(point), self._margin(node["input"], point))
        if op == "translate":
            return self._margin(node["input"], _subtract(point, node["offset"]))
        if op == "rotate":
            local = turn(point, node["origin"], node["axis"], -node["angle"])
            return self._margin(node["input"], local)
        if op in PATTERN_OPS:
            copies = range(node["count"]) if index is None else (index,)
            return max(self._margin(node["input"], _unplace(node, point, i)) for i in copies)
        if op == "attach":
            raise Unavailable("Attachment positions require an explicit world point.")
        a = self._margin(node["left"], point)
        b = self._margin(node["right"], point)
        return max(a, b) if op == "union" else min(a, -b if op == "cut" else b)

    def predicts_material(self, at):
        return self._margin(self.output, at) >= 1e-4

    def predicts_air(self, at):
        return self._margin(self.output, at) <= -1e-4

    def _outward_path(self, start):
        """Unique path through unrotated material, with world translation."""
        chain = []
        name = start
        offset = [0., 0., 0.]
        while name != self.output:
            if len(self.parents[name]) != 1:
                raise Unavailable("Multiple placements.")
            n, = self.parents[name]
            op = n["op"]
            if op == "translate":
                offset = [x+d for x, d in zip(offset, n["offset"])]
            elif op not in ("union", "add_arch", "intersect") and not (op == "cut" and n["left"] == name):
                raise Unavailable("Cannot transport this location.")
            chain.append((name, n))
            name = n["id"]
        return offset, chain

    def arch_checks(self, node):
        """Freeze contacts and free passage in the output frame before evaluation."""
        arch = self.arches[node["id"]]
        for u in (-arch.half, arch.half):
            seat = arch.point(u, -arch.inset)
            if self._margin(node["input"], seat) < -1e-5:
                error = FeatureError("disconnected_join",
                                     f"Planned foot {seat} falls outside the material of {node['input']}. "
                                     "Choose a mounting side with material at both ends. Check axis, span "
                                     "and in-plane offset before building.",
                                     node["id"], node=node["id"], operation=node["op"])
                error.diagnostic["stage"] = "preflight"
                raise error
        offset, _ = self._outward_path(node["id"])

        def world(p):
            return [x+d for x, d in zip(p, offset)]

        across = "XYZ"[arch.across]
        center = world(arch.window)
        crown = world(arch.point(0, arch.rise))
        checks = [dict(kind="sections", at=center, material=[node["side"], "+"+node["axis"], "-"+node["axis"]],
                       clear=["+"+across, "-"+across], node=node["id"])]
        # Merely checking that the crown and the support are connected
        # cannot distinguish a severed foot when the other one survives.
        lift = (arch.rise-arch.bend)/2
        if arch.inset/2+lift >= .001:
            checks += [dict(kind="material_path", at=world(arch.point(u, -arch.inset/2)),
                            to=world(arch.point(u, lift)), node=node["id"])
                       for u in (-arch.half, arch.half)]
        checks.append(dict(kind="connected", at=world(arch.point(-arch.half, -arch.inset/2)),
                           to=crown, node=node["id"]))
        return checks

    def flush_exit(self, name, at):
        """Predict a flush-ended axial cut that distance tracing cannot cross.

        A box or axial cylinder has a constant section in this direction.
        Prove the cutter reaches the stock envelope and exclude any later
        addition that could block the ray. The actual opening is measured
        independently on the final solid.
        """
        tool = self.nodes[name]
        if tool["op"] not in ("box", "cylinder") or len(self.parents[name]) != 1:
            return
        cut, = self.parents[name]
        if cut["op"] != "cut" or cut["right"] != name:
            return
        stock, cutter = self.bounds[cut["left"]], self.bounds[name]
        if not stock or not cutter:
            return
        try:
            shift, chain = self._outward_path(cut["id"])
        except Unavailable:
            return
        point = _subtract(at, shift)
        if self._margin(name, point) <= 1e-5:
            return
        for i, axis in enumerate("XYZ"):
            if tool["op"] == "cylinder" and tool.get("axis", "")[-1:] != axis:
                continue
            for sign in ("+", "-"):
                if (cutter.hi[i] < stock.hi[i] if sign == "+" else cutter.lo[i] > stock.lo[i]):
                    continue
                p = point
                for source, n in chain:
                    if n["op"] == "translate":
                        p = tuple(x+d for x, d in zip(p, n["offset"]))
                    elif n["op"] in ("union", "add_arch"):
                        extra = (Envelope(*self.arches[n["id"]].bounds()) if n["op"] == "add_arch" else
                                 self.bounds[n["right"] if source == n["left"] else n["left"]])
                        if not extra or all(extra.lo[j]-1e-5 <= p[j] <= extra.hi[j]+1e-5
                                            for j in range(3) if j != i):
                            break
                else:
                    return sign + axis

    def predicted_exit(self, at):
        """One demonstrable axial escape in the declaration, never a B-rep result.

        Primitive clearance fields are 1-Lipschitz. Rigid transforms, sign
        changes and min/max compositions preserve that bound. Inside air a
        shorter step cannot cross material. Exhaustion means no prediction.
        """
        box = self.bounds[self.output]
        if box is None or not all(lo < x < hi for lo, x, hi in zip(box.lo, at, box.hi)):
            return
        for i, key in enumerate("XYZ"):
            for sign, end in ((1, box.hi[i]), (-1, box.lo[i])):
                point = list(at)
                for _ in range(64):
                    try:
                        distance = -self._margin(self.output, point)
                    except (Unavailable, ArithmeticError):
                        return
                    if not math.isfinite(distance) or distance <= 1e-5:
                        break
                    step = 0.95 * distance
                    if step > sign * (end - point[i]) + 1e-5:
                        return ("+" if sign > 0 else "-") + key
                    point[i] += sign * step

    def earlier_backing(self, name, at, axis):
        """A retained ray sample in the original cut frame, in world coordinates."""
        if len(self.parents[name]) != 1:
            return
        cut, = self.parents[name]
        if cut["op"] != "cut" or cut["right"] != name or cut["id"] == self.output:
            return
        offset, _ = self._outward_path(cut["id"])
        point = self.predicted_barrier(_subtract(at, offset), axis, root=cut["id"])
        if point:
            return [x+d for x, d in zip(point, offset)]

    def predicted_barrier(self, at, axis, *, root=None):
        """One point strictly in planned material on a ray, never evidence of a free path.

        Inspect intervals between feature extrema, then use the composed
        material field to handle actual profiles, cuts and placements. A
        missed interval, unknown transform or exhausted budget proves nothing.
        """
        root = root or self.output
        box = self.bounds[root]
        i = "XYZ".index(axis[1])
        sign = 1 if axis[0] == "+" else -1
        if box is None or not all(lo < x < hi for lo, x, hi in zip(box.lo, at, box.hi)):
            return
        end = box.hi[i] if sign > 0 else box.lo[i]
        stops = {at[i], end}
        for part in self._breaks(root):
            for x in (part.lo[i], part.hi[i]):
                if min(at[i], end) < x < max(at[i], end):
                    stops.add(x)
        ordered = sorted(stops, reverse=sign < 0)
        for a, b in zip(ordered, ordered[1:]):
            sample = list(at)
            sample[i] = (a + b) / 2
            try:
                margin = self._margin(root, sample)
            except (Unavailable, ArithmeticError):
                return
            if math.isfinite(margin) and margin > 1e-4:
                return sample

    def anchor_conflicts(self, requirements):
        """Find explicit air points occupied by the proposed material.

        Only guides the scope of an unbuilt retry. Never replaces a user
        target or qualifies the resulting shape as measured.
        """
        results = []
        for spec in requirements:
            if spec.get("kind") != "opening" or "at" not in spec:
                continue
            margin = self._margin(self.output, tuple(spec["at"]))
            if math.isfinite(margin) and margin > 1e-4:
                results.append(dict(at=spec["at"], axis=spec.get("axis", "")))
                if len(results) == 4:
                    break
        return results

    def _automatic(self, kind, field):
        """Do not pick a convenient cavity or test two points on the same branch."""
        if kind == "clear_path":
            raise Unavailable("Select the two ends of a path, e.g. @id.min.X and @id.max.X.")
        if kind == "filled":
            return self.output
        if kind in ("connected", "separated", "material_path"):
            node = self.nodes[self.output]
            while node["op"] in ("translate", "cut"):
                node = self.nodes[node.get("input") or node["left"]]
            if node["op"] != "union":
                raise Unavailable("Specify two distinct contributing regions.")
            return node["left" if field == "at" else "right"]
        cuts = []
        seen = set()
        stack = [self.output]
        while stack:
            name = stack.pop()
            if name in seen:
                continue
            seen.add(name)
            node = self.nodes[name]
            if node["op"] == "cut":
                cuts.append(node["right"])
                stack.append(node["left"])
            else:
                stack.extend(_children(node))
        if not cuts:
            return self.output
        if len(cuts) != 1:
            raise Unavailable("Select a unique subtractive feature with @id.")
        return cuts[0]

    def _selection(self, token, kind, field):
        if token == "auto":
            return self._automatic(kind, field), None, None
        match = re.fullmatch(r"@([^\[\].]+)(?:\[(0|[1-9]\d?)\])?(?:\.(min|max)\.([XYZ]))?", token)
        if not match or not match[1].isidentifier() or len(match[1]) > 64 or match[1] not in self.nodes:
            raise Unavailable("Use auto, @id, @id[index] or @id.min.Z with an existing feature.")
        index = int(match[2]) if match[2] is not None else None
        side = (match[3], "XYZ".index(match[4])) if match[3] else None
        return match[1], index, side

    def _region(self, name, index, kind):
        """Intersect the source with its own stock or retained material.

        Do not follow the final vacancy through later joins. A new cap or
        refill must be able to violate the witness at its original location.
        """
        box = self.bounds[name]
        if box is None:
            raise Unavailable("The feature has no analytic placement.")
        if self.nodes[name]["op"] in PATTERN_OPS:
            if index is None or index >= len(box.members):
                raise Unavailable("Use @id[index] to select one pattern member, starting at zero.")
            box = box.members[index]
        elif index is not None:
            raise Unavailable("Only patterns have indexed members.")
        shift = (0, 0, 0)
        positive = kind in MATERIAL
        removed = False
        tests = [(name, shift, 1, index)]
        breaks = [box]
        while name != self.output:
            if len(self.parents[name]) != 1:
                raise Unavailable("Select a unique material path to the output.")
            parent, = self.parents[name]
            op = parent["op"]
            if op == "translate":
                shift = _subtract(shift, parent["offset"])
            elif op == "add_arch":
                # The input remains in place, with positive material added.
                pass
            elif op in PATTERN_OPS or op in ("attach", "rotate"):
                raise Unavailable("Use a placed member or give the final world coordinates.")
            elif op == "cut" and name == parent["right"]:
                if removed or positive:
                    raise Unavailable("A removed region cannot supply retained material.")
                removed = True
                stock = self.bounds[parent["left"]]
                if not stock:
                    raise Unavailable("The stock has no analytic placement.")
                box = _overlap(box, stock.shifted(shift))
                tests.append((parent["left"], shift, 1, None))
            elif not removed:
                sibling = parent["left"] if name == parent["right"] else parent["right"]
                if op != "union" or kind in ("connected", "separated", "material_path"):
                    other = self.bounds[sibling]
                    if not other:
                        raise Unavailable("A neighboring feature has no analytic placement.")
                    other = other.shifted(shift)
                    if op == "intersect":
                        box = _overlap(box, other)
                    breaks.append(other)
                    tests.append((sibling, shift, 1 if op == "intersect" else -1, None))
            name = parent["id"]
        if not positive and not removed:
            # A profile can enclose air without a subtractive feature. Take
            # only its fixed center. Searching arbitrary empty AABB corners
            # would make it easy to report an unrelated exterior point.
            source = tests[0][0]
            envelope = self.bounds[source]
            if index is not None or envelope.members or not all(envelope.tight):
                raise Unavailable("Choose the cutting feature or give a literal XYZ.")
            return envelope, shift, [(source, (0, 0, 0), -1, None)], None
        if any(b <= a for a, b in zip(box.lo, box.hi)):
            raise Unavailable("No interior overlap between source and stock.")
        return box, shift, tests, breaks

    def _breaks(self, start):
        """Include subfeature extrema to find thin layers missed by uniform grids."""
        pending = [(start, (0, 0, 0))]
        seen = set()
        while pending and len(seen) < 128:
            name, offset = pending.pop()
            if (name, offset) in seen:
                continue
            seen.add((name, offset))
            box = self.bounds[name]
            if not box:
                continue
            yield box.shifted(offset)
            node = self.nodes[name]
            if node["op"] == "translate":
                move = tuple(x+d for x, d in zip(offset, node["offset"]))
                pending.append((node["input"], move))
            elif node["op"] not in PATTERN_OPS and node["op"] != "rotate":
                pending.extend((source, offset) for source in _children(node))

    @staticmethod
    def _samples(box, breaks, side):
        center = tuple(box.midpoint(i) for i in range(3))
        if not side:
            yield center
        for i in range(3):
            if side and side[1] != i:
                continue
            a, b = box.lo[i], box.hi[i]
            if side:
                if side[0] == "min":
                    b = center[i]
                else:
                    a = center[i]
            stops = {a, b}
            for other in breaks:
                for x in (other.lo[i], other.hi[i]):
                    if a < x < b:
                        stops.add(x)
            ordered = sorted(stops)
            for lo, hi in zip(ordered, ordered[1:]):
                p = list(center)
                p[i] = (lo+hi)/2
                yield tuple(p)
        if side:
            return
        # Use interior samples only. Never sample the nominal stock faces.
        grid = [[a + f*(b-a) for f in (.5, .25, .75, .1, .9)] for a, b in zip(box.lo, box.hi)]
        yield from itertools.product(*grid)

    def check_pair(self, left, right, kind):
        a, i, first = self._selection(left, kind, "at")
        b, j, second = self._selection(right, kind, "to")
        if a == b:
            if i != j or (first and second and first[1] == second[1] and first[0] != second[0]):
                return
            raise Unavailable("Select separate branches, different instances or opposite sides.")
        # A result and one of its own operands are not separate contributors.
        for leaf, other in ((a, b), (b, a)):
            while leaf != self.output:
                parent, = self.parents[leaf]  # resolve() already proved uniqueness
                leaf = parent["id"]
                if leaf == other:
                    raise Unavailable("Use two contributing branches, not an output and its input.")

    def resolve(self, token, spec, field):
        kind = spec["kind"]
        name, index, side = self._selection(token, kind, field)
        source = "@" + name if token == "auto" else token
        radius = spec.get("radius", 0)
        category = "solid" if kind == "filled" else "pair" if kind in MATERIAL else "air"
        key = (name, index, side, category, radius)
        if key not in self.cache:
            box, shift, tests, breaks = self._region(name, index, kind)
            center = tuple(box.midpoint(i) for i in range(3))
            if breaks is None:
                if side:
                    raise Unavailable("Select the cutter for an off-center air point.")
                samples = (center,)
            else:
                if index is None:
                    breaks.extend(self._breaks(name))
                # Thin curved solids can miss every sample on an axis grid.
                # Stay in the selected region and apply all the same Boolean tests.
                samples = {}
                if not side and name in self.arcs:
                    samples.update(dict.fromkeys(self.arcs[name].point(t) for t in (.5, .25, .75, .1, .9)))
                samples.update(dict.fromkeys(self._samples(box, breaks, side)))
            best = None
            best_margin = 0
            for point in samples:
                margin = min(s * self._margin(n, _subtract(point, delta), member)
                             for n, delta, s, member in tests)
                if not math.isfinite(margin):
                    raise Unavailable("Non-finite sampling geometry.")
                if margin > best_margin + 1e-9:
                    best, best_margin = point, margin
                if best_margin >= max(1e-4, radius) and point == center:
                    break
            if best is None or best_margin < 1e-4 or best_margin + 1e-7 < radius:
                raise Unavailable("No reliable interior sample at the requested clearance. "
                                  "Select a different region or give an explicit interior point.")
            self.cache[key] = _subtract(best, shift)
        return list(self.cache[key]), source
