"""A positive material envelope and its explicit local features, in world mm.

Only local, bounded parsers can introduce these records. Persisted records
are validated again before any call to the geometry kernel.
"""
from __future__ import annotations

import math
import re

from core.explicit_dimensions import _VALUE, global_length_scale, length_mm, measurements
from core.planar_profile import validate_profile
from core.profile_dimensions import profile_spans
from core.region_dimensions import _FACE, _aligned, _face, region_spans

_AXES = "XYZ"
_LIMIT = 16
_BASES = ("prism", "box", "revolution")


def _length(x):
    return type(x) in (int, float) and abs(x) < 1e15 and math.isfinite(x)


def _xyz(p):
    return isinstance(p, list) and len(p) == 3 and all(map(_length, p))


def revolution_section(region):
    """Project a world meridian to signed radius and axial distance."""
    axis = _AXES.index(region["axis"])
    origin = region["origin"]
    points = region["vertices"]
    radial = [i for i in range(3) if i != axis and any(p[i] != origin[i] for p in points)]
    if len(radial) != 1:
        raise ValueError("The meridian must contain its axis in a principal plane")
    j = radial[0]
    radii = [p[j] - origin[j] for p in points]
    if min(radii) < 0 < max(radii):
        raise ValueError("The section crosses the axis")
    return [[r, p[axis] - origin[axis]] for p, r in zip(points, radii)]


def _valid_region(r):
    if not isinstance(r, dict):
        return False
    kind = r.get("type")
    if kind == "box":
        return (set(r) - {"operation"} == {"type", "low", "high"}
                and ("operation" not in r or r["operation"] == "cut")
                and _xyz(r["low"]) and _xyz(r["high"])
                and all(x < y for x, y in zip(r["low"], r["high"])))
    if kind == "cylinder":
        return (set(r) - {"operation"} == {"type", "start", "end", "radius"}
                and ("operation" not in r or r["operation"] == "cut")
                and _xyz(r["start"]) and _xyz(r["end"]) and _length(r["radius"])
                and r["radius"] > 0 and math.dist(r["start"], r["end"]) > 1e-5)
    if r.get("axis") not in tuple(_AXES):
        return False
    a = r["axis"]
    k = _AXES.index(a)
    if kind in ("prism", "revolution"):
        points = r.get("vertices")
        if (not isinstance(points, list) or not 3 <= len(points) <= 128
                or any(not _xyz(p) for p in points)):
            return False
        if kind == "prism" and (set(r) != {"type", "vertices", "axis", "distance"}
                                or not _length(r["distance"]) or not r["distance"]
                                or any(p[k] != points[0][k] for p in points)):
            return False
        if kind == "revolution" and (set(r) != {"type", "vertices", "axis", "origin", "angle"}
                                     or not _xyz(r["origin"]) or not _length(r["angle"])
                                     or not 0 < abs(r["angle"]) <= 360):
            return False
        try:
            uv = revolution_section(r) if kind == "revolution" else [p[:k] + p[k+1:] for p in points]
            return len(validate_profile(uv)) == len(points)
        except ValueError:
            return False
    if r.get("side") not in ("min", "max"):
        return False
    transverse = set(_AXES) - {a}
    if kind == "pocket":
        return (set(r) == {"type", "axis", "side", "ranges", "depth"}
                and _length(r["depth"]) and r["depth"] > 0
                and isinstance(r["ranges"], dict) and set(r["ranges"]) == transverse
                and all(isinstance(pair, list) and len(pair) == 2 and all(map(_length, pair))
                        and pair[0] < pair[1] for pair in r["ranges"].values()))
    if kind == "boss":
        return (set(r) == {"type", "axis", "side", "position", "diameter", "height"}
                and all(_length(r[f]) and r[f] > 0 for f in ("diameter", "height"))
                and isinstance(r["position"], dict) and set(r["position"]) == transverse
                and all(map(_length, r["position"].values())))
    return False


def valid_material(spec):
    regions = spec.get("regions")
    if (set(spec) != {"kind", "regions"} or spec["kind"] != "material"
            or not isinstance(regions, list) or not 1 <= len(regions) <= _LIMIT
            or not all(map(_valid_region, regions))):
        return False
    # Face-relative features currently require one unambiguous reference block.
    bases = [r for r in regions if r["type"] in _BASES or r["type"] == "cylinder"]
    if not bases or regions[0] != bases[0] or "operation" in regions[0]:
        return False
    if len(bases) == len(regions):
        return True
    if len(bases) != 1 or bases[0]["type"] != "box":
        return False
    lo, hi = bases[0]["low"], bases[0]["high"]
    for r in regions[1:]:
        k = _AXES.index(r["axis"])
        if r["type"] == "pocket":
            if r["depth"] >= hi[k] - lo[k]:
                return False
            ranges = r["ranges"]
        else:
            radius = r["diameter"] / 2
            ranges = {a: (v - radius, v + radius) for a, v in r["position"].items()}
        if not all(lo[_AXES.index(a)] < low < high < hi[_AXES.index(a)]
                   for a, (low, high) in ranges.items()):
            return False
    return True


