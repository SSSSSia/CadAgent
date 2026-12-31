"""Pre-build checks for open-ended concepts, independent of object vocabulary.

Use only the declared feature graph. Sample before the first build and keep
the selected points fixed across repairs. These checks test consistency with
a proposal. They cannot establish intended use or user acceptance.
"""
from __future__ import annotations

import math

from core.design_intent import AXES, MAX_CHECKS
from core.feature_plan import FeatureError
from core.spatial_relations import reverse_axis
from core.witness_regions import Regions, Unavailable


def opening_schema():
    return {"type": "array", "maxItems": 4, "items": {
        "type": "object", "additionalProperties": False, "required": ["node", "kind", "axis"],
        "properties": {"node": {"type": "string"}, "axis": {"type": "string", "enum": list(AXES)},
                       "kind": {"type": "string", "enum": ["recess", "through"]}}}}


def _check_exit(regions, spec, point):
    """Catch contradictory declarations while both the brief and graph can still change.

    A material witness can disprove a required free ray. Failure to find one
    says nothing about clearance. Every accepted plan still needs a B-rep check.
    """
    axis = spec["axis"]
    directions = [axis] if spec["backed"] else [axis, reverse_axis(axis)]
    for direction in directions:
        try:
            sample = regions.predicted_barrier(point, direction)
        except Unavailable:
            return
        if sample is None:
            continue
        reverse = direction != axis
        reason = (f"Through requires clearance in both directions. If backing is intended, "
                  f"keep the plan and explicitly declare kind=recess with axis={axis}. "
                  "If through is required, keep kind=through and change the geometry to clear both rays."
                  if reverse else
                  "The proposed exit is obstructed. Correct the declared outward axis or clear the exit.")
        error = FeatureError(
            "opening_conflict",
            f"Before building {spec['node']}: the plan puts material at {sample} mm on the "
            f"{direction} ray from {point} mm. No geometry measured. {reason} "
            "Keep the user's requirements and re-declare all functional openings.",
            "intent.openings", node=spec["node"])
        error.diagnostic.update(stage="preflight", axis=direction, sample=sample,
                                conflict="blocked_reverse" if reverse else "blocked_exit")
        raise error


def _opening_targets(openings, candidates, regions, *, inferred):
    """Map functional decisions to geometric checks before any B-rep exists."""
    targets = {}

    def invalid(reason):
        # A reference or graph may need correction together with the brief.
        raise FeatureError("invalid_opening", reason, "intent.openings")

    if not isinstance(openings, (list, tuple)) or len(openings) > 4:
        invalid("Describe at most four functional openings.")
    sources = {n["id"]: n["right"] if n["op"] == "cut" else n["id"]
               for n in candidates if n["op"] == "cut" or n["op"] == "revolve" and abs(n["angle"]) == 360}
    for entry in openings:
        if (not isinstance(entry, dict) or entry.keys() != {"node", "kind", "axis"}
                or entry["kind"] not in ("recess", "through") or entry["axis"] not in AXES
                or not isinstance(entry["node"], str)):
            invalid("Each opening needs a cut or full revolve node id, a signed axis and kind recess or through.")
        name = entry["node"]
        if name not in sources or sources[name] in targets:
            invalid("Use distinct material cut or full revolve ids. Available: " + ", ".join(list(sources)[:12]))
        token = "@" + sources[name]
        axis = entry["axis"]
        spec = dict(kind="opening", at=token, axis=axis, backed=entry["kind"] == "recess", node=name)
        try:
            point, _ = regions.resolve(token, spec, "at")
        except Unavailable as exc:
            invalid(f"No reliable sample for {name}. {exc}")
        if inferred:
            _check_exit(regions, spec, point)
        targets[sources[name]] = [spec]
        if not spec["backed"]:
            # An opening alone verifies one direction only.
            targets[sources[name]].append(dict(kind="sections", at=token, material=[],
                                               clear=[reverse_axis(axis)], node=name))
    return targets


def _body_nodes(regions):
    """Walk material operands. A cutter can itself contain unrelated tools."""
    pending = [regions.output]
    seen = set()
    while pending:
        key = pending.pop()
        if key in seen:
            continue
        seen.add(key)
        node = regions.nodes[key]
        yield node
        if "input" in node:
            pending.append(node["input"])
        if "left" in node:
            if node["op"] != "cut":
                pending.append(node["right"])
            pending.append(node["left"])


def join_gap(regions):
    """A disjoint terminal union cannot join two contributing bodies.

    Never impose this on internal unions. A later addition can bridge a
    deliberate gap. AABB overlap never proves a successful join.
    """
    node = regions.nodes[regions.output]
    while node["op"] in ("translate", "rotate", "attach"):
        node = regions.nodes[node["input"]]
    if node["op"] != "union":
        return None
    left, right = node["left"], node["right"]
    a, b = regions.bounds[left], regions.bounds[right]
    if a and b:
        for i, axis in enumerate("XYZ"):
            gap = max(a.lo[i]-b.hi[i], b.lo[i]-a.hi[i])
            if gap > 1e-5:
                return dict(node=node["id"], left=left, right=right, axis=axis,
                            gap=gap, intervals=[[a.lo[i], a.hi[i]], [b.lo[i], b.hi[i]]])


