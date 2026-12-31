"""Decode the apply_features envelope without inferring any geometry or references."""
from __future__ import annotations

import json

from core.feature_dimensions import scalar_slots
from core.feature_plan import FeatureError, _FIELDS


_PLAN = {"params", "nodes", "output"}
_META = {"document", "description"}
_EXAMPLE = ('For a new graph use the form {"plan":{"params":{"s":5},"nodes":'
            '[{"id":"a","op":"box","size":["$s",2,3]}],"output":"a"}}. '
            'For a saved parameter use only its patch, e.g. {"changes":{"s":6}}.')


def _reject(form, message, path="request"):
    error = FeatureError("invalid_request", message + " " + _EXAMPLE, path)
    error.diagnostic["request_form"] = form
    raise error


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            _reject("duplicate_key", "Duplicate JSON key. Supply each field exactly once.")
        result[key] = value
    return result


def load_unique(raw):
    try:
        return json.loads(raw, strict=False, object_pairs_hook=_unique)
    except FeatureError:
        raise
    except (ValueError, TypeError, RecursionError, OverflowError):
        _reject("invalid_json", "Malformed feature arguments.")


def normalize_term_keys(plan):
    """Normalize explicit $name aliases in a fresh submission, never saved data."""
    params, nodes = plan.get("params"), plan.get("nodes")
    if not isinstance(params, dict) or not params or not isinstance(nodes, list):
        return
    aliases = {"$" + key: key for key in params if key.isidentifier()}
    for index, node in enumerate(nodes):
        if not isinstance(node, dict) or not isinstance(node.get("op"), str):
            continue
        for path, value in scalar_slots(node, _FIELDS.get(node["op"], ())):
            if not isinstance(value, dict) or value.keys() - {"terms", "offset"}:
                continue
            terms = value.get("terms")
            if not isinstance(terms, dict) or aliases.keys().isdisjoint(terms):
                continue
            # Rebuild in the submitted order so floating point sums do not change.
            canonical = {aliases.get(key, key): factor for key, factor in terms.items()}
            if len(canonical) != len(terms):
                _reject("conflicting_terms", "Do not specify both name and $name in terms. "
                        "Use one coefficient per parameter.", f"plan.nodes[{index}].{path}.terms")
            value["terms"] = canonical


def decode_request(raw):
    """Return (canonical arguments, input form). The full compiler still runs.

    Only move fields with a unique destination. Never ignore an unknown field,
    supply a missing value, concatenate plans or resolve a conflicting pair.
    """
    args = load_unique(raw)
    if not isinstance(args, dict):
        _reject("invalid_root", "Arguments must be one object.")
    if any(not isinstance(args.get(k, ""), str) for k in _META):
        _reject("invalid_metadata", "Optional document and description must be strings.")
    keys = args.keys() - _META - {"intent"}
    if "repair" in keys:
        if keys != {"repair"} or "document" in args:
            _reject("mixed", "Repair only the current draft. Do not specify a document or mix request forms.")
        if not isinstance(args["repair"], dict) or not isinstance(args["repair"].get("base"), str):
            _reject("invalid_repair", "Provide the latest draft id as repair.base.", "repair")
        return args, "repair"
    if "changes" in keys:
        if len(keys) != 1:
            _reject("mixed", "Do not mix a changes patch with a graph or other fields.")
        if not isinstance(args["changes"], dict) or not args["changes"]:
            _reject("invalid_patch", "Use a nonempty patch of existing parameter names to numbers.", "changes")
        return args, "changes"
    if keys <= _PLAN and {"nodes", "output"} <= keys:
        plan = {k: args.pop(k) for k in tuple(args) if k in _PLAN}
        normalize_term_keys(plan)
        return {**args, "plan": plan}, "flat_graph"
    if "plan" not in keys:
        _reject("missing_plan", "Missing plan object. Place params, nodes and output inside plan.")
    plan = args["plan"]
    form = "plan"
    if isinstance(plan, str):
        plan = load_unique(plan)
        form = "encoded_plan"
    if not isinstance(plan, dict):
        _reject("invalid_plan_type", "plan must be one object.", "plan")
    if keys == {"plan", "params"} and "params" not in plan:
        plan = {**plan, "params": args.pop("params")}
        form = "sibling_params"
    elif keys != {"plan"}:
        _reject("extra_fields", "Unknown or conflicting fields outside plan. Only document and description are optional.")
    normalize_term_keys(plan)
    return {**args, "plan": plan}, form
