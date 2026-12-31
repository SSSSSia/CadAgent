"""Validate a declarative solid model without importing FreeCAD.

Origins are world-space millimetres. Profiles are local UV millimetres.
Revolution angles are signed degrees. Anchors and directed spans are
resolved before the kernel is called. Legacy origins remain unchanged.
Scalars accept "$name" or a linear combination of named parameters and a
constant offset. Lengths also accept @node.min.X, max, center or size.
Neither document text nor tool arguments contain executable expressions.
"""
from __future__ import annotations

import json
import math
from collections.abc import Iterable
from graphlib import CycleError, TopologicalSorter

from core.coordinates import AXES, BOX_ANCHORS, PLANE_NORMAL, center_offset, span
from core.feature_dimensions import bounds_anchor, dimension_slots, parse_dimension, quantity
from core.planar_profile import validate_profile

PATTERN_OPS = frozenset(("linear_pattern", "polar_pattern"))
MAX_PATTERN_INSTANCES = 256

_FIELDS = {
    "box": {"size", "origin", "anchor"},
    "cylinder": {"radius", "height", "origin", "axis", "anchor", "start", "end"},
    "arc_sweep": {"start", "via", "end", "radius"},
    "add_arch": {"input", "side", "axis", "span", "gap", "radius", "offset"},
    "extrude": {"profile", "plane", "origin", "distance"},
    "revolve": {"profile", "plane", "origin", "axis", "angle"},
    "linear_pattern": {"input", "count", "step"},
    "polar_pattern": {"input", "count", "origin", "axis", "angle"},
    "translate": {"input", "offset"},
    "rotate": {"input", "origin", "axis", "angle"},
    "attach": {"input", "reference", "anchor", "source", "align", "gap", "offset"},
    "cut": {"left", "right", "keep_clear"},
    "union": {"left", "right"},
    "intersect": {"left", "right"},
}


class FeatureError(ValueError):
    """Stable diagnostics for repair, independent of the human-readable explanation."""

    def __init__(self, code, message, path="plan", *, node="", operation=""):
        super().__init__(message)
        self.diagnostic = dict(code=code, path=path, node=node, operation=operation)


def _check_keys(obj: dict, allowed: set[str], path: str) -> None:
    for key in obj:
        if key not in allowed:
            raise FeatureError("unknown_field", f"Unknown field {key!r} in {path}. "
                               f"Allowed fields: {', '.join(sorted(allowed))}.", f"{path}.{key}")


def _name(value, path: str) -> str:
    if not isinstance(value, str) or not value.isidentifier():
        raise FeatureError("invalid_value", f"{path} must be an identifier.", path)
    return value


def _finite(value, path: str) -> float:
    if type(value) in (float, int):  # JSON booleans are not dimensions.
        try:
            number = float(value)
        except OverflowError:
            pass
        else:
            if math.isfinite(number):
                return number
    raise FeatureError("invalid_value", f"{path} must be a finite number.", path)


def _resolve_profile(raw, name, scalar):
    """Resolve parameters before checking the local polygon, including on edits."""
    if not isinstance(raw, list) or not 3 <= len(raw) <= 129:
        raise FeatureError("invalid_profile", "Supply 3 to 128 distinct UV points.", f"{name}.profile")
    points = []
    for i, point in enumerate(raw):
        if not isinstance(point, list) or len(point) != 2:
            raise FeatureError("invalid_profile", "Use a [u, v] pair.", f"{name}.profile[{i}]")
        points.append([scalar(value, f"profile[{i}][{j}]") for j, value in enumerate(point)])
    try:
        return validate_profile(points)
    except ValueError as exc:
        raise FeatureError("invalid_profile", str(exc), f"{name}.profile") from exc


