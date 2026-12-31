"""Bounded, supplemental reference diagnostics for rejected feature graphs.

An empty result says nothing about validity. Only compile_plan validates the
plan. This pass neither evaluates the graph nor inserts placeholder values.
"""
from __future__ import annotations

from collections import Counter
from itertools import islice

from core.feature_dimensions import bounds_anchor, dimension_slots, parse_dimension, scalar_slots
from core.feature_plan import _FIELDS, _finite, FeatureError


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
    for path, token in dimension_slots(node, fields):
        parsed = parse_dimension(token)
        if parsed:
            yield f"{path}.{token}", parsed[0]


def _numeric_issue(value):
    if value is None:
        return ""  # also used for absent optional fields
    if isinstance(value, str):
        if value.startswith("@"):
            return "" if parse_dimension(value) else "invalid_dimension"
        if value.startswith("$") and _identifier(value[1:]):
            return ""
        return "formula_string" if any(x in value for x in "$*/+-()") else "string"
    if isinstance(value, dict):
        terms = value.get("terms")
        if (value.keys() - {"terms", "offset"} or not isinstance(terms, dict)
                or not 1 <= len(terms) <= 128):
            return "invalid_terms"
        if any(isinstance(k, str) and k.startswith("@") and not parse_dimension(k) for k in terms):
            return "invalid_dimension"
        numbers = [*terms.values(), value.get("offset", 0)]
    else:
        numbers = [value]
    try:
        for v in numbers:
            _finite(v, "number")
    except FeatureError:
        return "non_numeric"
    return ""


def invalid_inputs(plan, *, limit=12):
    """Batch independent invalid scalar slots so one retry can address all of them."""
    if not isinstance(plan, dict) or type(limit) is not int or limit <= 0:
        return []
    nodes = plan.get("nodes")
    if not isinstance(nodes, list) or len(nodes) > 128:
        return []
    findings = []
    for i, node in enumerate(nodes):
        if not isinstance(node, dict) or not isinstance(node.get("op"), str) or node["op"] not in _FIELDS:
            continue
        label = _label(node.get("id")) or f"nodes[{i}]"
        for path, value in scalar_slots(node, _FIELDS[node["op"]]):
            issue = _numeric_issue(value)
            if issue:
                findings.append(dict(path=label + "." + path, issue=issue))
                if len(findings) == min(12, limit):
                    return findings
    return findings


def _parameters(node, fields):
    for path, value in scalar_slots(node, fields):
        if isinstance(value, str) and value.startswith("$"):
            yield path, value[1:]
        elif isinstance(value, dict) and isinstance(value.get("terms"), dict):
            # Even a zero coefficient requires a declared parameter.
            for key in islice(value["terms"], 129):
                if not isinstance(key, str) or not key.startswith("@"):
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


def placement_issues(plan):
    """Collect related attachment problems without pasting any submitted selectors."""
    nodes = plan.get("nodes") if isinstance(plan, dict) else None
    if not isinstance(nodes, list) or len(nodes) > 128:
        return []
    findings = []
    for i, n in enumerate(nodes):
        if not isinstance(n, dict) or n.get("op") != "attach":
            continue
        source, target = n.get("source"), n.get("reference")
        bounds = bounds_anchor(n.get("anchor")) or any(
            isinstance(s, dict) and s.get("kind") == "bounds" for s in (source, target))
        why = []
        if "anchor" in n and "source" in n:
            why.append("choose anchor OR source")
        if bounds and ("align" in n or "gap" in n):
            why.append("bounds only translate, remove align and gap")
        elif n.get("align") == "mate" and any(
                not isinstance(s, dict) or s.get("kind") != "plane" for s in (source, target)):
            why.append("mate needs two plane selectors")
        elif "align" in n and "source" not in n:
            why.append("align requires a source instead of anchor")
        if why:
            findings.append((_label(n.get("id")) or f"nodes[{i}]") + ": " + ", ".join(why))
        if len(findings) == 8:
            break
    return findings
