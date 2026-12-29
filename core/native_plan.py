"""Data-only translation of a validated v1 graph to sequential native features.

No user text is interpreted as a FreeCAD expression. Numeric values and
compiler-validated affine coefficients are the only expression operands.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import re

from core.coordinates import AXES
from core.feature_plan import FeatureError, PATTERN_OPS, compile_plan
from core.plan_preflight import preflight


def unsupported(node, message):
    raise FeatureError("native_unsupported", message, node["id"], node=node["id"], operation=node["op"])


@dataclass
class Affine:
    offset: float
    terms: dict

    def add(self, other):
        terms = self.terms.copy()
        for key, coefficient in other.terms.items():
            terms[key] = terms.get(key, 0) + coefficient
        return Affine(self.offset + other.offset, {key: v for key, v in terms.items() if v})

    def scale(self, multiplier):
        return Affine(self.offset * multiplier, {k: v * multiplier for k, v in self.terms.items() if v * multiplier})

    def value(self, params):
        total = self.offset
        for key, coefficient in self.terms.items():
            total += coefficient * params[key]
        if not math.isfinite(total):
            raise ValueError("Nonfinite native dimension")
        return total

    def expression(self, props, unit):
        if not self.terms:
            return None
        parts = [repr(float(self.offset))] if self.offset else []
        for key, c in self.terms.items():
            parts.append(f"(CadInputs.{props[key]} * {float(c)!r})")
        return "(" + " + ".join(parts) + ") * 1 " + unit


def scalar(value):
    if isinstance(value, str):
        return Affine(0.0, {value[1:]: 1.0})
    if isinstance(value, dict):
        return Affine(float(value.get("offset", 0)), {k: float(v) for k, v in value["terms"].items() if v})
    return Affine(float(value), {})


def parameter_names(plan):
    """Properties are stable across reopening, even for Unicode and colliding names."""
    return {key: f"Value{i:03}_" + (re.sub("[^a-zA-Z0-9_]+", "", key)[:42] or "Dimension")
            for i, key in enumerate(plan.get("params", {}), 1)}


@dataclass
class Step:
    source: dict
    numeric: dict
    subtract: bool
    result: str
    center: list
    rotations: list

    @property
    def kind(self):
        if self.source["op"] == "revolve":
            return "Groove" if self.subtract else "Revolution"
        return "Pocket" if self.subtract else "Pad"

    def dimension(self):
        """Return native positive length/sweep and the signed direction."""
        node = self.source
        if node["op"] == "box":
            return scalar(node["size"][2]), 1
        if node["op"] in ("extrude", "revolve"):
            field = "distance" if node["op"] == "extrude" else "angle"
            sign = 1 if self.numeric[field] > 0 else -1
            return scalar(node.get(field, 360)).scale(sign), sign
        if "start" not in node:
            return scalar(node["height"]), 1
        delta = [scalar(b).add(scalar(a).scale(-1)) for a, b in zip(node["start"], node["end"])]
        if any(v.terms for v in delta):
            direction = self.numeric["direction"]
            i = max(range(3), key=lambda j: abs(direction[j]))
            if any((v.terms or v.offset) for j, v in enumerate(delta) if j != i):
                unsupported(node, "A moving oblique direction cannot be mapped to a fixed sketch plane.")
            return delta[i].scale(1 if direction[i] > 0 else -1), 1
        return scalar(self.numeric["height"]), 1


def _transform(point, transforms):
    center = list(map(scalar, point))
    turns = []
    for transform, index in reversed(transforms):
        op = transform["op"]
        if op in ("translate", "linear_pattern"):
            field = "step" if op == "linear_pattern" else "offset"
            center = [c.add(scalar(d).scale(index)) for c, d in zip(center, transform[field])]
        elif index:
            axis, total = transform.get("axis", "Z"), transform.get("angle", 360)
            degrees = index * total / (transform["count"] - int(abs(total) != 360))
            turns.append((axis, degrees))
            k = "XYZ".index(axis[-1])
            p, q = (k+1) % 3, (k+2) % 3
            angle = math.radians(degrees * AXES[axis][k])
            c, s = math.cos(angle), math.sin(angle)
            origin = list(map(scalar, transform["origin"]))
            x, y = center[p].add(origin[p].scale(-1)), center[q].add(origin[q].scale(-1))
            center[p] = origin[p].add(x.scale(c)).add(y.scale(-s))
            center[q] = origin[q].add(x.scale(s)).add(y.scale(c))
    return center, turns


def native_steps(plan):
    """Map a left-to-right additive/subtractive tree. Never silently flatten a BREP."""
    nodes = compile_plan(plan)
    preflight(nodes)
    for node in nodes:
        if node.get("keep_clear"):
            unsupported(node, "Native conversion cannot preserve the cut clearance check. Keep the feature plan.")
        if node.get("dimensions"):
            unsupported(node, "Native conversion cannot preserve feature dimension links. "
                        "Keep the editable feature plan.")
    raw = {n["id"]: n for n in plan["nodes"]}
    numeric = {n["id"]: n for n in nodes}
    steps = []

    def operand(name, subtract, result, transforms):
        node = raw[name]
        op = node["op"]
        if op == "translate":
            operand(node["input"], subtract, result, [*transforms, (node, 1)])
            return
        if op in PATTERN_OPS:
            if not steps or any(type(node.get(key, 0)) not in (int, float) for key in ("count", "angle")):
                unsupported(node, "A native feature array needs a prior solid and a fixed count and sweep.")
            n = numeric[name]["count"]
            for i in range(n):
                operand(node["input"], subtract, result if i == n-1 else "", [*transforms, (node, i)])
            return
        if op not in ("box", "cylinder", "extrude", "revolve"):
            unsupported(node, "Expected a primitive or a positioned primitive as the next native feature.")
        if len(steps) >= 128:
            unsupported(node, "The expanded native model exceeds 128 features.")
        center, rotations = _transform(node.get("start", node.get("origin", (0, 0, 0))), transforms)
        step = Step(node, numeric[name], subtract, result, center, rotations)
        step.dimension()
        steps.append(step)

    def sequence(name):
        node = raw[name]
        if node["op"] in ("union", "cut"):
            sequence(node["left"])
            operand(node["right"], node["op"] == "cut", name, [])
        else:
            operand(name, False, name, [])

    sequence(plan["output"])
    return steps
