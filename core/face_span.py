"""Recognize an absolute starting face and an explicitly directed extrusion."""
from __future__ import annotations

import re

from core.explicit_dimensions import (
    _END_UNIT, _POINT, _SENTENCE, _VALUE, _ambiguous, _factor, global_length_scale, measurements,
)

_SIGN = r"(?:[正负+\-−]|positive|negative)"
_SPAN = re.compile(
    r"(?P<face>起始端面|起始面|起始端|首端面|顶面|底面|[上下](?:端面|表面)|端面|"
    r"\b(?:start(?:ing)?(?:[ -]end)?|bottom|top)[ -]face)\s*的?\s*"
    r"(?P<center>圆心|中心点?|(?:circle |circular )?cent(?:er|re))\s*"
    r"(?:的?(?:世界|全局)?\s*(?:XYZ\s*)?坐标)?\s*(?:位于|在|是|为|[:：=]|(?:is )?at|is)?\s*"
    r"(?:(?:世界|全局)\s*(?:XYZ\s*)?坐标(?:系)?|world coordinates)?\s*"
    rf"(?P<point>{_POINT})\s*[,，、]?\s*"
    r"(?:(?:沿着?|向|朝向?)|(?P<english>extends?|extending|extrudes?)\s+(?:in|along)(?:\s+the)?)\s*"
    r"(?:(?:世界|全局)(?:坐标系?)?|world|global)?\s*"
    rf"(?P<before>{_SIGN})?\s*(?P<axis>[XYZ])\s*(?:轴|axis)?\s*"
    rf"(?P<after>{_SIGN})?\s*(?:方向|向|direction)?\s*"
    r"(?(english)(?:by\s+)?|(?:延伸|拉伸|挤出)\s*(?:长度)?\s*(?:为|[:：=])?\s*)"
    rf"(?P<length>{_VALUE})", re.I,
)
_EXCLUDED = re.compile(
    r"禁止|不|勿|别|拒绝|相对|局部|倾斜|偏移|平移|旋转|移动|切削|切除|"
    r"延伸|拉伸|挤出|(?:终止|末|尾|另一|终|结束)\s*$|"
    r"\b(?:local|relative|tilted|move|rotate|cut|offset|never|avoid|don't|extend|extrude)\b", re.I,
)


def face_spans(text):
    """Yield exact quote spans and signed distances in world millimetres."""
    default = global_length_scale(text)
    if default is None:
        return
    offset = 0
    for boundary in _SENTENCE.finditer(text + "\n"):
        sentence = text[offset:boundary.start()]
        for m in _SPAN.finditer(sentence):
            tail = sentence[m.end():].lstrip()
            if (_ambiguous(sentence, m) or _EXCLUDED.search(sentence[:m.start()]) or _EXCLUDED.search(tail)
                    or tail and not tail.startswith(("，", ",", "、"))
                    or re.search(r"左右|约|或|[±~～]", tail)
                    or re.search(r"立方|cubic|³|\^\s*3|(?:m|米)3", m[0], re.I)):
                continue
            if {"(": ")", "（": "）", "[": "]"}[m["point"][0]] not in m["point"]:
                continue
            if bool(m["before"]) == bool(m["after"]):
                continue  # Missing or competing signs.
            positive = (m["before"] or m["after"]).lower() in ("正", "+", "positive")
            axis = m["axis"].upper()
            face = m["face"].lower()
            if face.startswith(("底", "下", "bottom")) and not (axis == "Z" and positive):
                continue
            if face.startswith(("顶", "上", "top")) and not (axis == "Z" and not positive):
                continue
            suffix = _END_UNIT.search(m["point"])
            scale = _factor(suffix[1]) if suffix else default
            point = [v if unit else v * scale for _, _, v, unit in measurements(m["point"])]
            lengths = measurements(m["length"])
            if len(point) != 3 or len(lengths) != 1 or not all(abs(v) < 1e15 for v in point):
                continue
            _, _, length, unit = lengths[0]
            distance = length if unit else length * default
            if not 0 < distance < 1e15:
                continue
            yield offset + m.start(), offset + m.end(), {
                "kind": "face_span", "axis": axis, "point": point,
                "distance": distance if positive else -distance,
                "circular": m["center"].lower().startswith(("圆心", "circ")),
            }
        offset = boundary.end()
