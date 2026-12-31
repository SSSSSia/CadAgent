"""Narrow authorization for local straight-cut changes.

Measurement accepts a wider vocabulary. Automatic edits require a complete,
single operation, with no unseen verbs, objects, exclusions or extra numbers.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

from core.section_requirements import (
    _EQ, _LANDMARK, _OFFSET, _OPTION, _WIDTH, parse,
)

_REFERENCE = re.compile(
    r"以(?:第([一二三四五六七八1-8])(?:处|道|条|个)?(?:槽|缺口|切口)?|([左右])(?:边|侧)?(?:的)?槽?)为准|"
    r"(?:保持)?第([一二三四五六七八1-8])(?:处|道|条|个)(?:槽|缺口|切口)?(?:保持)?(?:不动|不改|不变)")
_KEEP = re.compile(
    r"(?:其余|其他|其它|剩余)(?:部分|尺寸|形状|几何|特征)?(?:均|全部|都)?(?:保持)?(?:不变|不动|不改|原样)|"
    r"(?:保持|保留)(?:其余|其他|其它)(?:部分|尺寸|形状|几何|特征)?(?:不变|不动|不改|原样)|"
    r"\b(?:keep|leave) (?:everything else|the rest|all other geometry) (?:unchanged|intact)\b", re.I)
_FIXED = re.compile(
    r"(?:保持|保留)?(中心(?:线|位置)?|中线|左(?:边界|边缘|边)|右(?:边界|边缘|边))(?:保持)?(?:不变|不动|不改)")
_NOUN = re.compile(
    r"(?:(?:第?[一二两三四五六七八1-9](?:道|个|条|处)?|[左右两](?:侧|边)?的?)?(?:矩形|直|长)?"
    r"(?:凹槽|槽|切口|缺口|切除区)|(?:第?[一二两三四五六七八1-9])处)|"
    r"\b(?:(?:the|two|both|three|first|second|third|left|right|straight|rectangular|[1-9])\s+)*"
    r"(?:slots?|grooves?|notches|notch|cutouts?)\b", re.I)
_WORD = re.compile(
    r"(?:请|仅|只|需|帮我|把|将|让|该|修改|调整|设置|设|变|改|调|的|为|到|成|都|均|要|各|和|与|并|"
    r"宽度|固定|沿|方向|[XYZ]|向|轴|底面|顶面|上表面|下表面|这|当前|现有|原有|[，。、,.；;\s])|"
    r"\b(?:please|only|change|set|adjust|resize|make|to|of|the|each|both|and|have)\b", re.I)


@dataclass(frozen=True)
class Authority:
    anchor: str = "center"
    reference: int = 0
    explicit_anchor: bool = False
    side_reference: bool = False


def authority(text, spec):
    """Match only an already grounded, unqualified edit. No material is inferred here."""
    if not text or len(text) > 240 or set(spec) - {
            "kind", "count", "index", "width", "equal", "positions", "datum", "relative", "axis", "face"}:
        return
    parsed = parse(text)
    if not parsed or parsed.row["kind"] != "cut_section":
        return
    if {k: v for k, v in parsed.row.items() if k != "source"} != spec:
        return
    if not ("width" in spec or "positions" in spec or spec.get("equal")):
        return
    references = list(_REFERENCE.finditer(text))
    fixed = list(_FIXED.finditer(text))
    if len(references) > 1 or len(fixed) > 1:
        return
    member = 0
    side = None
    if references:
        if not spec.get("equal") or "width" in spec or "positions" in spec:
            return
        first, side, last = references[0].groups()
        if side:
            if spec.get("count") != 2 or spec.get("axis", "X") != "X":
                return
            member = 1 if side == "左" else 2
        else:
            name = first or last
            member = int(name) if name.isdigit() else 1+"一二三四五六七八".index(name)
    anchor = "center"
    if fixed:
        if "positions" in spec:
            return
        anchor = {"左": "min", "右": "max"}.get(fixed[0][1][0], "center")
        if anchor != "center" and spec.get("axis", "X") != "X":
            return
    # Remove only recognized complete local phrases. An unrecognized word
    # (including requests for a decorative feature) disables the shortcut.
    tail = text
    if _OPTION.search(text):
        tail = re.sub(r"^(?:这)?两(?:条|道|个)?(?:槽|切口|缺口)(?=允许|可以|不必|不要求|无需)", "", text)
    for pattern in (_KEEP, _FIXED, _REFERENCE, _OPTION, _OFFSET, _LANDMARK, _WIDTH, _EQ):
        tail = pattern.sub(" ", tail)
    tail, nouns = _NOUN.subn(" ", tail)
    if nouns != 1 or _WORD.sub("", tail):
        return
    return Authority(anchor, member, bool(fixed), bool(side))


# A relative move has no absolute target until the unmodified document is
# measured. The ordering axis and the signed direction must refer to the same
# coordinate. A comparative ("larger") requires exactly two possibilities.
_SHIFT = re.compile(
    r"(?:请)?(?:仅|只)?(?:把|将)?(?:当前|原有|现有)?\s*"
    r"(?:(?:沿)?(?P<rank_axis>[XYZ])\s*(?:坐标|方向|向|轴)?\s*(?P<rank>较大|较小|最大|最小)"
    r"(?:的)?(?:那|这)?(?:一)?(?:条|道|个|处)?|"
    r"第\s*(?P<ordinal>[一二三四五六七八]|[1-9]|[12]\d|3[0-2])\s*(?:条|道|个|处))"
    r"(?:直|矩形)?(?:槽|切口|缺口|切除区|凹口|直通道)\s*"
    r"(?:沿着?|朝|向|往)\s*(?:世界|全局)?\s*(?:(?P<sign>[正负+＋\-−－])\s*(?P<front>[XYZ])|"
    r"(?P<back>[XYZ])\s*(?:轴)?\s*(?P<suffix>[正负+＋\-−－]))\s*(?:轴|方向|向)?\s*"
    r"(?:平移|移动)\s*(?P<distance>(?:\d{1,7}(?:\.\d{1,8})?|\.\d{1,8})\s*"
    r"(?:mm|cm|毫米|厘米|微米|英寸|inch)?)", re.I)


@dataclass(frozen=True)
class Motion:
    axis: str
    distance: float
    rank: str
    ordinal: int

    def target(self, layout):
        if layout is None or "XYZ"[layout.width] != self.axis:
            raise ValueError("Unresolved axis")
        count = len(layout.regions)
        if self.rank and (count < 2 or self.rank.startswith("较") and count != 2):
            raise ValueError("Ambiguous ordering")
        index = self.ordinal or (count if self.rank.endswith("大") else 1)
        if not 1 <= index <= count:
            raise ValueError("Missing region")
        value = sum(layout.span(index-1))/2 + self.distance
        return dict(kind="cut_section", axis=self.axis, count=count, index=index,
                    datum="center", positions=[value])


def motion(text):
    from core.explicit_dimensions import measurements
    if not text or len(text) > 180:
        return
    text = text.strip(" 。.")
    match = _SHIFT.match(text)
    if not match:
        return
    tail = text[match.end():].strip("，,；; ")
    if not (_KEEP.fullmatch(tail) if tail else re.match(r"(?:请)?(?:只|仅)", text)):
        return
    axis = (match["front"] or match["back"]).upper()
    if match["rank_axis"] and match["rank_axis"].upper() != axis:
        return
    sign = -1 if (match["sign"] or match["suffix"]) in "负-−－" else 1
    distance = measurements(match["distance"])[0][2]
    if not .001 <= distance <= 1e6:
        return
    order = match["ordinal"] or "0"
    return Motion(axis, sign*distance, match["rank"] or "",
                  int(order) if order.isdigit() else 1+"一二三四五六七八".index(order))