def resolve_reference(raw, name, scalar, xyz, *, require_node=True, field="reference"):
    """Only semantic geometry filters are persisted. Never accept subshape indices."""
    def selector(value, field, *, nested=False):
        path = f"{name}.{field}"
        if not isinstance(value, dict):
            raise FeatureError("invalid_value", f"{path} must describe a face or edge.", path)
        fields = {"kind", "direction", "radius"}
        if not nested:
            fields.update(("position", "distance", "adjacent"))
            if require_node:
                fields.add("node")
        _check_keys(value, fields, path)
        kind = value.get("kind")
        if kind not in ("plane", "cylinder", "line", "circle"):
            raise FeatureError("invalid_value", "Use plane, cylinder, line or circle.", f"{path}.kind")
        result = {"kind": kind}
        if "direction" in value:
            direction = value["direction"]
            if not isinstance(direction, str) or direction not in AXES:
                raise FeatureError("invalid_value", "Use X, Y, Z, -X, -Y or -Z.", f"{path}.direction")
            result["direction"] = direction
        if "radius" in value:
            if kind not in ("circle", "cylinder"):
                raise FeatureError("invalid_value", "Only circles and cylinders have a radius.",
                                   f"{path}.radius")
            result["radius"] = scalar(value["radius"], f"{field}.radius", positive=True)
        return result

    ref = selector(raw, field)
    if require_node:
        ref["node"] = _name(raw.get("node"), f"{name}.{field}.node")
    if "position" in raw:
        ref["position"] = xyz(raw["position"], f"{field}.position")
        ref["distance"] = scalar(raw.get("distance", 1e-5), f"{field}.distance")
        if ref["distance"] < 0:
            raise FeatureError("invalid_value", "Distance must be nonnegative.", f"{name}.{field}.distance")
    elif "distance" in raw:
        raise FeatureError("invalid_value", "Distance requires a reference position.", f"{name}.{field}.distance")
    if "adjacent" in raw:
        ref["adjacent"] = selector(raw["adjacent"], f"{field}.adjacent", nested=True)
    return ref


def _attachment(node, scalar, xyz):
    """Two selectors belong to different shapes. The source is always on input."""
    name = node["id"]

    def reject(field, why):
        raise FeatureError("invalid_value", why, f"{name}.{field}")

    def endpoint(field):
        raw = node.get(field)
        target = field == "reference"
        if not isinstance(raw, dict) or raw.get("kind") != "bounds":
            return resolve_reference(raw, name, scalar, xyz, require_node=target, field=field)
        keys = {"kind", "at"}
        if target:
            keys.add("node")
        _check_keys(raw, keys, f"{name}.{field}")
        at = raw.get("at", ["center"] * 3)
        if not bounds_anchor(at):
            reject(field + ".at", "Use three bounds anchors in XYZ order: min, center or max.")
        ref = dict(kind="bounds", at=at.copy())
        if target:
            ref["node"] = _name(raw.get("node"), f"{name}.reference.node")
        return ref

    result = dict(input=_name(node.get("input"), f"{name}.input"), reference=endpoint("reference"))
    result["offset"] = xyz(node.get("offset", [0, 0, 0]), "offset")
    if "anchor" in node:
        if "source" in node:
            reject("anchor", "Use either an explicit world anchor or a source selector.")
        if bounds_anchor(node["anchor"]):
            result["source"] = dict(kind="bounds", at=node["anchor"].copy())
        else:
            result["anchor"] = xyz(node["anchor"], "anchor")
    if "source" in node:
        result["source"] = endpoint("source")
    if "align" in node:
        mode = node["align"]
        if mode not in ("mate", "coaxial"):
            reject("align", "Use mate, coaxial or omit align for translation only.")
        if "source" not in node:
            reject("source", "Alignment needs a source selector on the input.")
        for field in ("source", "reference"):
            ref = result[field]
            if mode == "mate" and ref["kind"] != "plane":
                reject(field + ".kind", "A planar mate requires two plane selectors.")
            if mode == "coaxial":
                if ref["kind"] not in ("cylinder", "line", "circle"):
                    reject(field + ".kind", "Choose a cylinder, circle or straight edge for a coaxial fit.")
                if "direction" not in ref:
                    reject(field + ".direction", "Give both axes a signed direction to fix orientation.")
        result["align"] = mode
    if "gap" in node:
        if node.get("align") != "mate":
            reject("gap", "The gap is for planar mates only. Use a world offset for translation.")
        result["gap"] = scalar(node["gap"], "gap")
        if result["gap"] < 0:
            reject("gap", "Use a nonnegative face gap.")
    return result


def _header(node):
    name = _name(node.get("id"), "Node id")
    op = node.get("op")
    if not isinstance(op, str) or op not in _FIELDS:
        raise FeatureError("unsupported_operation", f"Unsupported operation for {name}. "
                           f"Choose from {', '.join(_FIELDS)}.", f"{name}.op")
    _check_keys(node, {"id", "op"} | _FIELDS[op], name)
    return name, op


