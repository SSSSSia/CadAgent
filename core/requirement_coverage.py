"""Conservative source coverage for a measured creation or a protected edit.

Offsets always refer to the original request. Model-proposed source strings
locate a candidate phrase, but never authorize deleting the entire quotation.
"""
from __future__ import annotations

import math
import re

from core.bore_edit import single_bore_edit
from core.design_checks import _close
from core.design_preservation import _target_ids
from core.design_requirements import BORE_PHRASE, _PCD, _QUANTITY, _count_value, preserved_bore_references
from core.explicit_dimensions import (
    _DEFAULT_UNIT, _LENGTH, _VALUE, bore_positions, extract_explicit, global_length_scale,
    length_mm, measurements,
)
from core.face_span import face_spans
from core.material_requirements import material_constraints
from core.pattern_dimensions import pattern_positions

_PUNCT = " \t\r\n，,。；;、.:：!！"
_INTRO = re.compile(
    r"(?:请|帮我)?\s*(?:创建|新建|生成|建立|建|制作|画|绘制|做)?\s*(?:一个|一块|一段)?|"
    r"(?:please\s+)?(?:make|create|build|draw)(?:\s+(?:a|an|the))?", re.I,
)
_SIZE_HEADER = re.compile(r"(?:整体)?尺寸\s*(?:按\s*X\s*、?\s*Y\s*、?\s*Z\s*)?(?:为|是)?", re.I)
_OUTER = re.compile(
    rf"(?:外径|外直径|直径)\s*(?:为|=)?\s*(?P<diameter>{_VALUE})"
    r"(?:\s*[,，、]\s*轴线平行于(?:世界)?\s*(?P<axis>[XYZ])\s*轴)?"
    r"(?:的?(?P<solid>实心)?圆柱体?)?", re.I,
)
_EDIT_PREFIX = re.compile(r"(?:请\s*)?(?:只|仅|仅仅)?(?:把|将)?\s*(?:(?:这块|这件)?(?:板|零件|实体)的)?")
_KEEP = re.compile(
    r"(?:孔位(?:置)?\s*(?:和|及|、)\s*)?(?:其[他它余]|剩余)(?:部分|尺寸|特征)?(?:都|均)?"
    r"(?:保持|维持)?(?:不变|原样)",
)
_GROUP_EDIT = re.compile(
    rf"(?P<n>{_QUANTITY})\s*(?P<hole>通孔|贯穿孔|盲孔)的?\s*(?P<field>直径|孔径|深度?)"
    rf"\s*(?:改为|改成|调到|设为|调整为)\s*(?P<value>{_VALUE})", re.I,
)
_PITCH = re.compile(
    rf"(?:沿\s*(?P<axis>[XYZ])\s*(?:轴|方向)\s*)?(?:在|沿)?\s*"
    rf"(?:(?:{_PCD})\s*(?:为|=)?\s*(?P<after>{_VALUE})|"
    rf"(?:直径|[φø⌀])\s*(?P<before>{_VALUE})\s*的?\s*(?:分布圆|节圆|孔距圆|圆周))"
    r"\s*上?\s*(?:均布|均匀分布|等角分布)\s*", re.I,
)


def _mm(source, scale):
    _, _, value, unit = measurements(source)[0]
    return length_mm(value, unit, scale)


def _quantity(raw):
    return _count_value(raw[:-1].strip())


def stock_kind(snapshot):
    """The outer dimensions alone do not establish a box or a full cylinder."""
    if snapshot.get("unsupported") != [] or snapshot.get("solid_count") != 1:
        return None
    holes = snapshot["holes"]
    if snapshot.get("hole_count") != len(holes) or any(h["through"] is None or not h["steps"] for h in holes):
        return None
    filled = snapshot["volume"] + math.pi * math.fsum(r*r*d for h in holes for r, d in h["steps"])
    sizes = {a: hi - lo for a, (lo, hi) in snapshot["bounds"].items()}
    if set(sizes) != set("XYZ") or min(sizes.values()) <= 0 or filled <= 0:
        return None
    if math.isclose(filled, math.prod(sizes.values()), rel_tol=0, abs_tol=1e-4):
        return "box"
    axis = snapshot.get("full_cylinder_axis")
    if axis in sizes:
        a, b = [s for k, s in sizes.items() if k != axis]
        if (math.isclose(a, b, abs_tol=1e-6)
                and math.isclose(filled, math.pi*a*b*sizes[axis]/4, rel_tol=0, abs_tol=1e-4)):
            return "cylinder"
    return None


