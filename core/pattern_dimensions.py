"""Explicit world-space hole patterns. Never infer a pitch or a rotation axis."""
from __future__ import annotations

import math
import re

from core.explicit_dimensions import _NUM, global_length_scale
from core.region_dimensions import _EQ, _JOIN, _POINT, _SEP, _VAL, _tuple, _values

_PLANES = {"X": "YZ", "Y": "ZX", "Z": "XY"}  # right-handed transverse bases
_KIND = re.compile(r"(圆周|环形|极轴|线性|直线)阵列")
_EXTRA = re.compile(r"(?:首个?|第一(?:个)?)(?:孔|实例)|步进|步长|位移向量|总(?:旋转角|转角|扫角|角)|[左右]手")
_FIRST = re.compile(
    r"(?:排列|排布|布置|分布)?\s*[,，：:]?\s*(?:首个?|第一(?:个)?)(?:孔|实例)(?:的)?"
    r"(?:中心点?|孔心)?(?:位于|在)?(?:世界|全局)\s*"
)
_COORDS = re.compile(
    rf"(?:坐标系?\s*)?(?:按\s*)?(?P<order>[XYZ](?:\s*[,，、/]?\s*[XYZ]){{1,2}})?"
    rf"\s*(?:坐标|位置)?{_EQ}(?P<point>{_POINT}|{_tuple(2)})"
    rf"|(?:坐标)?{_EQ}(?P<a>[XYZ])\s*[=:：]\s*(?P<x>{_VAL}){_SEP}"
    rf"(?P<b>[XYZ])\s*[=:：]\s*(?P<y>{_VAL})", re.I,
)
_STEP = re.compile(
    rf"{_SEP}(?:世界|全局)?(?:步进|步长|相邻(?:孔|实例)的?位移)(?:向量|矢量){_EQ}(?:世界|全局)?\s*"
)
_ROTATION = re.compile(
    rf"{_SEP}绕(?:经过|穿过|通过|过)?(?:世界|全局)(?:坐标|点)?\s*(?P<pivot>原点|{_POINT})"
    rf"\s*的?\s*(?P<sign>[+\-−正负])\s*(?P<axis>[XYZ])\s*轴{_JOIN}"
    rf"(?:按(?:照)?|依据|遵循|依)?右手(?:定则|法则|规则){_JOIN}(?:旋转|转过|按)?"
    rf"总(?:旋转角|转角|扫角|角)度?{_EQ}(?P<angle>{_NUM})\s*(?:°|度){_JOIN}"
    r"(?:(?:等角度?|均匀)(?:排列|分布|排布|布置)|均布)", re.I,
)
_ENDS = re.compile(
    rf"{_JOIN}(?:(?:首末|首尾|起止)(?:两)?(?:孔|实例|端点?)?(?:均|都)?(?:计入(?:总数)?|包含)"
    r"|(?:包含|含|包括)(?:两端|首尾|首末|起点和终点)(?:两孔|端点|孔)?)"
)
_CIRCLE = re.compile(rf"(?:{_JOIN}(?:不重复首(?:孔|个实例)|首尾不重合))?")


def _coords(s, pos, plane, scale):
    match = _COORDS.match(s, pos)
    if not match:
        return None
    if match["point"]:
        values = _values(match["point"], scale)
        order = re.sub("[^XYZ]", "", (match["order"] or "XYZ").upper())
    else:
        values = [_values(match[key], scale)[0] for key in ("x", "y")]
        order = (match["a"] + match["b"]).upper()
    if len(values) != len(order) or set(order) != set(plane if len(values) == 2 else "XYZ"):
        return None
    return dict(zip(order, values)), match.end()


def _rotate(first, pivot, sweep, count):
    intervals = count if abs(sweep) == 360 else count - 1
    x, y = (a - b for a, b in zip(first, pivot))
    yield first
    for index in range(1, count):
        degrees = index * sweep / intervals
        if degrees % 90 == 0:
            c, s = ((1, 0), (0, 1), (-1, 0), (0, -1))[int(degrees // 90) % 4]
        else:
            angle = math.radians(degrees)
            c, s = math.cos(angle), math.sin(angle)
        yield (pivot[0] + x * c - y * s, pivot[1] + x * s + y * c)


def _valid(values):
    return all(abs(value) < 1e15 for value in values)


def pattern_positions(text: str, axis: str, count: int) -> tuple[int, int, list[dict[str, float]]] | None:
    """Return a half-open source span and ordered transverse positions in mm.

    The caller binds the independently established hole axis and total count.
    Accept only a single self-contained pattern clause with no unparsed tail.
    """
    if not isinstance(text, str) or not isinstance(axis, str) or axis.upper() not in _PLANES:
        return None
    if type(count) is not int or not 2 <= count <= 64:
        return None
    kind = _KIND.search(text)
    if not kind or text.count("阵列") != 1:
        return None
    intro = re.split(r"[，,。；;！!？?\n]|\.(?=\s|$)", text[:kind.start()])[-1].strip()
    if not re.fullmatch(r"(?:请)?(?:采用|使用|通过|用|按|以)?", intro):
        return None
    tail = re.split(r"[。；;！!？?\n]|\.(?=\s|$)", text[kind.end():], maxsplit=1)[0].rstrip()
    end = kind.end() + len(tail)
    if _EXTRA.search(text, 0, kind.start()) or _EXTRA.search(text, end):
        return None
    scale = global_length_scale(text)
    if len(tail) > 320 or scale is None:
        return None
    s = re.sub(r"\s+", " ", tail).strip()
    axis = axis.upper()
    plane = _PLANES[axis]
    head = _FIRST.match(s)
    seed = head and _coords(s, head.end(), plane, scale)
    if not seed or not _valid(seed[0].values()):
        return None
    first = tuple(seed[0][key] for key in plane)
    if kind[1] in ("线性", "直线"):
        step = _STEP.match(s, seed[1])
        vector = step and _coords(s, step.end(), plane, scale)
        if not vector or vector[1] != len(s) or vector[0].get(axis, 0) != 0 or not _valid(vector[0].values()):
            return None
        points = [tuple(a + i * vector[0][key] for a, key in zip(first, plane)) for i in range(count)]
    else:
        rotation = _ROTATION.match(s, seed[1])
        if not rotation or rotation["axis"].upper() != axis:
            return None
        angle = float(rotation["angle"].replace("−", "-"))
        if not 0 < abs(angle) <= 360:
            return None
        if not (_CIRCLE if abs(angle) == 360 else _ENDS).fullmatch(s, rotation.end()):
            return None
        pivot = rotation["pivot"]
        origin = [0] * 3 if pivot == "原点" else _values(pivot, scale)
        if not _valid(origin):
            return None
        center = tuple(origin["XYZ".index(key)] for key in plane)
        sweep = -angle if rotation["sign"] in "-−负" else angle
        points = list(_rotate(first, center, sweep, count))
    if len(set(points)) != count or not all(map(_valid, points)):
        return None
    return kind.start(), end, [dict(zip(plane, p)) for p in points]