def _resolve_node(node, params, dimensions):
    """Return detached numeric geometry and its direct parameter dependencies."""
    name, op = node["id"], node["op"]
    used = set()

    def scalar(value, field: str, positive: bool = False) -> float:
        path = f"{name}.{field}"
        if isinstance(value, str) and value.startswith("$"):
            key = value[1:]
            if key not in params:
                raise FeatureError("missing_parameter", f"Unknown parameter {value!r} in {path}. "
                                   "Define it in params or use a number.", path)
            used.add(key)
            number = params[key]
        elif isinstance(value, str) and value in dimensions:
            number = dimensions[value]
        elif isinstance(value, dict):
            _check_keys(value, {"terms", "offset"}, path)
            terms = value.get("terms")
            if not isinstance(terms, dict) or not terms:
                raise FeatureError("invalid_value", f"{path}.terms needs at least one parameter coefficient.",
                                   f"{path}.terms")
            number = _finite(value.get("offset", 0), path)
            for key, coefficient in terms.items():
                if key in dimensions:
                    factor = _finite(coefficient, path)
                    if not factor:
                        raise FeatureError("invalid_value", "Omit zero-weight dimension references.", path)
                    number += factor * dimensions[key]
                    continue
                if key not in params:
                    raise FeatureError("missing_parameter", f"Unknown parameter {key!r} in {path}.",
                                       f"{path}.terms")
                factor = _finite(coefficient, path)
                if factor:
                    used.add(key)
                    number += factor * params[key]
            number = _finite(number, path)
        else:
            number = _finite(value, path)
        if positive and number <= 0:
            raise FeatureError("invalid_value", f"{path} must be positive.", path)
        return number

    def xyz(values, field: str, positive: bool = False) -> list[float]:
        if not isinstance(values, list) or len(values) != 3:
            raise FeatureError("invalid_value", f"{name}.{field} must be a world XYZ triple.",
                               f"{name}.{field}")
        return [scalar(value, f"{field}[{i}]", positive) for i, value in enumerate(values)]

    def vector(field: str, default=None, positive: bool = False) -> list[float]:
        return xyz(node.get(field, default), field, positive)

    def sweep():
        angle = scalar(node.get("angle", 360), "angle")
        if not 0 < abs(angle) <= 360:
            raise FeatureError("invalid_value", "Use a nonzero angle up to ±360 degrees.",
                               f"{name}.angle")
        return angle

    def world_axis():
        axis = node.get("axis", "Z")
        if not isinstance(axis, str) or axis not in AXES:
            raise FeatureError("invalid_value", f"{name}.axis must be X, Y, Z, -X, -Y or -Z.", f"{name}.axis")
        return axis

    resolved = {"id": name, "op": op}
    if dimensions:
        resolved["dimensions"] = dimensions
    if op == "box":
        size = vector("size", positive=True)
        anchor = node.get("anchor", "min")
        if not isinstance(anchor, str) or anchor not in BOX_ANCHORS:
            raise FeatureError("invalid_value", "Box anchor must be min, base or center.", f"{name}.anchor")
        origin = vector("origin", [0, 0, 0])
        offset = center_offset(size, BOX_ANCHORS[anchor])
        resolved.update(size=size, origin=[v + d for v, d in zip(origin, offset)])
    elif op == "cylinder":
        resolved["radius"] = scalar(node.get("radius"), "radius", positive=True)
        if "start" in node or "end" in node:
            if {"origin", "height", "axis", "anchor"}.intersection(node):
                raise FeatureError("invalid_value", "Use start and end alone to define a span. "
                                   "Remove origin, height, axis and anchor.", f"{name}.start")
            start, end = vector("start"), vector("end")
            try:
                height, direction = span(start, end)
            except ValueError as exc:
                raise FeatureError("invalid_value", str(exc), f"{name}.end") from exc
            resolved.update(origin=start, height=height, direction=direction)
        else:
            height = scalar(node.get("height"), "height", positive=True)
            axis = world_axis()
            origin = vector("origin", [0, 0, 0])
            anchor = node.get("anchor", "base")
            if anchor not in ("base", "center"):
                raise FeatureError("invalid_value", "Cylinder anchor must be base or center.", f"{name}.anchor")
            if anchor == "center":
                origin = [v - d * height / 2 for v, d in zip(origin, AXES[axis])]
            resolved.update(origin=origin, height=height, axis=axis)
    elif op == "arc_sweep":
        from core.arc_sweep import Arc
        resolved.update(start=vector("start"), via=vector("via"), end=vector("end"),
                        radius=scalar(node.get("radius"), "radius", positive=True))
        try:
            Arc.from_node(resolved)
        except ValueError as exc:
            raise FeatureError("invalid_value", str(exc), name) from exc
    elif op == "add_arch":
        side = node.get("side")
        if not isinstance(side, str) or side.lstrip("+") not in AXES or len(side) > 2:
            raise FeatureError("invalid_value", "Choose a signed side, e.g. +Y.", f"{name}.side")
        if node.get("axis") not in ("X", "Y", "Z"):
            raise FeatureError("invalid_value", "Use X, Y or Z for the span axis.", f"{name}.axis")
        radius = scalar(node.get("radius"), "radius", positive=True)
        resolved.update(input=_name(node.get("input"), f"{name}.input"), axis=node["axis"],
                        side=side if len(side) == 2 else "+"+side, radius=radius,
                        span=scalar(node.get("span"), "span", positive=True),
                        gap=scalar(node.get("gap"), "gap", positive=True),
                        offset=vector("offset", [0, 0, 0]))
    elif op in ("extrude", "revolve"):
        plane = node.get("plane", "XY")
        if not isinstance(plane, str) or plane not in PLANE_NORMAL:
            raise FeatureError("invalid_value", "Use XY, XZ or YZ.", f"{name}.plane")
        if op == "extrude":
            distance = scalar(node.get("distance"), "distance")
            if not distance:
                raise FeatureError("invalid_value", "Extrusion distance cannot be zero.", f"{name}.distance")
            resolved["distance"] = distance
        else:
            axis = node.get("axis")
            if axis not in ("U", "V"):
                raise FeatureError("invalid_value", "Use local axis U or V.", f"{name}.axis")
            resolved.update(axis=axis, angle=sweep())
        profile = _resolve_profile(node.get("profile"), name, scalar)
        if op == "revolve":
            # The perpendicular coordinate may be zero along an axis edge.
            radii = [v if axis == "U" else u for u, v in profile]
            if min(radii) < 0 < max(radii):
                raise FeatureError("invalid_profile", "Profile crosses the revolution axis. "
                                   "Keep all vertices on one side of the axis.", f"{name}.profile")
        resolved.update(profile=profile, plane=plane, origin=vector("origin", [0, 0, 0]))
    elif op in PATTERN_OPS:
        resolved["input"] = _name(node.get("input"), f"{name}.input")
        count = scalar(node.get("count"), "count")
        if not count.is_integer() or count < 2:
            raise FeatureError("invalid_value", "Pattern count must be an integer from 2 to 64, "
                               "including the original.", f"{name}.count")
        if count > 64:
            raise FeatureError("limit", "At most 64 instances per pattern.", f"{name}.count")
        resolved["count"] = int(count)
        if op == "linear_pattern":
            step = vector("step")
            if not any(step) or not all(math.isfinite(v * (count - 1)) for v in step):
                raise FeatureError("invalid_value", "Use a nonzero step with a finite total span.",
                                   f"{name}.step")
            resolved["step"] = step
        else:
            resolved.update(origin=vector("origin"), axis=world_axis(), angle=sweep())
    elif op == "translate":
        resolved["input"] = _name(node.get("input"), f"{name}.input")
        resolved["offset"] = vector("offset")
    elif op == "rotate":
        angle = scalar(node.get("angle"), "angle")
        if not 0 < abs(angle) < 360:
            raise FeatureError("invalid_value", "Use a nonzero signed rotation under 360 degrees.", f"{name}.angle")
        resolved.update(input=_name(node.get("input"), f"{name}.input"), axis=world_axis(),
                        origin=vector("origin", [0, 0, 0]), angle=angle)
    elif op == "attach":
        resolved.update(_attachment(node, scalar, xyz))
    else:
        for field in ("left", "right"):
            resolved[field] = _name(node.get(field), f"{name}.{field}")
        if op == "cut" and "keep_clear" in node:
            if type(node["keep_clear"]) is not bool:
                raise FeatureError("invalid_value", "keep_clear must be a boolean.", f"{name}.keep_clear")
            if node["keep_clear"]:
                resolved["keep_clear"] = True
    for v in resolved.get("origin", ()):
        _finite(v, f"{name}.origin")
    return resolved, used