def material_constraints(text, tokens):
    spans = sorted([*region_spans(text), *profile_spans(text)], key=lambda s: s[0])
    spec = dict(kind="material", regions=[r for _, _, r in spans])
    if not valid_material(spec) or any(a[1] > b[0] for a, b in zip(spans, spans[1:])):
        return None
    remainder = text
    for start, end, _ in reversed(spans):
        remainder = remainder[:start] + " " + remainder[end:]
    # A positive stock operand cannot stand for the whole finished part
    # when subtraction is still described outside the recognized operands.
    # This also applies if the user explicitly leaves cut sizes open.
    if not any(r.get("operation") == "cut" or r["type"] == "pocket" for _, _, r in spans):
        active = re.sub(r"(?:不要|禁止|无需|不需要|不必)\s*(?:加|开|挖|铣|切)[^，。;；,\n]*", "", remainder)
        if re.search(r"槽|切口|缺口|凹口|直通道|切除|减去|扣除|挖掉|掏空|布尔差|差集|"
                     r"\b(?:slots?|channels?|grooves?|notches|notch|cutouts?|subtract)\b", active, re.I):
            return None
    if len(spans) > 1:
        # A list of boxes does not encode a cut or intersection. Do not
        # silently replace an unsupported operation with a union.
        if (re.search(r"求交|交集|交叠|重叠部分|相交部分|切除|减去|差集|扣除|掏空|布尔差|"
                      r"布尔交|挖掉|去掉|不合并|不要|分别生成|独立实体|分离|交运算|减运算", remainder)
                or any(region["type"] in _BASES and not region.get("operation")
                       and not re.search(r"合并|并集|融合|联合|连成|单个实体|添加|增加|加上|加\s|连接成", remainder)
                       for _, _, region in spans[1:])):
            return None
    ids = {i for i, j, *_ in tokens if any(start <= i and j <= end for start, end, _ in spans)}
    if not ids or any(end - start > 4096 for start, end, _ in spans):
        return None
    sources = [text[start:end] for start, end, _ in spans]
    return dict(spec, source=" · ".join(sources)), ids, sources


_ENTRY = re.compile(
    rf"从\s*(?P<axis>[XYZ])\s*[=：:]\s*(?P<at>{_VALUE})\s*的?\s*(?:端面|平面|表面)"
    r"\s*[,，]?\s*(?:沿|向)\s*(?:世界)?\s*(?P<sign>[正负+\-−])?\s*(?P=axis)\s*轴?"
    r"\s*(?P<tail>[正负+\-−])?\s*(?:方向|向)?", re.I,
)
_SAME_AXIS = re.compile(r"(?:与|和|跟)\s*(?:该|上述)?(?:圆柱(?:形)?)?凸台\s*同轴")
_FROM_FACE = re.compile(
    rf"(?:从|在)?\s*(?P<face>{_FACE})\s*(?:上)?\s*"
    r"(?P<direction>(?:往|朝|向)[上下内外])?\s*(?:钻|打|开)", re.I,
)


def _named_entry(group, regions, spans, unknown):
    """Resolve a named opening only from an independent absolute reference."""
    if ("positions" not in group or group.get("through") is not False or "depth" not in group):
        return
    matches = list(_FROM_FACE.finditer(group["source"]))
    if len(matches) != 1:
        return
    match = matches[0]
    axis, side = _face(match["face"])
    if group.get("axis") != axis or not _aligned(match["direction"], axis, side, True):
        unknown.append(group["source"])
    elif len(regions) == 1 and regions[0]["type"] == "box" and not spans:
        bounds = regions[0]["high" if side == "max" else "low"]
        group["entry"] = dict(side=side, value=bounds[_AXES.index(axis)])
    elif not regions and len(spans) == 1 and spans[0]["axis"] == axis:
        start = spans[0]["point"][_AXES.index(axis)]
        bound = max if side == "max" else min
        group["entry"] = dict(side=side, value=bound(start, start + spans[0]["distance"]))
    elif regions or spans:
        unknown.append(group["source"])


def bind_local_bores(text, tokens, groups, material, rows, covered, unknown):
    """Bind references only within one explicit, unambiguous user clause."""
    regions = (material or {}).get("regions", ())
    spans = [r for r in rows if r["kind"] == "face_span"]
    anchors = [r for r in regions if r["type"] == "boss"]
    for group, left, right in groups:
        if _SAME_AXIS.search(group["source"]):
            if (len(anchors) != 1 or group.get("count", 1) != 1
                    or group.keys() & {"center", "centered", "pcd", "uniform"}
                    or group.get("axis", anchors[0]["axis"]) != anchors[0]["axis"]
                    or group.get("positions", [anchors[0]["position"]]) != [anchors[0]["position"]]):
                unknown.append(group["source"])
            else:
                group.update(axis=anchors[0]["axis"], positions=[anchors[0]["position"]], count=1)
        _named_entry(group, regions, spans, unknown)
        for match in _ENTRY.finditer(text, 0, right):
            if match.end() < left and not re.fullmatch(r"\s*(?:钻|开|打)?\s*(?:一个)?\s*", text[match.end():left]):
                continue
            if bool(match["sign"]) == bool(match["tail"]):
                continue
            axis = match["axis"].upper()
            values = measurements(match["at"])
            if (group.get("axis") != axis or len(values) != 1 or not _length(values[0][2])
                    or "positions" not in group or group.get("through") is not False
                    or "depth" not in group or "entry" in group
                    or re.search(r"立方|³|\^|(?:m|米)3", match["at"], re.I)
                    or re.search(r"不要|不从|相对|局部|不是|禁止|勿|约|偏移", re.split(r"[，,。；\n]", text[:match.start()])[-1])):
                continue
            side = "min" if (match["sign"] or match["tail"]) in ("+", "正") else "max"
            _, _, value, unit = values[0]
            group["entry"] = dict(side=side, value=length_mm(value, unit, global_length_scale(text)))
            covered.update(i for i, j, *_ in tokens if match.start() <= i and j <= match.end())
            if match.start() < left:
                group["source"] = text[match.start():left] + group["source"]
            unknown[:] = [s for s in unknown if not (
                s in match[0] and match["at"] in s and text.count(s) == 1)]
