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
from core.spatial_relations import MATERIAL, PATHS, backing_requirement, path_conflicts, reverse_axis

MAX_CHECKS = 12
MAX_ASSUMPTIONS = 8
MIN_RADIUS = 0.001
MAX_LENGTH = 1_000_000
AXES = ("+X", "-X", "+Y", "-Y", "+Z", "-Z")
_FIELDS = {
    "bounds": {"min", "max"},
    "filled": {"at", "radius"},
    "void": {"at", "radius"},
    "opening": {"at", "radius", "axis", "backed"},
    "open_void": {"at", "radius"},
    "clear_path": {"at", "to", "radius"},
    "material_path": {"at", "to", "radius"},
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
    "open_void": re.compile(r"(?:空腔|内腔|空区)(?:需|应|须|必须)?(?:与|和)外界(?:连通|相通)|"
                            r"(?:与|和)外界(?:连通|相通)的(?:空腔|内腔|空区)|"
                            r"\b(?:void|cavity) (?:open|connected) to (?:the )?(?:outside|exterior)\b", re.I),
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


def _relations(text):
    """Keep exact point offsets so that the same XYZ cannot double as other dimensions."""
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
            _, previous, point_span = relations[i]
            relations[i] = clause.strip(), dict(previous, axis=_signed_axis(redirect["axis"])), point_span
            continue
        for match in _OPENING.finditer(clause):
            raw = match["before"] or match["after"]
            required = {"kind": "opening"}
            if raw:
                required["axis"] = _signed_axis(raw)
            point_span = None
            start = _START.search(clause[:match.start()])
            if start and scale and not re.search(r"局部|相对|偏移|local|relative", clause, re.I):
                point = _values(start["point"], scale) or [0.0, 0.0, 0.0]
                if len(point) == 3 and all(abs(x) <= MAX_LENGTH for x in point):
                    required["at"] = point
                    if re.search(r"\d", start["point"]):
                        point_span = tuple(item.start() + i for i in start.span("point"))
            source = clause[start.start():match.end()] if "at" in required else match.group()
            openings.append(len(relations))
            relations.append((source, required, point_span))
        for kind, pattern in _RELATIONS.items():
            match = pattern.search(clause)
            if match:
                relations.append((match.group(), {"kind": kind}, None))
    if len(openings) == 1:
        _, spec, _ = relations[openings[0]]
        if "axis" in spec and backing_requirement(text, spec["axis"]):
            spec["backed"] = True
    yield from relations


def explicit_relations(text):
    """Only literal positive clauses. Bind an explicit start point if supplied."""
    for source, spec, _ in _relations(text):
        yield source, spec


def spatial_point_spans(text):
    return tuple(span for _, spec, span in _relations(text) if span and "axis" in spec)


def distinct_requirements(text):
    """Merge repeated requirements without losing their original evidence in the brief."""
    seen = set()
    for _, spec in explicit_relations(text):
        key = (spec["kind"], spec.get("axis"), tuple(spec.get("at", ())))
        if key not in seen:
            seen.add(key)
            yield spec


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


def _probe(raw, index, locate, *, automatic=False):
    path = f"intent.checks[{index}]"
    kind = raw.get("kind") if isinstance(raw, dict) else None
    if not isinstance(kind, str) or kind not in _FIELDS:
        _invalid("Use one of " + ", ".join(_FIELDS) + ".", path, "kind")
    fields = _FIELDS[kind]
    if automatic:
        # Missing locations request host sampling. A supplied value (even
        # null or an invalid array) must pass validation without substitution.
        raw = {**dict.fromkeys({"at", "to"} & fields, "auto"), **raw}
    given = raw.keys() - {"kind", "node"}
    options = {"radius", "backed"}
    if given - fields or fields - options - given:
        required = ", ".join(sorted(fields - options))
        optional = ", ".join(["node", *sorted(fields & options)])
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
        elif key == "backed":
            if type(raw[key]) is not bool:
                _invalid("backed must be a boolean.", path, "fields")
            result[key] = raw[key]
        elif key == "axis":
            if raw[key] not in AXES:
                _invalid("Specify a signed world axis such as +Z.", path, "axis")
            result[key] = raw[key]
        elif key in {"at", "to"} and isinstance(raw[key], str):
            if len(raw[key]) > 80 or not (raw[key] == "auto" or raw[key].startswith("@")):
                _invalid("Use auto, @feature or world XYZ.", path, "witness")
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
    for field in ("at", "to"):
        if isinstance(result.get(field), str):
            result[field] = locate(result, field, index)
    if kind in PATHS:
        if math.dist(result["at"], result["to"]) < MIN_RADIUS:
            _invalid("Use distinct endpoints at least 0.001 mm apart.", path, "overlap")
    elif "to" in fields and math.dist(result["at"], result["to"]) <= 2 * result.get("radius", 0):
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
    if conflict := path_conflicts(checks):
        i, j = conflict
        _invalid(f"Path {i} crosses an opposing material requirement in check {j}.",
                 f"intent.checks[{i}]", "overlap")
    balls = []
    rays = {}
    for i, probe in enumerate(checks):
        if "at" not in probe:
            continue
        kind, radius = probe["kind"], probe.get("radius", 2e-6)
        if kind in ("opening", "sections", "sealed_void"):
            if kind == "sealed_void":
                directions = dict.fromkeys(AXES, True)
            elif kind == "opening":
                axis = probe["axis"]
                directions = {d: d != axis for d in AXES if d == axis or d[1] != axis[1]}
                if probe.get("backed"):
                    directions[reverse_axis(axis)] = True
            else:
                directions = {d: True for d in probe["material"]}
                directions.update({d: False for d in probe["clear"]})
            for axis, crosses in directions.items():
                key = tuple(probe["at"]), axis
                if rays.setdefault(key, crosses) != crosses:
                    _invalid("Conflicting clear and material directions from the same location.",
                             f"intent.checks[{i}]", "overlap")
        filled = kind in MATERIAL
        for field in ("at", "to"):
            if field not in probe:
                continue
            point = probe[field]
            for j, previous, other in balls:
                pair = {kind, previous["kind"]}
                if other == filled and not ("sealed_void" in pair and pair.intersection(("opening", "open_void"))):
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


_STRAIGHT_ACCESS = re.compile(
    r"直通|贯通|贯穿|通孔|开口|敞开|直线|射线|\b(?:opening|straight|direct|ray|through)\b", re.I)


def specifies_access(request):
    """Conservative boundary for reconsidering an AI's own opening assumptions."""
    return bool(_STRAIGHT_ACCESS.search(request) or re.search(
        r"盲孔|穿透|打透|留底|有底|无底|背壁|底壁|\b(?:thru|blind|recess|backed|bottomless)\b", request, re.I))


def _check_access(request, relations, checks, plan, regions):
    """Keep an exterior access requirement distinct from an extra straight opening.

    Only flag a positive conflict in an unexecuted declaration. An explicit
    opening is always a geometry target, even if it looks infeasible.
    """
    required = {spec["kind"] for _, spec in relations}
    if (plan is None or "open_void" not in required or "opening" in required
            or _STRAIGHT_ACCESS.search(request)):
        return
    for i, probe in enumerate(checks):
        if probe["kind"] != "opening":
            continue
        if regions is None:
            from core.witness_regions import Regions
            try:
                regions = Regions(plan)
            except (ValueError, TypeError, ArithmeticError, RecursionError):
                return  # The ordinary graph validator will handle invalid plans.
        if barrier := regions.predicted_barrier(probe["at"], probe["axis"]):
            _invalid(f"Extra straight opening at check {i} along {probe['axis']} conflicts with "
                     f"planned material at {barrier} mm. No geometry measured. Exterior access "
                     "can turn. Recheck this assumption before freezing. Keep open_void and all "
                     "user requirements. Do not cut a new path to satisfy an assumption.",
                     f"intent.checks[{i}]", "route_conflict")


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
    witnesses: tuple[tuple[int, str, str], ...] = ()

    @classmethod
    def freeze(cls, request, rows, payload, *, plan=None):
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
        relations = list(explicit_relations(request))
        regions = None
        witnesses = []

        def locate(spec, field, index):
            nonlocal regions
            from core.witness_regions import Regions, Unavailable
            path = f"intent.checks[{index}].{field}"
            token = spec[field]
            if plan is not None and token == "auto" and field == "at" and spec["kind"] == "opening":
                anchors = {tuple(p["at"]) for _, p in relations if p.get("kind") == "opening"
                           and "at" in p and p.get("axis", spec["axis"]) == spec["axis"]}
                if len(anchors) == 1:
                    return _vector(list(next(iter(anchors))), path)
            try:
                if regions is None:
                    regions = Regions(plan)
                point, source = regions.resolve(token, spec, field)
                if field == "to" and witnesses and witnesses[-1][:2] == (index, "at"):
                    regions.check_pair(witnesses[-1][2], source, spec["kind"])
            except (Unavailable, ArithmeticError) as exc:
                _invalid(f"Cannot locate {field} before building. {exc}", path, "witness")
            witnesses.append((index, field, source))
            return _vector(point, path)

        checks = [_probe(raw, i, locate, automatic=plan is not None) for i, raw in enumerate(probes)]
        for _, required in relations:
            if required.get("backed"):
                match = {k: v for k, v in required.items() if k != "backed"}
                for probe in checks:
                    if _matches(probe, match):
                        probe.setdefault("backed", True)
        unique = {json.dumps({k: v for k, v in c.items() if k != "node"}, sort_keys=True) for c in checks}
        if len(unique) != len(checks):
            _invalid("Duplicate spatial check.", "intent.checks", "duplicate")
        _validate_layout(checks, count)
        for _, required in relations:
            if not any(_matches(p, required) for p in checks):
                _invalid("Missing requested relationship: " + json.dumps(required) + ". Supply a matching check.",
                         "intent.checks", "missing_relation")
        if _RELATION.search(request) and all(p["kind"] == "bounds" for p in checks):
            _invalid("Include a spatial witness for the requested relationship, beyond bounds.",
                     "intent.checks", "missing_relation")
        _check_access(request, relations, checks, plan, regions)
        # Prevent an invented seal from becoming a repair target on an
        # obviously open declaration. Never weaken a stated or frozen check.
        if regions and not re.search(r"封闭|密封|密闭|封住|隔绝|隔离|封口|封死|闭合|"
                                     r"\b(?:sealed|closed|isolated|enclosed|airtight|watertight)\b", request, re.I):
            for i, field, _ in witnesses:
                probe = checks[i]
                if field == "at" and probe["kind"] == "sealed_void":
                    if axis := regions.predicted_exit(probe["at"]):
                        _invalid(f"Plan predicts an open route along {axis} at check {i}. No geometry measured. "
                                 "Recheck the unrequested seal before freezing. Use open_void for exterior "
                                 "access or void for local air. Do not add a cap just to satisfy an assumption.",
                                 f"intent.checks[{i}]", "predicted_open")
        sources = tuple(dict.fromkeys(row["source"] for row in rows
                                      if row.get("kind") != "unknown" and row.get("source")
                                      and row["source"] in request))
        if requested_count:
            sources += (requested_count["source"],)
        sources = tuple(dict.fromkeys((*sources, *(source for source, _ in relations),
                                      *(backing_requirement(request, p["axis"])
                                        for _, p in relations if p.get("backed")))))
        data = dict(assumptions=[s.strip() for s in notes], solids=count, checks=checks)
        return cls(request, sources, json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False),
                   tuple(witnesses))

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


