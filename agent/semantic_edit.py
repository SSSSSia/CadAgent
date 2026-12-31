"""Resolve one fully grounded protected change to a patch of an existing plan."""
from __future__ import annotations

import math

from agent.design_state import current_shape
from core.feature_bindings import solve_binding
from core.feature_plan import compile_plan
from core.requirement_coverage import edit_coverage, stock_kind


def _extent_patch(plan, snapshot, change):
    # Only follow branches that preserve the coordinate frame of the stock.
    # Never infer a stock dimension from the size of a cutter or a parameter name.
    nodes = {n["id"]: n for n in compile_plan(plan)}
    node = nodes[plan["output"]]
    while node["op"] in ("cut", "translate"):
        node = nodes[node["left" if node["op"] == "cut" else "input"]]
    axis = change["axis"]
    lo, hi = snapshot["bounds"][axis]
    if node["op"] != stock_kind(snapshot):
        return None
    if node["op"] == "box":
        index = "XYZ".index(axis)
        path, old = f"size[{index}]", node["size"][index]
    elif node["op"] == "cylinder" and axis == node.get("axis", "").lstrip("-"):
        path, old = "height", node["height"]
    else:
        return None
    if not math.isclose(old, hi - lo, abs_tol=1e-6, rel_tol=0):
        return None
    return solve_binding(plan, node["id"], path, change["value"])


def protected_patch(review, plan, *, preview=None):
    """Return a unique candidate only. Publication requires independent shape checks."""
    if (not review.preserve or not review.guarded or not review.baseline or review.conflict
            or review.collecting or review.operation != "modify" or len(review.changes) != 1
            or review.target or review.rejected or review.restoration_failed):
        return None
    rows = review.requirements.rows
    current = [row for row in rows if not row.get("inherited")]
    if len(current) != 1 or any(row["kind"] == "unknown" for row in rows):
        return None
    change = review.changes[0]
    if section := getattr(review, "section_edit", None):
        if change == section.spec and all(current[0].get(k) == v for k, v in change.items()):
            return section.patch(plan)
        return None
    if projection := getattr(review, "projection", None):
        if current[0] == dict(projection.target(), source=review.text):
            return projection.patch(plan, preview=preview)
        return None
    snapshot = review.baseline["snapshot"]
    if snapshot.get("unsupported") != [] or snapshot.get("solid_count") != 1:
        return None
    missing, scoped = edit_coverage(review.text, current[0], change, snapshot)
    if missing or not scoped:
        return None
    if change["kind"] == "extent":
        patch = _extent_patch(plan, snapshot, change)
    elif change["kind"] == "bore_group" and review._original is not None and review._original is not False:
        from agent.bore_drivers import bore_candidates
        options = bore_candidates(plan, snapshot, change)
        patch = options[0] if len(options) == 1 else None
    else:
        return None
    if patch and any(v != plan["params"][key] for key, v in patch.items()):
        return patch
    return None


def resolve_protected_edit(review):
    """Freeze both the object and the parameterization until the GUI dispatch."""
    if not review.preserve or not review.baseline or review.conflict or review.collecting:
        return None
    from agent.feature_model import editor_state
    try:
        target = review.baseline["target"]
        doc, label, _ = current_shape(target)
        state = editor_state(doc)
        if (not state or state["target"] != label or state["identity"] != review.baseline["identity"]
                or review.edit_record and review.edit_record != state["record"]):
            return None
        def preview(changes):
            from agent.feature_model import prepare
            return prepare({"changes": changes}, doc).shape

        patch = protected_patch(review, state["plan"], preview=preview)
        if patch:
            if (getattr(review, "projection", None) or getattr(review, "section_edit", None)) and not (
                    review.preview_matches(preview(patch))):
                return None
            review.edit_record = state["record"]
            review.local_changes = patch.copy()
            return patch
    except (ValueError, KeyError, TypeError, IndexError, ArithmeticError, RuntimeError, ReferenceError):
        # No authorization from a partial graph. The regular protected path
        # still checks identity, transaction boundaries and all retained targets.
        return None
