"""Infer a narrow input scope from failed checks, independent of CAD object names."""
from __future__ import annotations

import math

from core.coordinates import AXES, PLANE_NORMAL
from core.feature_bindings import _scalars, bindings, compile_submission, solve_binding
from core.feature_dimensions import parent_edges
from core.feature_plan import FeatureError, compile_plan
from core.spatial_checks import EPS


def _parents(node):
    return [name for _, name in parent_edges(node)]


def repair_focus(plan, failures):
    """A note may narrow a patch, never authorize publication or an automatic edit."""
    raw = {node["id"]: node for node in plan["nodes"]}
    out = raw[plan["output"]]
    selected = []
    for row in failures:
        if row["status"] != "fail":
            return ()
        spec = row["spec"]
        name = spec.get("node")
        if not name:
            if out["op"] == "cut" and spec["kind"] in ("opening", "void", "sealed_void", "open_void", "clear_path"):
                name = out["right"]
            elif spec["kind"] == "bounds":
                name = out["id"]
        if name not in raw or raw[name]["op"] in ("cut", "union", "intersect"):
            return ()
        selected.append(name)
    return tuple(dict.fromkeys(selected))


def _same_structure(a, b):
    if type(a) in (float, int):
        return type(b) in (float, int)
    if isinstance(a, list):
        return isinstance(b, list) and len(a) == len(b) and all(_same_structure(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and "terms" not in a:
        return isinstance(b, dict) and a.keys() == b.keys() and all(_same_structure(x, b[k]) for k, x in a.items())
    return a == b


def outside_drivers(plan, focus):
    """Include every non-zero dependency even if terms cancel numerically."""
    return {key for n in plan["nodes"] if n["id"] not in focus
            for _, terms, _ in _scalars(n) for key in terms if not key.startswith("@")}


def check_patch(before, after, focus):
    """No topology, formula, unselected input or shared parameter changes."""
    def reject(code, detail):
        error = FeatureError("repair_scope", detail + " Edit only numeric inputs local to " + ", ".join(focus)
                             + ". Preserve the output, topology and parameter links.", "repair")
        error.diagnostic["scope_issue"] = code
        raise error

    if before["output"] != after["output"] or before.get("params", {}).keys() != after.get("params", {}).keys():
        reject("keys", "Keep all declared names and the original output.")
    if not _same_structure(before["nodes"], after["nodes"]):
        reject("structure", "Use params for a driver. Use edits only for existing literal numbers.")
    old = compile_plan(before)
    new = compile_submission(after, preserve=before)
    if any(before["params"][k] != after["params"][k] for k in outside_drivers(before, focus)):
        reject("shared", "That parameter affects another branch.")
    edited = False
    for raw, changed in zip(before["nodes"], after["nodes"], strict=True):
        if raw["id"] not in focus and raw != changed:
            reject("outside", "A different node was edited.")
    for a, b in zip(old, new, strict=True):
        if a != b:
            if (a["id"] not in focus or a["op"] != b["op"] or _parents(a) != _parents(b)
                    or a.keys() != b.keys()):
                reject("dependent", "A linked input changed outside the allowed scope.")
            edited = True
    if not edited:
        reject("unchanged", "The patch leaves every resolved value unchanged.")


def align_output(plan, failures):
    """One rigid frame change. Keep every original feature and driver intact.

    The caller first requires a literal user anchor. Confirm the translation
    by comparing material and remeasuring every frozen check on the result.
    """
    if len(failures) < 2 or any(r["status"] != "fail" for r in failures):
        return None
    row = next((r for r in failures if r["spec"]["kind"] == "bounds"), None)
    if not row or not any("at" in r["spec"] for r in failures):
        return None
    expected, actual = row["spec"], row["measured"]
    delta = [a-b for a, b in zip(expected["min"], actual["min"])]
    if (all(abs(d) <= EPS for d in delta)
            or any(abs(a-b-d) > EPS for a, b, d in zip(expected["max"], actual["max"], delta))):
        return None
    nodes = {n["id"]: n for n in plan["nodes"]}
    if len(nodes) >= 128 or nodes[plan["output"]]["op"] == "translate":
        return None  # do not override a declared placement or its drivers
    name = next(f"placement{i}" for i in range(1, 129) if f"placement{i}" not in nodes)
    transform = dict(id=name, op="translate", input=plan["output"], offset=delta)
    revised = {**plan, "nodes": [*plan["nodes"], transform], "output": name}
    compile_submission(revised, preserve=plan)
    return revised, dict(node=name, path="offset", before=[0, 0, 0], after=delta)


def _opening_input(raw, node, axis, low, high):
    """An independently driven, one-ended axial span. Never stretch both ends."""
    i = "XYZ".index(axis[1])
    sign = 1 if axis[0] == "+" else -1
    end = high[i] if sign == 1 else low[i]
    if node["op"] == "box" and sign > 0 and raw.get("anchor", "min") == "min":
        return f"size[{i}]", end - node["origin"][i]
    if node["op"] == "cylinder":
        if "direction" in node:
            if tuple(node["direction"]) == AXES[axis.lstrip("+")]:
                return f"end[{i}]", end
        elif raw.get("anchor", "base") == "base" and node["axis"] == axis.lstrip("+"):
            return "height", sign * (end - node["origin"][i])
    if node["op"] == "extrude" and PLANE_NORMAL[node["plane"]][i] * node["distance"] * sign > 0:
        return "distance", (end - node["origin"][i]) * PLANE_NORMAL[node["plane"]][i]
    return None


def propose(plan, row, focus, bounds):
    """Infer one exact scalar correction. Geometry checks remain mandatory."""
    if len(focus) != 1 or row["status"] != "fail":
        return None
    name, = focus
    raw = {n["id"]: n for n in plan["nodes"]}
    nodes = {n["id"]: n for n in compile_plan(plan)}
    out = nodes[plan["output"]]
    spec, measured = row["spec"], row["measured"]
    if spec["kind"] == "opening":
        if ("radius" not in spec or out["op"] != "cut" or out["right"] != name
                or measured.get("missing_walls") != []
                or measured.get("path_clearance", math.inf) > EPS
                or sum(_parents(n).count(name) for n in nodes.values()) != 1):
            return None
        change = _opening_input(raw[name], nodes[name], spec["axis"], *bounds)
        if not change:
            return None
        path, value = change
    elif spec["kind"] == "bounds" and out["id"] == name and out["op"] == "translate":
        delta = [a-b for a, b in zip(spec["min"], measured["min"])]
        if (sum(abs(d) > EPS for d in delta) != 1 or
                any(abs(a-b-d) > EPS for a, b, d in zip(spec["max"], measured["max"], delta))):
            return None
        i = next(i for i, d in enumerate(delta) if abs(d) > EPS)
        path, value = f"offset[{i}]", out["offset"][i] + delta[i]
    else:
        return None
    field = next((f for f in bindings(plan) if f["node"] == name and f["path"] == path), None)
    if not field or not field["driver"] or abs(value-field["value"]) <= EPS:
        return None
    patch = solve_binding(plan, name, path, value, isolated=True)
    revised = {**plan, "params": {**plan["params"], **patch}}
    check_patch(plan, revised, focus)
    return revised, dict(node=name, path=path, driver=field["driver"], before=field["value"], after=value)