def intent_schema(*, features=False, automatic=False):
    """Compact wire grammar shared by graph and Python. The host checks each variant."""
    vector = {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3}
    automatic = automatic and features
    point = {**vector, "type": ["array", "string"]} if features else vector
    if automatic:
        point = {"type": "string", "pattern": "^(auto|@.+)$"}
    positive = {"type": "number", "minimum": MIN_RADIUS}
    directions = {"type": "array", "items": {"type": "string", "enum": list(AXES)}, "maxItems": len(AXES)}
    fields = {
        "material": directions, "clear": directions, "backed": {"type": "boolean"},
        "at": point, "to": point, "min": vector, "max": vector,
        "axis": {"type": "string", "enum": list(AXES)}, "radius": positive, "gap": positive,
    }
    # Keep the creation schema small. Several probes have identical inputs.
    groups = {}
    for kind, keys in _FIELDS.items():
        if automatic:
            if kind == "bounds":
                continue
            keys = keys - {"radius"}
        groups.setdefault((tuple(sorted(keys)), automatic and kind == "clear_path"), []).append(kind)
    variants = []
    for (allowed, _), kinds in groups.items():
        optional = {"at", "to", "backed"} if automatic else {"radius", "backed"}
        if automatic and "clear_path" in kinds:
            # A straight path needs a declared direction. Two samples from
            # the center of a single empty region cannot establish one.
            optional = set()
        required = [k for k in allowed if k not in optional]
        extra = {} if automatic else {"node": {"type": "string", "maxLength": 64}}
        variants.append({
            "type": "object", "required": ["kind", *required], "additionalProperties": False,
            "properties": {"kind": {"type": "string", "enum": kinds},
                           **{k: fields[k] for k in allowed}, **extra},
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
solids:final connected solid count after all Booleans}. Follow the check policy below.
Cover functional structure. Choose reasonable optional sizes as assumptions.
Only count material solids. Never change criteria after building.
Publish one complete result. Checks cover only the listed relations."""

CONCEPT_GUIDE = """Design a usable, recognisable first version. Infer the essential functions from the request.
Explain the essential parts, how they work together and their proportions in short assumptions.
Choose coherent editable sizes. Use the minimum features needed for the silhouette and functions.
Avoid optional details. Do not claim performance, safety or manufacturability.
Prefer a profile for changing sections, cut with keep_clear for a recess that must stay empty,
add_arch for a raised loop with clear space between two contacts. Use only what the design needs.
Check the axis and anchor of each part. Seat each intended contact inside material.
With apply_features give assumptions and solids. For functional openings include intent.openings:
[{node:cut or revolve id,axis:outward signed direction,kind:"recess" or "through"}].
A recess needs material behind it. Through requires clear access both ways. Declare these functions
independently of how you construct them. Omit openings if none. The host locks checks before building.
Do not add coordinates or intent.checks for apply_features."""

RELATION_GUIDE = """For apply_features declare relationships only. Omit at and to for host sampling
before building. Example checks: [{"kind":"filled"},{"kind":"connected"}].
Optionally select a specific region with at or to: "@id" for a retained feature or cutting tool,
"@id[0]" for an instance or "@id.min.Z" for a retained end (min/max and X/Y/Z).
For a clear_path supply two opposite selectors such as "@id.min.X" and "@id.max.X".
No XYZ, bounds or radii in these graph checks. Keep chosen sizes in the plan and assumptions."""

POINT_GUIDE = """In apply_features, at and to may use "auto" or "@id" for host sampling from the original
retained feature or cutting tool. Use literal world XYZ mm for explicit locations.
bounds(min,max) uses literal corners. Only add a radius when required. The entire ball must fit."""

CHECK_GUIDE = """Check kinds: filled or void for material or air. Use open_void for air connected to the
exterior, sealed_void only for required isolation. Hollow alone does not imply a seal.
opening with signed axis requires four transverse walls and an exit. backed=true adds a rear wall.
clear_path or material_path tests the entire segment between the at and to endpoints in air or solid,
sections with material and clear signed axis lists ([] if unused) for rays starting in air,
connected for two regions of one solid, separated with gap for separate solids.
Signed axes are +X,-X,+Y,-Y,+Z,-Z. execute_code checks require literal interior XYZ in at
and also to for pairs. Put both path endpoints strictly inside the model bounding box.
No automatic sampling in Python."""
