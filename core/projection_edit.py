"""A signed length revision, grounded in two explicit lengths and an unchanged section."""
from __future__ import annotations

from dataclasses import dataclass
import math
import re

# Only a complete, unqualified revision can authorize a local change. No
# inferring an old length, world axis or omitted unit conversion from a plan.
_NUMBER = r"(?:\d{1,7}(?:\.\d{1,8})?|\.\d{1,8})"
_AXIS = r"(?P<sign>[+＋\-−－])\s*(?P<axis>[XYZ])"
_OLD = rf"(?P<old>{_NUMBER})\s*(?P<old_unit>mm|毫米)?"
_NEW = rf"(?P<new>{_NUMBER})\s*(?P<new_unit>mm|毫米)?"
_ZH = re.compile(
    r"(?:请)?(?:仅|只)?(?:将|把)?(?:该|当前|这个|原有)?"
    r"(?:特征|凸出部分|外伸段|伸出段|延伸段|凸起|凸台)?\s*(?:沿|朝|向)\s*"
    + _AXIS + r"\s*(?:轴|方向)?的?\s*(?:伸出|外伸|延伸|凸出|突出)(?:长度|距离|量)"
    r"\s*(?:从|由)\s*" + _OLD + r"\s*(?:改为|改成|调整为|修改为|变为|改到)\s*" + _NEW
    + r"\s*[,，。;；]\s*(?:(?:其余|其他|其它)(?:部分|特征|尺寸|几何)?(?:均|全部)?(?:保持)?不变|"
    r"保持(?:其余|其他|其它)(?:部分|特征|尺寸|几何)?不变|"
    r"保持(?:根部位置|根部|起始面|基面|截面|原主体|主体|其余部分|横截面)"
    r"(?:(?:、|和|及|与)(?:根部位置|根部|起始面|基面|截面|原主体|主体|其余部分|横截面))*不变)\s*[.。]?",
    re.I)
_EN = re.compile(
    r"(?:please\s+)?(?:only\s+)?(?:change|resize|adjust)\s+(?:only\s+)?(?:the\s+)?"
    r"(?:projection|extension|protrusion)(?:\s+length)?\s+(?:along|toward|in)\s+" + _AXIS
    + r"\s+from\s+" + _OLD + r"\s+to\s+" + _NEW
    + r"\s*[,.;]\s*(?:keep|leave)\s+(?:everything else|the rest|all other geometry|"
      r"the base and (?:cross[- ]?)?section)\s+unchanged[.]?", re.I)


@dataclass(frozen=True)
class ProjectionChange:
    axis: str
    sign: int
    old: float
    new: float

    @property
    def boundary(self):
        return "max" if self.sign > 0 else "min"


def projection_change(text):
    text = text.strip()
    if len(text) > 240:
        return
    match = _ZH.fullmatch(text) or _EN.fullmatch(text)
    if match:
        old, new = float(match["old"]), float(match["new"])
        if (all(.001 <= v <= 1e6 for v in (old, new))
                and not math.isclose(old, new, abs_tol=1e-6, rel_tol=0)):
            return ProjectionChange(match["axis"].upper(), 1 if match["sign"] in "+＋" else -1, old, new)