def _dependencies(node, params):
    """Index dimensions before resolving any length, including forward references."""
    name, op = _header(node)
    fields = _FIELDS[op]
    refs = {}
    for path, token in dimension_slots(node, fields):
        parsed = parse_dimension(token)
        if not parsed or path in ("angle", "count"):
            raise FeatureError("invalid_value", "Use @node.min.X, max, center or size with X, Y or Z "
                               "only for lengths and coordinates.", f"{name}.{path}")
        source, field, axis = parsed
        refs[token] = (source, field, axis, path)
    # Keep legacy validation and diagnostic order for non-dependent inputs.
    prepared = None if refs else _resolve_node(node, params, {})
    edges = {k: _name(node.get(k), f"{name}.{k}") for k in ("input", "left", "right") if k in fields}
    if op == "attach":
        ref = node.get("reference")
        if not isinstance(ref, dict):
            raise FeatureError("invalid_value", "Describe a reference face or edge.", f"{name}.reference")
        edges["reference.node"] = _name(ref.get("node"), f"{name}.reference.node")
    return edges, refs, prepared


def _solve(node, refs, known):
    values = {}
    for token, (source, field, axis, path) in refs.items():
        bounds = known[source]
        where = f"{node['id']}.{path}"
        if not bounds or not bounds.tight[axis]:
            raise FeatureError("unresolved_dimension", f"No exact world bounds for {token}. "
                               "Reference an earlier feature with proven extrema or declare a parameter.",
                               where)
        values[token] = _finite(quantity(bounds.lo, bounds.hi, field, axis), where)
    return values


