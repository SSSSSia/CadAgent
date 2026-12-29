"""Trace missing material through measured Boolean operands, before publishing."""
from __future__ import annotations

import math

from core.spatial_checks import _Spatial, _bounds
from core.spatial_relations import reverse_axis


def classify(row):
    """Closed vocabulary for evaluation. Do not store coordinates or identifiers."""
    spec, measured = row["spec"], row["measured"]
    if spec["kind"] != "opening" or not measured.get("missing_walls"):
        return {}
    missing = measured["missing_walls"]
    back = reverse_axis(spec["axis"]) in missing
    blocked = bool(measured.get("material_span"))
    return dict(rear=back, lateral=len(missing)-int(back), blocked=blocked)


def _length(shape, point, axis):
    probe = _Spatial(shape)
    if not all(a < x < b for a, b, x in zip(probe.low, probe.high, point)):
        raise ValueError("Point no longer inside the stock envelope")
    return probe._material_length(point, axis)


def trace(model, nodes, output, row):
    """Find a unique lost wall on a bounded chain of cuts in one coordinate frame.

    A final tool can be unrelated. Require a measured transition from
    material to air and reapply later cuts privately before attributing it.
    Never publish a counterfactual shape or omit a declared operation.
    """
    from core.spatial_checks import EPS

    spec, reading = row["spec"], row["measured"]
    point = spec["at"]
    missing = reading["missing_walls"]
    if reading.get("material") is not False or len(missing) > 5:
        return None
    later = []
    name = output
    for _ in range(8):
        op = nodes[name]
        if op["op"] != "cut":
            break
        left, right = op["left"], op["right"]
        stock = model.shapes[left]
        lengths = {d: _length(stock, point, d) for d in missing}
        if any(x > EPS for x in lengths.values()):
            if not all(x > EPS for x in lengths.values()):
                return None  # two different cuts lost different walls
            if nodes[right]["op"] not in ("box", "cylinder", "extrude"):
                return None
            test = stock
            for tool in reversed(later):
                test = test.cut(tool)
            if later and any(_length(test, point, d) <= EPS for d in missing):
                return None
            tool = model.shapes[right]
            lo, hi = _bounds(tool)
            low, high = _bounds(stock)
            i = "XYZ".index(spec["axis"][1])
            gap = (low[i] - lo[i]) if spec["axis"][0] == "-" else hi[i] - high[i]
            if not math.isfinite(gap):
                return None
            # The size of a feasible correction is unknown. Report the
            # measured loss and signed bounds rather than guessing a thickness.
            return dict(node=right, missing=missing, prior_material_mm=lengths,
                        stock_min_mm=low, stock_max_mm=high, tool_min_mm=lo, tool_max_mm=hi,
                        exit_overrun_mm=gap, earlier=bool(later))
        later.append(model.shapes[right])
        name = left
    return None