def _pitch_evidence(phrase, row, scale, snapshot, directed_axis):
    """Bind a complete circular layout and a distinct group in the live inventory.

    A pitch diameter alone can fit an offset circle or a different direction.
    Without a separately stated hole axis, require a directed cylindrical stock.
    Never infer a starting angle or treat extra prose as part of the layout.
    """
    pitch = _PITCH.match(phrase)
    if not pitch or _mm(pitch["before"] or pitch["after"], scale) != row.get("pcd"):
        return False
    bore = BORE_PHRASE.fullmatch(phrase[pitch.end():])
    if (not bore or not bore["n"] or bool(bore["before"]) == bool(bore["after"])
            or any(bore[k] for k in ("axis", "entry", "face", "locator", "depth", "flat"))
            or bore["passage"] == "盲孔" or row.get("through") is not True or row.get("uniform") is not True
            or row.keys() - {"kind", "source", "pcd", "uniform", "count", "diameter", "through", "axis"}):
        return False
    count = _quantity(bore["n"])
    axis = pitch["axis"].upper() if pitch["axis"] else None
    if (axis != row.get("axis") or count < 3 or count != row.get("count")
            or _mm(bore["before"] or bore["after"], scale) != row.get("diameter")):
        return False
    axis = axis or directed_axis
    if not axis:
        return False
    # Reuse the same distinct-group, pitch, spacing and centre checks as
    # protected edits. No matching against the rendered measurement string.
    ids = _target_ids(snapshot, dict(row, axis=axis, centered=True))
    if len(ids) != count:
        return False
    lo, hi = snapshot["bounds"][axis]
    k = "XYZ".index(axis)
    return all(_close(snapshot["holes"][i]["depth"], hi - lo)
               and _close(snapshot["holes"][i]["center"][k], (lo + hi) / 2) for i in ids)


def _drill(text, row, start, end, scale, material, snapshot, directed_axis):
    """Validate the entire feature phrase and each independently derived location."""
    if "pcd" in row:
        return _pitch_evidence(text[start:end].strip(_PUNCT), row, scale, snapshot, directed_axis)
    points = row.get("positions")
    located = False
    if points:
        layout = pattern_positions(text, row.get("axis"), row.get("count"))
        candidates = list(bore_positions(text))
        if layout:
            candidates.append(layout)
        for left, right, locations in candidates:
            if start <= left and right == end and locations == points:
                located = True
                end = left
                if layout and left == layout[0] and text[left-1:left] == "用":
                    end -= 1
                break
    match = BORE_PHRASE.fullmatch(text[start:end].strip(_PUNCT))
    if not match or bool(match["before"]) == bool(match["after"]):
        return False
    if _mm(match["before"] or match["after"], scale) != row.get("diameter"):
        return False
    if (match["passage"] != "盲孔") is not row.get("through"):
        return False
    if match["n"] and _quantity(match["n"]) != row.get("count"):
        return False
    if match["axis"] and match["axis"].upper() != row.get("axis"):
        return False
    if not row["through"] and not match["depth"]:
        return False
    if match["depth"] and (row["through"] or _mm(match["depth"], scale) != row.get("depth")):
        return False
    if match["entry"] or match["face"]:
        side = "max" if (match["entry"] or match["face"]) == "顶面" else "min"
        if row.get("entry", {}).get("side") != side or row.get("axis") != "Z":
            return False
    if match["flat"] and not material:
        return False  # The depth alone cannot certify a flat floor.
    if match["locator"] and not row.get("centered"):
        return False
    if match["locator"] == "同轴":
        axis = snapshot.get("full_cylinder_axis")
        if not axis or len(snapshot["holes"]) != 1 or snapshot["holes"][0]["axis"] != axis:
            return False
    return bool(located or row.get("centered"))


def _interval(text, quote):
    if not quote or text.count(quote) != 1:
        return None
    start = text.index(quote)
    return start, start + len(quote)


