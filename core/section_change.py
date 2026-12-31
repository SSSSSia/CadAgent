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
    return Authority(anchor, member, bool(fixed))
