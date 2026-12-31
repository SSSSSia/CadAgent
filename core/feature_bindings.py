"""Index and invert declared scalar fields of a validated feature graph."""
from __future__ import annotations

import json
import math

from core.feature_dimensions import parent_edges, parse_dimension
from core.feature_plan import FeatureError, _finite, compile_plan


def _scalars(value, path=""):
    """Walk only compiler-validated values. Affine expressions are atomic."""
    if isinstance(value, list):
        for i, item in enumerate(value):
            yield from _scalars(item, f"{path}[{i}]")
    elif isinstance(value, dict):
        if "terms" in value:
            factors = {k: float(v) for k, v in value["terms"].items() if v}
            yield path, factors, float(value.get("offset", 0))
        else:
            for key, item in value.items():
                yield from _scalars(item, f"{path}.{key}" if path else key)
    elif isinstance(value, str) and value.startswith("$"):
        yield path, {value[1:]: 1.0}, 0.0
    elif isinstance(value, str) and value.startswith("@"):
        yield path, {value: 1.0}, 0.0
    elif type(value) in (int, float):
        yield path, {}, float(value)


def _resolve(factors, offset, params):
    # Use the compiler's accumulation order even for several simultaneous terms.
    for key, coefficient in factors.items():
        offset += coefficient * float(params[key])
    return offset


def _drivers(plan):
    """Canonical affine inputs, including the offset, on a validated graph."""
    fields = {(node["id"], node["op"], path): (factors, offset)
              for node in plan["nodes"] for path, factors, offset in _scalars(node) if factors}
    return fields, {key for factors, _ in fields.values() for key in factors if not key.startswith("@")}


def placement_links(plan):
    """Semantic attachments remain drivers even on a plan with no numeric parameters."""
    from core.feature_dimensions import bounds_anchor

    def source(node):
        if bounds_anchor(node.get("anchor")):
            return dict(kind="bounds", at=node["anchor"])
        return node.get("source")

    return {n["id"]: (n["input"], source(n), n["reference"], n.get("align"))
            for n in plan["nodes"] if n["op"] == "attach"}


def clearance_links(plan):
    """Address guarded cuts separately from numeric drivers and non-material links."""
    return {n["id"]: (n["left"], n["right"]) for n in plan["nodes"]
            if n.get("op") == "cut" and n.get("keep_clear") is True}


def preserve_clearances(plan, required):
    if not required:
        return
    try:
        actual = clearance_links(plan)
    except (TypeError, KeyError, AttributeError):
        actual = {}
    for key, pair in required.items():
        if actual.get(key) != pair:
            raise FeatureError("lost_binding", "Keep the protected cut and both of its inputs. "
                               "Repair the downstream intrusion instead of disabling keep_clear.",
                               f"{key}.keep_clear", node=key, operation="cut")


def compile_submission(plan, *, preserve=None):
    """Validate new graphs without changing v1 decoding or replay of saved files."""
    nodes = compile_plan(plan)
    fields, used = _drivers(plan)
    spare = set(plan.get("params", {})) - used
    if preserve is not None:
        compile_plan(preserve)
        preserve_clearances(plan, clearance_links(preserve))
        placements = placement_links(plan)
        for key, spec in placement_links(preserve).items():
            if placements.get(key) != spec:
                raise FeatureError("lost_binding", "Protected edit would remove or reassign a placement. "
                                   "Keep both selectors and their alignment.", f"{key}.reference",
                                   node=key, operation="attach")
        old, active = _drivers(preserve)
        changed = {key for key, value in old.items() if fields.get(key) != value}
        # Also prevent a formerly independent driver becoming shared.
        changed.update(key for key in fields.keys() - old.keys() if active.intersection(fields[key][0]))
        if changed:
            name, op, field = min(changed)
            raise FeatureError("lost_binding", "Protected edit would change the driver or formula at "
                               f"{name}.{field}. Use changes for existing parameters or preserve the bindings.",
                               f"{name}.{field}", node=name, operation=op)
        # Preserve older graphs carrying dormant parameters across a resubmission.
        spare.difference_update(set(preserve.get("params", {})) - active)
    if spare:
        keys = sorted(spare)
        raise FeatureError("unused_parameter", f"{len(keys)} parameter(s) have no effect: "
                           f"{', '.join(keys[:8])}. Bind each to an intended input with $name or a nonzero "
                           "terms coefficient, or omit the unused declaration.", "params")
    return nodes