def _gap(text, start, end):
    raw = text[start:end]
    clean = raw.strip(_PUNCT)
    if clean:
        left = start + len(raw) - len(raw.lstrip(_PUNCT))
        return {"start": left, "end": left + len(clean)}


def _gaps(text, spans, stock):
    """Allow structural grammar between evidence spans, never a second instruction."""
    last, first = 0, True
    missing = []
    for start, end, kind in sorted(spans) + [(len(text), len(text), "")]:
        if start > last and (gap := _gap(text, last, start)):
            part = text[gap["start"]:gap["end"]]
            if kind in ("extent", "center"):
                if kind == "center" and part.endswith("整体"):
                    part = part[:-2].rstrip(_PUNCT)
                if kind == "extent" and (size := _SIZE_HEADER.search(part)) and size.end() == len(part):
                    part = part[:size.start()].rstrip(_PUNCT)
            if stock == "box" and kind in ("extent", "center"):
                part = re.sub(r"长方体板?$", "", part).rstrip(_PUNCT)
            if stock == "cylinder" and part in ("的圆柱", "的圆柱体"):
                part = ""
            if (not first and kind in ("min", "max", "center") and part in ("的零件", "的实体", "的模型")
                    and re.search(r"[，,。；;、]", text[gap["end"]:start])):
                part = ""
            if not kind and (suffix := re.match(r"的(?:实体|零件|模型)[。；;，,]\s*", part)):
                gap = _gap(text, gap["start"] + suffix.end(), gap["end"])
                part = text[gap["start"]:gap["end"]] if gap else ""
            if (part and not (first and _INTRO.fullmatch(part))
                    and not (not kind and part in ("的实体", "的零件", "的模型"))
                    and not (kind == "bore_group" and part in ("的实体", "的零件"))
                    and not (kind == "solid_count" and part == "整体为")):
                missing.append(gap)
        last = max(last, end)
        if kind != "unit":
            first = False
    return missing


def creation_coverage(text, rows, snapshot):
    """Return uncovered ranges, unbound row indices and sufficient geometric scope."""
    from core.operation_contract import construction
    contract = construction(text)
    if contract and rows == contract.rows:
        # Exact local roles and quotes, including relational obligations.
        # completion_coverage still requires a fresh pass on every row.
        return [], [], True
    scale = global_length_scale(text)
    spans, unbound = [], []
    stock = stock_kind(snapshot)
    local = extract_explicit(text)
    # A single measured axis may share the same source as two missing axes.
    for fact in local:
        if fact in rows and all(item in rows for item in local if item["source"] == fact["source"]):
            if span := _interval(text, fact["source"]):
                spans.append((*span, fact["kind"]))
    for start, end, fact in face_spans(text):
        if dict(fact, source=text[start:end]) in rows:
            spans.append((start, end, "face_span"))
    axis = snapshot.get("full_cylinder_axis") if stock == "cylinder" else None
    # An outer diameter and a bound on that same axis establish direction,
    # but a bound alone cannot stand in for the full axial length.
    directed_axis = None
    if axis and any(r["kind"] == "outer_diameter" for r in rows) and any(
            r.get("axis") == axis and r["kind"] in ("min", "max", "end_centers", "face_span")
            for r in rows):
        directed_axis = axis
    material = material_constraints(text, measurements(text))
    regions = []
    if material and material[0] in rows:
        regions = material[0]["regions"]
        for quote in material[2]:
            if span := _interval(text, quote):
                spans.append((*span, "material"))
    for i, row in enumerate(rows):
        kind = row["kind"]
        if kind == "material" and regions:
            continue
        if kind == "cut_section":
            from core.section_requirements import parse
            section = parse(text)
            if section and section.row == row:
                # The reading is bound to its source, but the surrounding
                # prose may include separate obligations. Never cover it all.
                continue
        span = _interval(text, row["source"])
        if span and (*span, kind) in spans and row in local:
            continue
        if kind == "face_span" and span and (*span, kind) in spans:
            continue
        if (kind == "bore_group" and span and scale
                and _drill(text, row, *span, scale, regions, snapshot, directed_axis)):
            spans.append((*span, kind))
            continue
        if kind == "outer_diameter" and span and scale and stock == "cylinder":
            match = _OUTER.fullmatch(row["source"])
            if (match and _mm(match["diameter"], scale) == row.get("value")
                    and (not match["axis"] or match["axis"].upper() == snapshot["full_cylinder_axis"])
                    and (not match["solid"] or not snapshot["holes"])):
                spans.append((*span, kind))
                continue
        unbound.append(i)
    kinds = {kind for _, _, kind in spans}
    extents = {row["axis"] for row in rows if row["kind"] == "extent"}
    # Three matching lengths alone could admit an unexpected cut or a hollow
    # body. Outside the full material comparison, require reconstructed stock
    # and account for every bore. A diameter alone cannot justify extra steps.
    expected_bores = sum(row.get("count", len(row.get("positions", ())) or 1)
                         for row in rows if row["kind"] == "bore_group")
    stock_covered = (stock and snapshot["hole_count"] == expected_bores
                     and all(len(hole["steps"]) == 1 for hole in snapshot["holes"]))
    axial = directed_axis in extents or any(
        r["kind"] in ("face_span", "end_centers") and r.get("axis") == axis for r in rows)
    scope = bool(regions or stock_covered and (
        extents == set("XYZ") or "outer_diameter" in kinds and axial))
    spans.extend((*m.span(), "unit") for m in _DEFAULT_UNIT.finditer(text) if scale)
    return _gaps(text, spans, stock), unbound, scope