def _compile(plan: dict, changed: Iterable[str]) -> tuple[list[dict], list[str]]:
    if not isinstance(plan, dict):
        raise ValueError("Plan must be an object.")
    _check_keys(plan, {"params", "nodes", "output"}, "plan")
    values = plan.get("params", {})
    if not isinstance(values, dict):
        raise ValueError("params must map parameter names to finite numbers.")
    params = {_name(k, "Parameter name"): _finite(v, f"params.{k}") for k, v in values.items()}
    if isinstance(changed, str):
        changed = [changed]
    if not isinstance(changed, Iterable):
        raise ValueError("Provide the names of changed parameters.")
    dirty = set()
    for key in changed:
        if not isinstance(key, str) or key not in params:
            raise FeatureError("missing_parameter", f"Unknown changed parameter {key!r}. "
                               f"Available: {', '.join(params) or 'none'}.", "changes")
        dirty.add(key)

    output = _name(plan.get("output"), "output")
    nodes = plan.get("nodes")
    if not isinstance(nodes, list) or not nodes:
        raise ValueError("nodes must be a nonempty array.")
    if len(nodes) > 128 or len(params) > 128:
        raise FeatureError("limit", "Limit a plan to 128 nodes and 128 parameters.")
    by_id = {}
    inputs = {}
    affected = set()
    references = {}
    resolved = {}
    instances = 0
    for index, raw in enumerate(nodes):
        if not isinstance(raw, dict):
            raise FeatureError("invalid_plan", "Each node must be an object.", f"nodes[{index}]")
        try:
            edges, refs, prepared = _dependencies(raw, params)
            if prepared:
                resolved[raw["id"]] = prepared
        except FeatureError as exc:
            key, op = raw.get("id"), raw.get("op")
            if isinstance(key, str) and key.isidentifier():
                exc.diagnostic["node"] = key
            else:
                exc.diagnostic["path"] = f"nodes[{index}].id"
            if isinstance(op, str) and op in _FIELDS:
                exc.diagnostic["operation"] = op
            raise
        name = raw["id"]
        if name in by_id:
            raise FeatureError("duplicate_node", f"Duplicate node id {name!r}.", f"nodes[{index}].id",
                               node=name, operation=raw["op"])
        by_id[name] = raw
        references[name] = refs
        for token, (source, _, _, path) in refs.items():
            edges[f"{path}.{token}"] = source
        inputs[name] = edges

    if output not in by_id:
        raise FeatureError("missing_node", f"Unknown output node {output!r}.", "output")
    # TopologicalSorter would silently create any referenced but missing node.
    for name, dependencies in inputs.items():
        for field, dep in dependencies.items():
            if dep not in by_id:
                node = by_id[name]
                raise FeatureError("missing_node", f"{name} references unknown node {dep!r}.",
                                   f"{name}.{field}", node=name, operation=node["op"])
    try:
        order = list(TopologicalSorter({name: deps.values() for name, deps in inputs.items()}).static_order())
    except CycleError as exc:
        raise FeatureError("cycle", "Dependency cycle through " + " -> ".join(exc.args[1]),
                           "nodes", node=exc.args[1][0]) from exc

    # Every node must contribute to the requested output, making it last.
    needed = {output}
    for name in reversed(order):
        if name in needed:
            needed.update(inputs[name].values())
    unused = [name for name in order if name not in needed]
    if unused:
        raise FeatureError("unused_node", "Unused nodes outside the output graph — " + ", ".join(unused),
                           "nodes", node=unused[0])

    patterns = set()
    # Only compute envelopes in the source subgraphs of actual dimension links.
    # Existing plans without links keep the ordinary preflight boundary.
    sources = {ref[0] for values in references.values() for ref in values.values()}
    sources.update(n["input"] for n in nodes if n["op"] == "add_arch")
    for name in reversed(order):
        if name in sources:
            sources.update(inputs[name].values())
    known = {}
    for name in order:
        raw = by_id[name]
        try:
            if name in resolved:
                node, used = resolved[name]
            else:
                dimensions = _solve(raw, references[name], known)
                node, used = _resolve_node(raw, params, dimensions)
            if node["op"] == "add_arch":
                from core.arch_feature import place_arch
                node = place_arch(node, known[node["input"]])
        except FeatureError as exc:
            exc.diagnostic.update(node=name, operation=raw["op"])
            if exc.diagnostic.get("conflict") == "span_bounds":
                from core.plan_preflight import limiting_intersections
                trims = limiting_intersections(node["input"], node["axis"], by_id, known)
                if trims:
                    exc.diagnostic["trims"] = trims
            raise
        by_id[name] = node
        if used & dirty:
            affected.add(name)
        if node["op"] in PATTERN_OPS:
            instances += node["count"]
            if instances > MAX_PATTERN_INSTANCES:
                raise FeatureError("limit", "Pattern instance budget exceeded.", f"{name}.count",
                                   node=name, operation=node["op"])
            if node["input"] in patterns:
                raise FeatureError("invalid_solid", "Use a single solid as a pattern seed.",
                                   f"{name}.input", node=name, operation=node["op"])
            patterns.add(name)
        elif node["op"] in ("translate", "rotate", "attach") and node["input"] in patterns:
            patterns.add(name)
        if name in sources:
            from core.plan_preflight import envelope_for
            known[name] = envelope_for(node, known)
        if any(dep in affected for dep in inputs[name].values()):
            affected.add(name)
    return [by_id[name] for name in order], [name for name in order if name in affected]


def compile_plan(plan: dict) -> list[dict]:
    """Return validated, numeric nodes in build order with the output last."""
    return _compile(plan, ())[0]


def decode(record: str) -> dict:
    if not isinstance(record, str) or len(record) > 65536:
        raise ValueError("Invalid feature plan size.")
    data = json.loads(record)
    if (not isinstance(data, dict) or set(data) != {"version", "plan"}
            or type(data["version"]) is not int or data["version"] != 1):
        raise ValueError("Unknown feature plan format.")
    return data["plan"]


def describe_plan(record: str) -> str:
    """Only expose validated identifiers and numbers, never arbitrary file text."""
    from core.feature_bindings import binding_summary

    plan = decode(record)
    try:
        return binding_summary(plan)
    except FeatureError as exc:
        if exc.diagnostic["code"] == "missing_parameter":
            return "Stored plan (not measurements). Unknown parameter reference. Review the plan before editing."
        raise ValueError("Invalid stored feature plan.") from None


def impacted(plan: dict, changed_params: Iterable[str]) -> list[str]:
    """Return directly and transitively affected IDs in build order.

    For parameter-only changes to the same graph. Recompile all nodes if the
    operation definitions, dependency edges or output selection changed.
    """
    return _compile(plan, changed_params)[1]
