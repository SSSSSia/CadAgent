"""Small, explicit spatial obligations independent of the part being built."""
from __future__ import annotations

import math
import re

PATHS = frozenset(("clear_path", "material_path"))
MATERIAL = frozenset(("filled", "connected", "separated", "material_path"))

# Reserve a reverse material ray only for a unique, oriented opening.
# Literal world "bottom" means -Z, never the back of an arbitrary opening.
_BACK = re.compile(
    r"(?:反向|相反方向|对侧|开口背面|开口对面)(?:仍|需|要|应|须|必须|一侧|上|处|的)*"
    r"(?:保留|留有|有|留|保有)(?:一层|一面|实体|完整|实心|的)*(?:底|壁|背板|材料)|"
    r"\b(?:opposite (?:side|end|direction)|back of the opening)\s+"
    r"(?:(?:must |should )?(?:have|has|keeps?|retain|retains) )(?:a |the )?(?:solid )?(?:wall|base|material)\b|"
    r"\b(?:with|retain|keep) (?:a |the )?(?:solid )?(?:opposite|back) wall\b", re.I)
_FLOOR = re.compile(
    r"(?:保留|留下?|留有|有)(?:一层|完整的?|实心的?)?底(?:部|板|壁|面|厚)?(?:材料)?(?:$|[\s，,。；;])|"
    r"底部(?:仍|需|要|应|须|必须)?(?:保留|留有|有)(?:一层|实体|实心|的)*(?:材料|底板|底壁)|"
    r"\b(?:with|retain|keep) (?:a |the )?(?:closed|solid|intact) (?:bottom|floor|base)\b", re.I)
_EXCLUDE = re.compile(r"不要|不能|不留|不保留|无需|不用|无底|避免|取消|不需|或者|(?:贯穿|打通)底|"
                      r"\b(?:not|without|no|avoid|or)\b", re.I)


def backing_requirement(request, axis):
    for clause in re.split(r"[，。；,;\n]", request):
        if _EXCLUDE.search(clause):
            continue
        match = _BACK.search(clause) or (axis == "+Z" and _FLOOR.search(clause))
        if match:
            return match[0].strip()
    return ""


def reverse_axis(axis):
    return ("-" if axis[0] == "+" else "+") + axis[1]


def _delta(a, b):
    return tuple(x-y for x, y in zip(a, b))


def _dot(a, b):
    return math.fsum(x*y for x, y in zip(a, b))


def _project(p, a, b):
    direction = _delta(b, a)
    t = max(0., min(1., _dot(_delta(p, a), direction) / _dot(direction, direction)))
    return tuple(x + d*t for x, d in zip(a, direction))


def _segment_distance(a, b, c, d):
    # The minimum occurs at a boundary, or between the interior feet
    # of the two infinite lines when both parameters lie in [0,1].
    candidates = [math.dist(p, _project(p, u, v)) for p, u, v in (
        (a, c, d), (b, c, d), (c, a, b), (d, a, b))]
    x, y, w = _delta(b, a), _delta(d, c), _delta(c, a)
    xx, yy, xy = _dot(x, x), _dot(y, y), _dot(x, y)
    denom = xx*yy - xy*xy
    if denom > 1e-12 * xx*yy:
        wx, wy = _dot(w, x), _dot(w, y)
        s, t = (wx*yy - wy*xy)/denom, (wx*xy - wy*xx)/denom
        if 0 <= s <= 1 and 0 <= t <= 1:
            candidates.append(math.hypot(*(u*s - v*t - z for u, v, z in zip(x, y, w))))
    return min(candidates)


def path_conflicts(checks):
    """Detect incompatible solid/air segments before freezing the hypotheses."""
    for i, segment in enumerate(checks):
        if segment["kind"] not in PATHS:
            continue
        a, b = segment["at"], segment["to"]
        for j, other in enumerate(checks):
            if "at" not in other or (segment["kind"] in MATERIAL) == (other["kind"] in MATERIAL):
                continue
            limit = segment.get("radius", 2e-6) + other.get("radius", 2e-6)
            if other["kind"] in PATHS:
                distance = _segment_distance(a, b, other["at"], other["to"])
            elif other["kind"] == "opening":
                origin = other["at"]
                axis = other["axis"]
                k = "XYZ".index(axis[1])
                far = origin.copy()
                far[k] = (max if axis[0] == "+" else min)(a[k], b[k], origin[k])
                distance = (math.dist(origin, _project(origin, a, b)) if far == origin
                            else _segment_distance(a, b, origin, far))
            else:
                distance = min(math.dist(p, _project(p, a, b)) for p in
                               (other[k] for k in ("at", "to") if k in other))
            if distance + 1e-6 < limit:
                return i, j
