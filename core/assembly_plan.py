"""Strict data-only assembly plans. Every member has one rigid parent or a world pose."""
from __future__ import annotations

import json
import math

from core.feature_plan import resolve_reference

TRANSLATION = ("x", "y", "z")
ANGLES = ("yaw", "pitch", "roll")
MAX_LINKS = 128


def _fields(value, allowed, path):
    if not isinstance(value, dict):
        raise ValueError(f"{path} must be an object.")
    for key in value:
        if key not in allowed:
            raise ValueError(f"Unknown field {path}.{key}.")


def _name(value, path):
    if not isinstance(value, str) or len(value) > 128 or not value.isidentifier():
        raise ValueError(f"{path} requires an internal identifier.")
    return value


def _scalar(value, field, positive=False):
    if type(value) in (float, int):
        try:
            if math.isfinite(value) and (not positive or value > 0):
                return float(value)
        except OverflowError:
            pass
    raise ValueError(f"Invalid distance or angle at {field}.")


def _xyz(value, path):
    if not isinstance(value, list) or len(value) != 3:
        raise ValueError(f"{path} needs an XYZ point.")
    return [_scalar(v, path) for v in value]


def _point(value, path):
    if isinstance(value, dict):
        return resolve_reference(value, path, _scalar, _xyz, require_node=False)
    return _xyz(value, path)


def _mate(spec, path):
    _fields(spec, {"to", "from", "at", "align", "twist"}, path)
    result = {"to": _name(spec.get("to"), path + ".to")}
    for key in ("at", "from"):
        result[key] = _point(spec.get(key), f"{path}.{key}")
    if "align" in spec:
        if spec["align"] not in ("opposed", "parallel") or not all(
            isinstance(result[k], dict) and "direction" in result[k] for k in ("at", "from")
        ):
            raise ValueError(f"{path}.align needs parallel or opposed and two directed selectors.")
        result.update(align=spec["align"], twist=_scalar(spec.get("twist", 0), path + ".twist"))
    elif "twist" in spec:
        raise ValueError(f"{path}.twist needs an alignment.")
    return result


def compile_assembly(plan):
    """Validate the complete dependency forest, then order sources before dependents."""
    _fields(plan, {"name", "links"}, "assembly")
    name = _name(plan.get("name", "Assembly"), "assembly.name")
    specs = plan.get("links")
    if not isinstance(specs, list) or not 1 <= len(specs) <= MAX_LINKS:
        raise ValueError(f"Use 1 to {MAX_LINKS} links.")
    members = {}
    for index, raw in enumerate(specs):
        path = f"links[{index}]"
        _fields(raw, {"id", "document", "object", "mate", *TRANSLATION, *ANGLES}, path)
        item = {k: _name(raw.get(k), f"{path}.{k}") for k in ("id", "document", "object")}
        key = item["id"]
        if key in members:
            raise ValueError(f"Duplicate member {key}.")
        if "mate" in raw:
            item["mate"] = _mate(raw["mate"], f"{path}.mate")
        keys = TRANSLATION
        if "align" in item.get("mate", {}):
            if any(k in raw for k in ANGLES):
                raise ValueError("Use twist with align. Do not add yaw, pitch or roll.")
        else:
            keys += ANGLES
        item.update({k: _scalar(raw.get(k, 0), f"{path}.{k}") for k in keys})
        members[key] = item

    ordered, visiting = {}, set()

    def resolve(key):
        if key in ordered:
            return
        if key not in members:
            raise ValueError(f"Missing assembly member {key}.")
        if key in visiting:
            raise ValueError(f"Circular assembly dependency at {key}.")
        visiting.add(key)
        item = members[key]
        if "mate" in item:
            resolve(item["mate"]["to"])
        visiting.remove(key)
        ordered[key] = item

    for key in members:
        resolve(key)
    return {"name": name, "links": list(ordered.values())}


def read_assembly(text):
    """Keep malformed/duplicate local JSON field names out of both execution and chat."""
    def unique(pairs):
        data = dict(pairs)
        if len(data) != len(pairs):
            raise ValueError("Duplicate assembly field.")
        return data

    if not isinstance(text, str) or len(text) > 256_000:
        raise ValueError("Invalid or oversized assembly command.")
    try:
        plan = json.loads(text, object_pairs_hook=unique)
    except (json.JSONDecodeError, RecursionError) as error:
        raise ValueError("Use /assembly followed by a JSON object, verify or update.") from error
    return compile_assembly(plan)