def gap_message(info):
    return (f"{info['node']}: planned inputs {info['left']} and {info['right']} are at least "
            f"{info['gap']:.8g} mm apart along {info['axis']} in the union frame. "
            f"Intervals: {info['intervals']}. A union cannot span air. "
            "Correct the placement to join the material, preserving functional clear space.")


def _air(regions, key):
    """A declared removal can imply a sampling location, never an airtight seal."""
    token = "@" + key
    point, _ = regions.resolve(token, {"kind": "void"}, "at")
    # An intentional partial refill is possible in a free design. Only
    # hypothesise air where the declared final construction also predicts it.
    if not regions.predicts_air(point):
        return None
    axis = regions.predicted_exit(point) or regions.flush_exit(key, point)
    if axis:
        lateral = [d for d in AXES if d[1] != axis[1]]
        if all(regions.predicted_barrier(point, d) for d in lateral):
            back = reverse_axis(axis)
            backed = bool(regions.predicted_barrier(point, back))
            if not backed and (sample := regions.earlier_backing(key, point, back)):
                if regions.predicts_air(sample):
                    cut, = regions.parents[key]
                    error = FeatureError(
                        "backing_removed",
                        f"Plan predicts that a later feature removes material behind {cut['id']} "
                        f"at {sample} mm. Leave positive thickness for a recess. If a through passage "
                        f"is intended, declare it in intent.openings with node {cut['id']} and axis {axis}.",
                        cut["id"], node=cut["id"], operation="cut")
                    error.diagnostic.update(stage="preflight", axis=axis)
                    raise error
                backed = True  # Keep the earlier hypothesis when the prediction is inconclusive.
            return dict(kind="opening", at=token, axis=axis, backed=backed)
        return dict(kind="open_void", at=token)
    return dict(kind="void", at=token)


def _pair(regions, node):
    spec = dict(kind="connected", at="@"+node["left"], to="@"+node["right"])
    a, _ = regions.resolve(spec["at"], spec, "at")
    b, _ = regions.resolve(spec["to"], spec, "to")
    regions.check_pair(spec["at"], spec["to"], "connected")
    if math.dist(a, b) >= .001:
        return spec


def declared_checks(plan, count, openings=(), *, inferred=True):
    """Derive falsifiable hypotheses for one undimensioned, unanchored graph.

    Never relax user conditions, substitute a guessed point for an authored
    one or derive a check from the evaluated shape. Bound optional coverage.
    """
    try:
        regions = Regions(plan, submitted=True)
    except Unavailable as exc:
        raise FeatureError("invalid_plan", str(exc)) from exc
    if count == 1 and (gap := join_gap(regions)):
        error = FeatureError("disconnected_join", "Before building. " + gap_message(gap),
                             gap["node"], node=gap["node"], operation="union")
        error.diagnostic.update(stage="preflight", join_gap=gap)
        raise error

    candidates = list(_body_nodes(regions))
    targets = _opening_targets(openings, candidates, regions, inferred=inferred)
    checks = [s for group in targets.values() for s in group]
    seen = set()
    # Include distinct retained branches and important negative spaces. If
    # the graph is ambiguous, don't sample arbitrary empty envelope corners.
    for node in candidates:
        if len(checks) >= MAX_CHECKS or regions.work > 150_000:
            break
        try:
            if node["op"] == "add_arch":
                checks.extend(regions.arch_checks(node))
                continue
            if node["op"] == "union" and count == 1:
                check = _pair(regions, node)
            elif node["op"] == "cut" and node["right"] not in targets:
                check = _air(regions, node["right"])
            elif node["op"] == "revolve" and abs(node["angle"]) == 360 and node["id"] not in targets:
                check = _air(regions, node["id"])
            else:
                continue
            if check:
                key = tuple(tuple(regions.resolve(check[field], check, field)[0])
                            for field in ("at", "to") if field in check)
                if key not in seen:
                    seen.add(key)
                    checks.append(check)
        except Unavailable:
            continue
    if not any(s["kind"] == "connected" for s in checks):
        for node in candidates:
            try:
                token = "@"+node["id"]
                if node["op"] in ("linear_pattern", "polar_pattern"):
                    token += "[0]"
                check = dict(kind="filled", at=token)
                point, _ = regions.resolve(check["at"], check, "at")
                if regions.predicts_material(point):
                    checks.insert(0, check)
                    break
            except Unavailable:
                continue
        else:
            error = FeatureError("invalid_intent", "Cannot sample retained material reliably. "
                                 "Supply explicit world checks for this unbuilt plan.", "intent.checks")
            error.diagnostic["intent_issue"] = "witness"
            raise error
    return checks[:MAX_CHECKS]