def _group_change(text, match, before):
    through = match["hole"] != "盲孔"
    count = _quantity(match["n"])
    field = "depth" if "深" in match["field"] else "diameter"
    scale = global_length_scale(text)
    # A bare count cannot identify a subset of a larger or uncertain inventory.
    if (not scale or not count or through and field == "depth" or before.get("unsupported")
            or any(h.get("through") is None for h in before["holes"])
            or sum(h["through"] is through for h in before["holes"]) != count):
        return None
    values = measurements(match["value"])
    if len(values) != 1:
        return None
    _, _, amount, unit = values[0]
    if unit and not re.fullmatch(_LENGTH, unit, re.I):
        return None
    value = length_mm(amount, unit, scale)
    if 0 < value < 1e15:
        return dict(kind="bore_group", through=through, count=count, **{field: value})


def explicit_group_edit(text, before):
    """Bind a complete count/field request against the pre-edit inventory only."""
    match = _GROUP_EDIT.search(text)
    if not match or not before or "holes" not in before:
        return None
    change = _group_change(text, match, before)
    if change:
        row = dict(change, source=match[0])
        if edit_coverage(text, row, change, before) == ([], True):
            return row


def edit_coverage(text, row, change, before):
    """A single independently verified edit may stand alone on a live baseline."""
    if any(row.get(k) != v for k, v in change.items()):
        return [{"start": 0, "end": len(text)}], False
    if edit := single_bore_edit(text):
        if (("圆柱" in text and stock_kind(before) != "cylinder")
                or ("长方体" in text and stock_kind(before) != "box")):
            return [{"start": 0, "end": len(text)}], False
        return [], edit == dict(change, source=row["source"])
    span = _interval(text, row["source"])
    if not span:
        return [{"start": 0, "end": len(text)}], False
    start, end = span
    missing = []
    if not _EDIT_PREFIX.fullmatch(text[:start].strip(_PUNCT)):
        missing.append(_gap(text, 0, start))
    tail = text[end:].strip(_PUNCT)
    if "孔位" in tail and not before["holes"]:
        missing.append(_gap(text, end, len(text)))
    elif tail and not _KEEP.fullmatch(tail):
        # This local parser requires a complete, unchanged noun list.
        if not any(text[a:b].strip(_PUNCT) == tail for (a, b), *_ in preserved_bore_references(text)):
            missing.append(_gap(text, end, len(text)))
    valid = False
    if row["kind"] == "extent":
        valid = row in extract_explicit(text) and row == dict(change, source=row["source"])
    elif row["kind"] == "bore_group" and (m := _GROUP_EDIT.fullmatch(row["source"])):
        valid = change == _group_change(text, m, before)
    if not valid:
        missing.append(_gap(text, start, end))
    return [g for g in missing if g], valid