def bindings(plan: dict) -> list[dict]:
    """Explicit inputs, in build order, with the impact of all their drivers.

    Coordinates refer to the declared anchors and local profile, before
    normalization. A start/end cylinder has no independently editable height.
    Constants have coefficient zero. Multiple drivers have no unique inverse.
    """
    nodes = compile_plan(plan)
    params = plan.get("params", {})
    raw = {n["id"]: n for n in plan["nodes"]}
    dependencies = {}
    fields = []
    for node in nodes:
        name = node["id"]
        used = set().union(*(dependencies[p] for _, p in parent_edges(node)))
        values = {**params, **node.get("dimensions", {})}
        for path, factors, offset in _scalars(raw[name]):
            links = [key for key in factors if key.startswith("@")]
            keys = set(factors).difference(links)
            for token in links:
                keys.update(dependencies[parse_dimension(token)[0]])
            used.update(keys)
            driver = next(iter(factors)) if len(factors) == 1 and not links else None
            row = dict(node=name, op=node["op"], path=path, value=_resolve(factors, offset, values),
                       driver=driver, coefficient=factors.get(driver) if factors else 0.0,
                       offset=offset if len(factors) <= 1 and not links else None)
            if links:
                row["formula"] = dict(terms=factors, offset=offset)
            fields.append((row, keys))
        dependencies[name] = used

    # A shared parameter can affect an independent branch *before* this node.
    # Scan build order once per distinct set of drivers, never recompile per field.
    impact = {}
    for row, factors in fields:
        keys = frozenset(factors)
        if keys not in impact:
            impact[keys] = [n for n, used in dependencies.items() if not keys.isdisjoint(used)]
        row["affected"] = impact[keys].copy()
    return [row for row, _ in fields]


def solve_binding(plan: dict, node: str, path: str, value, *, isolated=False) -> dict:
    """Validate the graph. A single-field command also forbids shared drivers."""
    rows = bindings(plan)
    field = next((r for r in rows if r["node"] == node and r["path"] == path), None)
    if field is None:
        raise FeatureError("unknown_field", "Unknown node or scalar input path.", "changes")
    driver = field["driver"]
    if driver is None:
        if "formula" in field:
            raise FeatureError("ambiguous_binding", "Change the upstream feature or a named parameter. "
                               "A dimension reference cannot be inverted independently.", "changes")
        if field["coefficient"] is None:
            raise FeatureError("ambiguous_binding", "Multiple parameters drive this field.", "changes")
        raise FeatureError("constant_field", "This field is constant.", "changes")
    if isolated and any(r["node"] in field["affected"] and "formula" in r
                        and any(k.startswith("@") and parse_dimension(k)[0] in field["affected"]
                                for k in r["formula"]["terms"]) for r in rows):
        raise FeatureError("shared_driver", "Other inputs depend on this feature's dimensions.", "changes")
    if isolated and any(driver in terms and (n["id"], key) != (node, path)
                        for n in plan["nodes"] for key, terms, _ in _scalars(n)):
        raise FeatureError("shared_driver", "This parameter also drives other input fields.", "changes")
    desired = _finite(value, "changes")
    if path == "count" and not desired.is_integer():
        raise FeatureError("invalid_value", "A pattern count must be an integer.", "changes")
    if desired == field["value"]:
        return {driver: plan["params"][driver]}
    parameter = _finite((desired - field["offset"]) / field["coefficient"], "changes")
    draft = {**plan, "params": {**plan["params"], driver: parameter}}
    compile_plan(draft)
    actual = field["coefficient"] * parameter + field["offset"]
    if actual == field["value"] or abs(actual - desired) > 4 * math.ulp(desired):
        raise FeatureError("invalid_value", "The requested value cannot be represented reliably.", "changes")
    return {driver: parameter}


def _formula(row):
    if "formula" in row:
        return json.dumps(row["formula"], ensure_ascii=False, separators=(",", ":"))
    if row["driver"] is None:
        return "multiple drivers"
    text = "$" + row["driver"]
    if row["coefficient"] != 1:
        text = f"{row['coefficient']}*" + text
    if row["offset"]:
        text += f"{row['offset']:+}"
    return text


def binding_summary(plan):
    """A bounded hint built exclusively from validated fields and numbers."""
    rows = bindings(plan)
    header = f"Stored plan (not measurements), {len(plan['nodes'])} nodes."
    if not plan.get("params"):
        if not any("formula" in row for row in rows):
            return header + " No named parameters. Fields are constant."
        result = header + " No named parameters. Dependent dimensions follow their sources."
    else:
        params = json.dumps(plan["params"], ensure_ascii=False)
        result = header + f" Use apply_features changes with parameters {params}"
    if len(result) > 1650:
        return header + " Large parameter set. Inspect the stored plan before editing."
    driven = [r for r in rows if r["coefficient"] != 0]
    if not driven:
        return header + " No fields use the declared parameters."
    result += "\nDeclared input bindings"
    for row in driven:
        line = f"\n{row['node']} ({row['op']}) {row['path']}={_formula(row)}"
        if len(result) + len(line) > 1770:
            return result + "\nFurther bindings omitted."
        result += line
    return result
