"""Lower an unambiguous physical contract to a parameterized v1 feature graph.

Neither the verifier nor the target parser reads this graph. A programming
error here must be detectable by measuring the private AND published shapes.
"""
from __future__ import annotations

import json

from core.feature_bindings import compile_submission
from core.operation_contract import construction


def feature_plan(contract):
    rows = contract.rows
    regions = rows[0]["regions"]
    nodes, params = [], {}

    def parameter(key, value):
        params[key] = value
        return "$" + key

    def combine(left, right, op):
        name = f"step{len(nodes)}"
        nodes.append(dict(id=name, op=op, left=left, right=right))
        return name

    section = next((r for r in rows if r["kind"] == "cut_section"), None)
    output = None
    for index, region in enumerate(regions):
        name = f"volume{index+1}"
        attach = contract.attachment if contract.attachment and index == contract.attachment[0] else None
        if region["type"] == "box":
            sizes = [parameter(name + "_" + k, b - a)
                     for k, a, b in zip("XYZ", region["low"], region["high"])]
            if section and region.get("operation") == "cut":
                # Keep the transverse position independently editable. No
                # center is shared between instances or inferred from size.
                axis = section["axis"]
                center = [(a+b)/2 for a, b in zip(region["low"], region["high"])]
                k = "XYZ".index(axis)
                center[k] = parameter(name + "_center_" + axis, center[k])
                nodes.append(dict(id=name, op="box", origin=center, size=sizes, anchor="center"))
            else:
                nodes.append(dict(id=name, op="box", origin=[0, 0, 0] if attach else region["low"], size=sizes))
        elif region["type"] == "cylinder":
            nodes.append(dict(id=name, op="cylinder", start=region["start"], end=region["end"],
                              radius=parameter(name + "_radius", region["radius"])))
        else:
            raise ValueError("Unsupported stock")
        if attach:
            _, axis, sign = attach
            placed = f"mate{index+1}"
            nodes.append(dict(id=placed, op="attach", input=name, align="mate",
                              source=dict(kind="plane", direction=("-" if sign > 0 else "") + axis),
                              reference=dict(node=output, kind="plane", direction=("-" if sign < 0 else "") + axis)))
            name = placed
        output = combine(output, name, region.get("operation", "union")) if output else name

    for index, bore in enumerate((s for s in rows if s["kind"] == "bore_group"), 1):
        name = f"bore{index}"
        axis, side = bore["axis"], bore["entry"]["side"]
        pos, = bore["positions"]
        origin = [pos[k] if k != axis else f"@volume1.{side}.{axis}" for k in "XYZ"]
        nodes.append(dict(id=name, op="cylinder", origin=origin, axis=("-" if side == "max" else "") + axis,
                          radius=parameter(name + "_radius", bore["diameter"] / 2),
                          height=parameter(name + "_depth", bore["depth"])))
        output = combine(output, name, "cut")

    plan = dict(nodes=nodes, params=params, output=output)
    compile_submission(plan)
    return plan


def empty_target():
    """Bind a fresh creation only to the same empty active document."""
    import FreeCAD
    doc = FreeCAD.ActiveDocument
    if doc is None:
        return ""
    if doc.Objects or not doc.Uid:
        raise ValueError("Construction requires an empty target")
    return doc.Uid


def prepare_creation(review):
    """No document writes and no model calls. Fall back on unsupported text."""
    if (review.inspection or review.guarded or review.live or review.target or review.preserve
            or review.baseline or review.inherited or review.conflict or review.edit_regions):
        return None
    contract = construction(review.text)
    if not contract:
        return None
    try:
        uid = empty_target()
        plan = feature_plan(contract)
    except (ImportError, AttributeError, ValueError, TypeError, RuntimeError, ReferenceError, ArithmeticError):
        return None
    from core.design_requirements import DesignRequirements
    review.collecting = False
    review._set_targets(DesignRequirements(contract.encoded))
    review.creation_uid = uid
    review.creation_record = json.dumps(plan, sort_keys=True, allow_nan=False)
    return plan


def require_original(review, plan):
    """Reject a stale dispatch or a replacement graph before evaluation."""
    if (review.target is not None or empty_target() != review.creation_uid
            or json.dumps(plan, sort_keys=True, allow_nan=False) != review.creation_record):
        raise ValueError("The local construction target or inputs have changed.")
