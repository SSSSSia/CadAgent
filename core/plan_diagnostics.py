"""Bounded, supplemental reference diagnostics for rejected feature graphs.

An empty result says nothing about validity. Only compile_plan validates the
plan. This pass neither evaluates the graph nor inserts placeholder values.
"""
from __future__ import annotations

from collections import Counter
from itertools import islice

from core.feature_plan import _FIELDS


def _identifier(value):
    return isinstance(value, str) and value.isidentifier()


def _label(value):
    # Do not echo arbitrary data or truncate one name to a different name.
    return value if isinstance(value, str) and len(value) <= 64 and value.isidentifier() else ""


def _issue(code, path, node="", operation="", reference=""):
    return dict(code=code, path=path, node=_label(node), operation=operation, reference=_label(reference))


def _edges(node, fields):
    for key in ("input", "left", "right"):
        if key in fields:
            yield key, node.get(key)
    if "reference" in fields:
        ref = node.get("reference")
        if isinstance(ref, dict):
            yield "reference.node", ref.get("node")
        else:
            yield "reference", None


def _vector(path, value, size=3):
    if isinstance(value, list) and len(value) == size:
        for i, item in enumerate(value):
            yield f"{path}[{i}]", item


def _scalars(node, fields):
    # Walk declared scalar slots only, never arbitrary dictionaries, operation
    # names, selector labels, offsets of affine expressions or their factors.
    for key in sorted(fields):
        value = node.get(key)
        if key in ("radius", "height", "angle", "count", "distance"):
            yield key, value
        elif key in ("size", "origin", "start", "end", "offset", "step", "anchor"):
            if key != "anchor" or node["op"] == "attach":
                yield from _vector(key, value)
        elif key == "profile" and isinstance(value, list) and 3 <= len(value) <= 129:
            for i, point in enumerate(value):
                yield from _vector(f"profile[{i}]", point, 2)
        elif key == "reference" and isinstance(value, dict):
            yield from _vector("reference.position", value.get("position"))
            yield "reference.distance", value.get("distance")
            yield "reference.radius", value.get("radius")
            adjacent = value.get("adjacent")
            if isinstance(adjacent, dict):
                yield "reference.adjacent.radius", adjacent.get("radius")


def _parameters(node, fields):
    for path, value in _scalars(node, fields):
        if isinstance(value, str) and value.startswith("$"):
            yield path, value[1:]
        elif isinstance(value, dict) and isinstance(value.get("terms"), dict):
            # Even a zero coefficient requires a declared parameter.
            for key in islice(value["terms"], 129):
                yield path + ".terms", key


def _reachable(graph, root):
    seen, pending = set(), [root]
    while pending:
        name = pending.pop()
        if name not in seen:
            seen.add(name)
            pending.extend(graph[name].values())
    return seen


def _issues(plan):
    if not isinstance(plan, dict):
        return
    nodes, params = plan.get("nodes"), plan.get("params", {})
    if not isinstance(nodes, list) or not isinstance(params, dict):
        return
    if len(nodes) > 128 or len(params) > 128:
        yield _issue("limit", "nodes" if len(nodes) > 128 else "params")
        return

    counts = Counter(n["id"] for n in nodes if isinstance(n, dict) and _identifier(n.get("id")))
    output = plan.get("output")
    if not _identifier(output):
        yield _issue("invalid_value", "output")
    elif output not in counts:
        yield _issue("missing_node", "output", reference=output)

    graph, locations = {}, {}
    complete = _identifier(output) and output in counts and len(counts) == len(nodes)
    for i, raw in enumerate(nodes):
        if not isinstance(raw, dict):
            continue
        name, op = raw.get("id"), raw.get("op")
        op = op if isinstance(op, str) and op in _FIELDS else ""
        base = f"nodes[{i}]"
        if not _identifier(name):
            yield _issue("invalid_value", base + ".id", operation=op)
        else:
            if name in locations:
                yield _issue("duplicate_node", base + ".id", name, op, name)
            if counts[name] == 1 and _label(name):
                base = name
            locations[name] = base, op
        if not op:
            complete = False
            continue
        fields = _FIELDS[op]
        edges = dict(_edges(raw, fields))
        for field, target in edges.items():
            if not _identifier(target) or target not in counts:
                complete = False
                code = "missing_node" if _identifier(target) else "invalid_value"
                yield _issue(code, f"{base}.{field}", name, op, target)
        if complete:
            graph[name] = edges
        for path, key in _parameters(raw, fields):
            if key not in params:
                yield _issue("missing_parameter", f"{base}.{path}", name, op, key)

    # A broken edge could be the only route to an apparently unused node.
    # Diagnose topology only when all identities and edges are certain.
    if complete:
        needed = _reachable(graph, output)
        for name, edges in graph.items():
            base, op = locations[name]
            for field, target in edges.items():
                if name in _reachable(graph, target):
                    yield _issue("cycle", f"{base}.{field}", name, op, target)
            if name not in needed:
                yield _issue("unused_node", f"{base}.id", name, op, name)


def reference_issues(plan, *, limit=8) -> list[dict]:
    """Report up to eight independent locations, including the first missing reference."""
    if type(limit) is not int or limit < 0:
        raise ValueError("Use a nonnegative integer diagnostic limit.")
    return list(islice(_issues(plan), min(limit, 8)))
