"""Small, atomic corrections to an unpublished feature plan.

No expression evaluation, JSON pointers, object attributes or arbitrary edits
to the envelope. Only an existing node's input fields, named parameters and
the output reference are addressable. The normal compiler remains mandatory.
"""
from __future__ import annotations

from copy import deepcopy
import json
import re

from core.feature_dimensions import parent_edges
from core.feature_plan import FeatureError, _FIELDS, _finite, _name

_MAX_FIELDS = 32
_PATH = re.compile(r"[^\W\d]\w*(?:\.[^\W\d]\w*|\[(?:0|[1-9][0-9]{0,2})\]){0,6}")
_SEGMENT = re.compile(r"(\w+)|\[([0-9]+)\]")


def _invalid(message, path="repair", *, issue="format"):
    error = FeatureError("invalid_repair", message, path)
    error.diagnostic["repair_issue"] = issue
    raise error


def candidate_json(plan):
    """Only offer repair on a bounded, unambiguous set of input addresses."""
    if not isinstance(plan, dict) or plan.keys() - {"nodes", "output", "params"}:
        return None
    nodes = plan.get("nodes")
    if (not isinstance(nodes, list) or not 1 <= len(nodes) <= 128
            or not isinstance(plan.get("params", {}), dict) or len(plan.get("params", {})) > 128):
        return None
    ids = set()
    for node in nodes:
        if not isinstance(node, dict) or not isinstance(node.get("op"), str) or node["op"] not in _FIELDS:
            return None
        name = node.get("id")
        if not isinstance(name, str) or not name.isidentifier() or name in ids:
            return None
        ids.add(name)
    try:
        encoded = json.dumps(plan, separators=(",", ":"), allow_nan=False)
    except (ValueError, TypeError, RecursionError):
        return None
    return encoded if len(encoded) <= 65480 else None


def _path(raw):
    if not isinstance(raw, str) or len(raw) > 256 or not _PATH.fullmatch(raw):
        _invalid("Use field names and zero-based list indices, e.g. size[0].", "repair.edits")
    return tuple(int(i) if i else k for k, i in _SEGMENT.findall(raw))


def _get(container, key):
    if isinstance(key, int) and isinstance(container, list) and key < len(container):
        return container[key]
    if isinstance(key, str) and isinstance(container, dict) and key in container:
        return container[key]
    _invalid("Path does not exist. Set the whole input field to add or replace it.", "repair.edits", issue="path")


def _edit(node, path, value):
    first = path[0]
    if first in ("id", "op"):
        _invalid("A repair cannot change node identity or operation. Send a new complete plan.")
    if first not in _FIELDS[node["op"]] and not (value is None and len(path) == 1 and first in node):
        _invalid("Unknown input for this operation.", "repair.edits")
    parent = node
    for key in path[:-1]:
        parent = _get(parent, key)
    key = path[-1]
    if isinstance(key, int) or value is None:
        _get(parent, key)
    elif not isinstance(parent, dict):
        _invalid("The selected field is not a mapping.", "repair.edits")
    if value is None:
        if isinstance(key, int):
            _invalid("Set the whole array to change its length.", "repair.edits")
        del parent[key]
    else:
        parent[key] = deepcopy(value)


def repair_plan(encoded: str, patch: dict) -> dict:
    """Patch a detached JSON copy. The caller validates the draft ticket first."""
    if not isinstance(patch, dict) or patch.keys() - {"base", "edits", "params", "output"}:
        _invalid("Use base and only edits, params or output.", issue="fields")
    edits, params = patch.get("edits", []), patch.get("params", {})
    if not isinstance(edits, list) or not isinstance(params, dict):
        _invalid("edits must be a list and params must be a mapping.")
    if not 1 <= len(edits) + len(params) + int("output" in patch) <= _MAX_FIELDS:
        _invalid(f"Change 1 to {_MAX_FIELDS} inputs per repair.", issue="count")
    plan = json.loads(encoded)
    nodes = {n["id"]: n for n in plan["nodes"]}
    if "output" in patch:
        plan["output"] = _name(patch["output"], "repair.output")
    for name, value in params.items():
        _name(name, "repair.params")
        dest = plan.setdefault("params", {})
        if value is None:
            if name not in dest:
                _invalid("Cannot remove an absent parameter.", "repair.params")
            del dest[name]
        else:
            _finite(value, "repair.params")
            dest[name] = value
    written = []
    for row in edits:
        if not isinstance(row, dict) or row.keys() != {"node", "path", "value"}:
            _invalid("Each edit must contain exactly node, path and value.", "repair.edits")
        name = row["node"]
        if not isinstance(name, str) or name not in nodes:
            _invalid("Select an existing node id in this draft.", "repair.edits")
        path = _path(row["path"])
        point = (name, *path)
        if any(point[:len(p)] == p or p[:len(point)] == point for p in written):
            _invalid("Repair paths overlap. Write each field once.", "repair.edits")
        written.append(point)
        _edit(nodes[name], path, row["value"])
    # Work on the detached proposal only, after applying new declarations.
    from core.feature_request import normalize_term_keys
    normalize_term_keys(plan)
    if candidate_json(plan) is None:
        _invalid("The edited graph cannot be addressed safely. Send a new complete plan.")
    if json.dumps(plan, sort_keys=True) == json.dumps(json.loads(encoded), sort_keys=True):
        _invalid("The proposed values already match the retained graph. No input was changed.", issue="unchanged")
    return plan


def changed_nodes(previous, current):
    """Inputs are numeric, fully compiled DAGs. Reuse only identical subgraphs."""
    old = {n["id"]: n for n in previous}
    changed = set()
    for node in current:
        name = node["id"]
        deps = (source for _, source in parent_edges(node))
        if old.get(name) != node or changed.intersection(deps):
            changed.add(name)
    return changed
