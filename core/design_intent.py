"""A bounded, pre-build design brief. No CAD runtime or executable expressions.

Only the host may supply the request and the independently grounded targets.
The model supplies design assumptions and falsifiable spatial hypotheses. A
successful hypothesis is never promoted to an instruction from the user.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import math
import re

from core.explicit_dimensions import extract_explicit, global_length_scale
from core.feature_plan import FeatureError
from core.region_dimensions import _POINT, _values

MAX_CHECKS = 12
MAX_ASSUMPTIONS = 8
MIN_RADIUS = 0.001
MAX_LENGTH = 1_000_000
AXES = ("+X", "-X", "+Y", "-Y", "+Z", "-Z")
_FIELDS = {
    "bounds": {"min", "max"},
    "filled": {"at", "radius"},
    "void": {"at", "radius"},
    "opening": {"at", "radius", "axis"},
    "sealed_void": {"at", "radius"},
    "sections": {"at", "material", "clear"},
    "connected": {"at", "to", "radius"},
    "separated": {"at", "to", "radius", "gap"},
}
_RELATION = re.compile(
    r"开口|敞开|空腔|中空|封闭腔|密闭|连通|相连|连成|一体|接合|间隙|分离|留空|实心区域|"
    r"\b(?:open(?:ing)?|hollow|cavit(?:y|ies)|sealed|enclosed|connected|one[- ]piece|"
    r"separate[d]?|clearance|gap|void)\b", re.I)


def needs_intent(text, *, dimensional):
    """Called for creations only. Fully dimensioned requests keep the local fast path."""
    return not dimensional or bool(_RELATION.search(text)) or any(explicit_relations(text))


_DIRECTION = r"[+\-−＋－]\s*[XYZ]"
_OPENING = re.compile(
    rf"(?:(?P<before>{_DIRECTION})\s*(?:方向|轴)?\s*(?:的)?(?:开口|敞开|opening\b)|"
    rf"(?:开口|敞开|\bopen(?:ing)?\b)\s*(?:朝向?|沿|向|towards?|to|on|along|faces?|facing)?\s*"
    rf"(?P<after>{_DIRECTION})|开口|敞开|\bopening\b)", re.I)
_REDIRECT = re.compile(
    rf"\s*(?:(?:请)?(?:把|将)?(?:原来的?|原有的?)?开口(?:方向|朝向)?(?:改为|改成|调整为|修改为)|"
    rf"(?:please\s+)?(?:change|redirect) (?:the )?opening (?:direction )?to)\s*"
    rf"(?P<axis>{_DIRECTION})(?:\s*(?:方向|轴))?\s*", re.I)
_RELATIONS = {
    "sealed_void": re.compile(r"(?:封闭|密闭|密封)(?:的)?(?:内腔|空腔)|\b(?:closed|sealed|enclosed) (?:void|cavity)\b", re.I),
    "connected": re.compile(r"连成一体|连为一体|相互连接|\bconnected (?:parts?|regions?)\b", re.I),
    "separated": re.compile(r"分离的?实体|相互分离|\bseparate[d]? solids\b", re.I),
}
_NEGATED = re.compile(r"不|无|禁止|避免|取消|别|或(?:者)?|\b(?:never|not|no|without|avoid|or)\b", re.I)


_START = re.compile(
    rf"(?:从|由|\bfrom\s+)(?:(?:世界|全局)(?:坐标系?)?|(?:the\s+)?(?:world\s+)?)?\s*"
    rf"(?P<point>原点|origin\b|{_POINT})\s*(?:出发)?\s*(?:沿|向|朝向?|along|towards?)?\s*$", re.I)
_CLAUSE = re.compile(rf"(?:{_POINT}|[^，。；,;\n])+", re.I)


def explicit_solid_count(text):
    """Spelled-out totals also apply on a turn without numeric extraction."""
    counts = [r for r in extract_explicit(text) if r["kind"] == "solid_count"]
    if len(counts) == 1:
        return counts[0]


def _signed_axis(raw):
    return "".join(raw.upper().split()).translate(str.maketrans("−＋－", "-+-"))


def explicit_relations(text):
    """Only literal positive clauses. Bind an explicit start point if supplied."""
    scale = global_length_scale(text)
    relations = []
    openings = []
    for item in _CLAUSE.finditer(text):
        clause = item.group()
        if _NEGATED.search(clause):
            continue
        redirect = _REDIRECT.fullmatch(clause)
        if redirect and len(openings) == 1:
            # Replace only a unique direction. Preserve the original point
            # and independent relationships when the user corrects one axis.
            i = openings[0]
            relations[i] = clause.strip(), dict(relations[i][1], axis=_signed_axis(redirect["axis"]))
            continue
        for match in _OPENING.finditer(clause):
            raw = match["before"] or match["after"]
            required = {"kind": "opening"}
            if raw:
                required["axis"] = _signed_axis(raw)
            start = _START.search(clause[:match.start()])
            if start and scale and not re.search(r"局部|相对|偏移|local|relative", clause, re.I):
                point = _values(start["point"], scale) or [0.0, 0.0, 0.0]
                if len(point) == 3 and all(abs(x) <= MAX_LENGTH for x in point):
                    required["at"] = point
            source = clause[start.start():match.end()] if "at" in required else match.group()
            openings.append(len(relations))
            relations.append((source, required))
        for kind, pattern in _RELATIONS.items():
            match = pattern.search(clause)
            if match:
                relations.append((match.group(), {"kind": kind}))
    yield from relations


def _invalid(message, path="intent", reason="format"):
    error = FeatureError("invalid_intent", message, path)
    # Fixed categories keep the benchmark useful without recording model text.
    error.diagnostic["intent_issue"] = reason
    raise error


def _number(value, path, *, positive=False):
    if (type(value) not in (float, int) or not -MAX_LENGTH <= value <= MAX_LENGTH
            or not math.isfinite(value) or positive and value < MIN_RADIUS):
        _invalid("Use finite world mm, magnitude <= 1e6, radii and clearances >= 0.001.", path, "number")
    return float(value)


def _vector(value, path):
    if not isinstance(value, list) or len(value) != 3:
        _invalid("Supply exactly three world coordinates.", path, "vector")
    return [_number(v, path) for v in value]


def _probe(raw, index):
    path = f"intent.checks[{index}]"
    kind = raw.get("kind") if isinstance(raw, dict) else None
    if not isinstance(kind, str) or kind not in _FIELDS:
        _invalid("Use one of " + ", ".join(_FIELDS) + ".", path, "kind")
    fields = _FIELDS[kind]
    given = raw.keys() - {"kind", "node"}
    if given - fields or fields - {"radius"} - given:
        required = ", ".join(sorted(fields - {"radius"}))
        optional = "node and radius" if "radius" in fields else "node"
        _invalid(f"{kind} takes {required} and optional {optional}.", path, "fields")
    result = {"kind": kind}
    if "node" in raw:
        node = raw["node"]
        if not isinstance(node, str) or len(node) > 64 or not node.isidentifier():
            _invalid("node must be a short feature identifier.", path, "node")
        result["node"] = node
    for key in sorted(given):
        if key in ("material", "clear"):
            axes = raw[key]
            if (not isinstance(axes, list) or len(axes) > len(AXES)
                    or any(axis not in AXES for axis in axes) or len(set(axes)) != len(axes)):
                _invalid("Use distinct signed axes, for example [\"+X\",\"-Z\"].", path, "axis")
            result[key] = sorted(axes)
        elif key == "axis":
            if raw[key] not in AXES:
                _invalid("Specify a signed world axis such as +Z.", path, "axis")
            result[key] = raw[key]
        elif key in {"radius", "gap"}:
            result[key] = _number(raw[key], path, positive=True)
        else:
            result[key] = _vector(raw[key], path)
    if kind == "sections" and (not (result["material"] or result["clear"])
                               or set(result["material"]).intersection(result["clear"])):
        _invalid("Select at least one direction. Each ray must be either clear or cross material.", path, "axis")
    if kind == "bounds" and any(b-a < MIN_RADIUS for a, b in zip(result["min"], result["max"])):
        _invalid("max must exceed min in all three directions.", path, "bounds")
    if "to" in fields and math.dist(result["at"], result["to"]) <= 2 * result.get("radius", 0):
        _invalid("Use two distinct, non-overlapping witness balls.", path, "overlap")
    return result


def _validate_layout(checks, solids):
    """Reject impossible witness placements before they become locked constraints."""
    bounds = [p for p in checks if p["kind"] == "bounds"]
    if len(bounds) > 1:
        _invalid("Only one final world envelope can be required.", "intent.checks", "bounds")
    if bounds:
        issues = []
        for i, probe in enumerate(checks):
            radius = probe.get("radius", 0)
            margin = max(radius, 2e-6)
            low = [x + margin for x in bounds[0]["min"]]
            high = [x - margin for x in bounds[0]["max"]]
            for field in ("at", "to"):
                point = probe.get(field)
                if point and any(x < a-1e-6 or x > b+1e-6 for x, a, b in zip(point, low, high)):
                    issues.append(dict(index=i, field=field, point=point, radius=radius, min=low, max=high))
        if issues:
            error = FeatureError(
                "invalid_intent", "Witnesses outside proposed bounds. Each center must fit within "
                "the listed min/max XYZ after allowing for radius. Fix all locations or radii together. "
                "Preserve explicit user dimensions. " + json.dumps(issues, separators=(",", ":")),
                f"intent.checks[{issues[0]['index']}]")
            error.diagnostic.update(intent_issue="outside", witness_bounds=issues)
            raise error
    balls = []
    rays = {}
    for i, probe in enumerate(checks):
        if "at" not in probe:
            continue
        kind, radius = probe["kind"], probe.get("radius", 2e-6)
        if kind in ("opening", "sections"):
            if kind == "opening":
                axis = probe["axis"]
                directions = {d: d != axis for d in AXES if d == axis or d[1] != axis[1]}
            else:
                directions = {d: True for d in probe["material"]}
                directions.update({d: False for d in probe["clear"]})
            for axis, crosses in directions.items():
                key = tuple(probe["at"]), axis
                if rays.setdefault(key, crosses) != crosses:
                    _invalid("Conflicting clear and material directions from the same location.",
                             f"intent.checks[{i}]", "overlap")
        filled = kind in {"filled", "connected", "separated"}
        for field in ("at", "to"):
            if field not in probe:
                continue
            point = probe[field]
            for j, previous, other in balls:
                if other == filled and not {kind, previous["kind"]} == {"opening", "sealed_void"}:
                    continue
                start, end = previous["at"], point
                if previous["kind"] == "opening" or kind == "opening":
                    opening = previous if previous["kind"] == "opening" else probe
                    start, end = opening["at"].copy(), point if opening is previous else previous["at"]
                    axis = opening["axis"]
                    k = "XYZ".index(axis[1])
                    start[k] = (max if axis[0] == "+" else min)(start[k], end[k])
                distance = math.dist(start, end)
                total = radius + previous.get("radius", 2e-6)
                if distance + 1e-6 < total:
                    _invalid(f"Checks {j} ({previous['kind']}) and {i} ({kind}) conflict. "
                             f"Distance {distance:g} mm, combined probe radii {total:g} mm. "
                             "Choose distinct interior points for opposite conditions.",
                             f"intent.checks[{i}]", "overlap")
            balls.append((i, dict(probe, at=point), filled))
        if kind == "separated":
            if solids == 1:
                _invalid("Separated material witnesses require multiple solids.", "intent.solids", "count")
            if math.dist(probe["at"], probe["to"]) + 1e-6 < probe["gap"] + 2 * radius:
                _invalid("Witness balls are too close for the proposed clearance.", f"intent.checks[{i}]", "gap")


def _matches(probe, required):
    for key, value in required.items():
        if key == "at":
            if "at" not in probe or math.dist(probe["at"], value) > 1e-6:
                return False
        elif probe.get(key) != value:
            return False
    return True


@dataclass(frozen=True)
class DesignBrief:
    """Immutable even when callers reuse or mutate the original argument dictionaries."""

    request: str
    sources: tuple[str, ...]
    encoded: str

    @classmethod
    def freeze(cls, request, rows, payload):
        if not isinstance(payload, dict) or payload.keys() != {"assumptions", "solids", "checks"}:
            _invalid("Supply intent with assumptions, solids and checks before building.")
        notes = payload["assumptions"]
        count = payload["solids"]
        probes = payload["checks"]
        if (not isinstance(notes, list) or len(notes) > MAX_ASSUMPTIONS
                or any(not isinstance(note, str) or not 0 < len(note.strip()) <= 160
                       or not note.isprintable() for note in notes)):
            _invalid("Use at most 8 brief, plain-language assumptions of <= 160 characters.", "intent.assumptions")
        if type(count) is not int or not 1 <= count <= 64:
            _invalid("Specify an integer solid count in [1,64].", "intent.solids")
        requested_count = explicit_solid_count(request)
        if requested_count and requested_count["value"] != count:
            _invalid(f"Requested solid count is {requested_count['value']}. Preserve that count.",
                     "intent.solids", "count")
        if not isinstance(probes, list) or not 1 <= len(probes) <= MAX_CHECKS:
            _invalid("Supply 1 to 12 geometric checks.", "intent.checks")
        checks = [_probe(raw, i) for i, raw in enumerate(probes)]
        unique = {json.dumps({k: v for k, v in c.items() if k != "node"}, sort_keys=True) for c in checks}
        if len(unique) != len(checks):
            _invalid("Duplicate spatial check.", "intent.checks", "duplicate")
        _validate_layout(checks, count)
        relations = list(explicit_relations(request))
        for _, required in relations:
            if not any(_matches(p, required) for p in checks):
                _invalid("Missing requested relationship: " + json.dumps(required) + ". Supply a matching check.",
                         "intent.checks", "missing_relation")
        if _RELATION.search(request) and all(p["kind"] == "bounds" for p in checks):
            _invalid("Include a spatial witness for the requested relationship, beyond bounds.",
                     "intent.checks", "missing_relation")
        sources = tuple(dict.fromkeys(row["source"] for row in rows
                                      if row.get("kind") != "unknown" and row.get("source")
                                      and row["source"] in request))
        if requested_count:
            sources += (requested_count["source"],)
        sources = tuple(dict.fromkeys((*sources, *(source for source, _ in relations))))
        data = dict(assumptions=[s.strip() for s in notes], solids=count, checks=checks)
        return cls(request, sources, json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False))

    @property
    def data(self):
        return json.loads(self.encoded)

    def context(self):
        # Notes are display-only, never a new system instruction.
        data = self.data
        del data["assumptions"]
        for probe in data["checks"]:
            probe.pop("node", None)
        return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def intent_schema():
    """Compact wire grammar shared by graph and Python. The host checks each variant."""
    vector = {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3}
    positive = {"type": "number", "minimum": MIN_RADIUS}
    directions = {"type": "array", "items": {"type": "string", "enum": list(AXES)}, "maxItems": len(AXES)}
    fields = {
        "material": directions, "clear": directions,
        "at": vector, "to": vector, "min": vector, "max": vector,
        "axis": {"type": "string", "enum": list(AXES)}, "radius": positive, "gap": positive,
    }
    # Keep the creation schema small. Several probes have identical inputs.
    groups = {}
    for kind, keys in _FIELDS.items():
        groups.setdefault(tuple(sorted(keys)), []).append(kind)
    variants = []
    for allowed, kinds in groups.items():
        required = [k for k in allowed if k != "radius"]
        variants.append({
            "type": "object", "required": ["kind", *required], "additionalProperties": False,
            "properties": {"kind": {"type": "string", "enum": kinds},
                           **{k: fields[k] for k in allowed}, "node": {"type": "string", "maxLength": 64}},
        })
    return {"type": "object", "required": ["assumptions", "solids", "checks"], "additionalProperties": False,
            "properties": {
                "assumptions": {"type": "array", "maxItems": MAX_ASSUMPTIONS,
                                "items": {"type": "string", "maxLength": 160}},
                "solids": {"type": "integer", "minimum": 1, "maximum": 64},
                "checks": {"type": "array", "minItems": 1, "maxItems": MAX_CHECKS,
                           "items": {"anyOf": variants}},
            }}


GUIDE = """Before building, include top-level intent alongside plan or code in the SAME first call.
intent={assumptions:[short design decisions in the user's language, especially unspecified dimensions],
solids:final connected solid count after all Booleans,checks:[...]} is frozen before geometry.
Cover the functional structure, not just overall size. Count material solids, not nodes or voids.
Choose reasonable optional sizes as assumptions. Ask only if missing essential information blocks a design.
Use literal world mm independent of graph variables. For qualitative checks use interior points,
never boundary points. Omit radius unless a specific clearance is needed. Adding a radius requires
the WHOLE ball to fit its region. Use the following check kinds:
bounds(min,max) XYZ corners; filled/void(at) point in material/empty space within overall bounds;
sealed_void(at) completely isolated from exterior air; opening(at,axis) interior point with four transverse walls and
straight clearance to the exterior on +X,-X,+Y,-Y,+Z or -Z.
sections(at,material,clear) lists signed axes from an empty interior point that cross material
or remain unobstructed. Use [] for an unused list. This checks direction only.
connected(at,to) two interior points in one solid; separated(at,to,gap) in different solids at
the specified minimum gap. at,to are XYZ. Optional node identifies the responsible
graph input for local repair. Include 1-12 checks. Never change criteria to match an error.
These hypotheses do not prove the whole user request. Publish one complete result."""
