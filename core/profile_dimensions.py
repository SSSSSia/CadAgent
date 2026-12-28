"""Read explicit polygon sweeps in absolute or local coordinates."""
from __future__ import annotations

import re

from core.explicit_dimensions import (
    _END_UNIT, _LOCAL, _NUM, _PAIR2, _POINT, _SENTENCE, _UNCERTAIN, _VALUE,
    _factor, global_length_scale, measurements,
)
from core.planar_profile import validate_profile

_JOIN = r"\s*[,，、。；;]?\s*"
_WORLD = r"(?:(?:世界|全局)(?:坐标系?)?\s*)?"
_SIGN = r"[正负+\-−]"
_DIR = rf"(?:{_SIGN}\s*[XYZ](?:\s*轴)?|[XYZ]\s*(?:轴\s*)?{_SIGN})(?:\s*方?向)?"
_BASIS = rf"(?:局部\s*)?([uv])\s*(?:轴|方向)?\s*(?:沿着?|指向|为|=)\s*{_WORLD}({_DIR})"
_LOCAL_PLANE = re.compile(
    r"(?:局部)?(?:截面|轮廓|工作平面|草图|局部)的?原点\s*(?:的|位于|在|为)?\s*"
    rf"{_WORLD}(?:坐标)?\s*(?:为|是|位于|在|[:：=])?\s*({_POINT})"
    rf"{_JOIN}{_BASIS}{_JOIN}{_BASIS}", re.I,
)
_OFFSET_PLANE = re.compile(
    rf"(?:以|取|将)\s*(?:世界|全局)坐标\s*({_POINT})\s*(?:为|作为|设为)\s*"
    rf"(?:局部|草图|轮廓|截面)?原点{_JOIN}(?:在|于)\s*"
    r"(?:平行于\s*(?:世界|全局)?\s*)?([XYZ])([XYZ])\s*平面上?", re.I,
)
_FIXED_PLANE = re.compile(
    rf"(?:在\s*|于\s*)?{_WORLD}([XYZ])\s*(?:=|为|等于)\s*({_VALUE})\s*的?\s*(?:平面|截面)上?"
    rf"{_JOIN}(?:按|以|使用)?\s*{_WORLD}([(（\[]?\s*[XYZ]\s*[,，、/]?\s*[XYZ]\s*[)）\]]?)"
    r"\s*(?:坐标|轴序)", re.I,
)
_PRINCIPAL = re.compile(
    rf"(?:在\s*|于\s*)?{_WORLD}(?<![a-z])([XYZ])([XYZ])\s*平面上?", re.I,
)
_ROTATION = re.compile(
    rf"{_JOIN}(?:再|然后)?绕\s*(?P<frame>局部|世界|全局)?\s*(?P<sign>{_SIGN})?\s*"
    rf"(?P<axis>[XYZUV])\s*轴\s*(?:旋转|回转)\s*(?:角度为)?\s*(?P<angle>{_NUM})\s*(?:度|°)", re.I,
)
_ORDER = re.compile(
    rf"{_JOIN}(?:用直线段?)?(?:依次|按顺序|按以下顺序|顺次)(?:用直线段?)?(?:连接|连结|连线)"
    r"\s*(?:以下|下列)?(?:局部|世界)?(?:顶点|各点|点)?\s*[:：]?\s*"
)
_CLOSED_LOCAL = re.compile(
    rf"{_JOIN}(?:创建|绘制|画出|画|建立)?\s*(?:一个)?(?:闭合|封闭)(?:直边)?(?:轮廓|多边形|截面)"
    rf"{_JOIN}(?:局部顶点(?:依次|按顺序|顺次)(?:为|是|如下)|(?:依次|按顺序|顺次)连接局部顶点)"
    r"\s*[:：]?\s*"
)
_VERTEX = re.compile(_PAIR2, re.I)
_NEXT = re.compile(r"\s*(?:[,，、]|→|->)\s*")
_CLOSE = re.compile(
    r"\s*[,，、]?\s*(?:并|最后|再|然后)?(?:(?:首尾)?(?:闭合|封闭)|首尾(?:相连|连接))"
    r"(?:截面|轮廓|多边形)?"
)
_DIRECT = re.compile(
    rf"{_JOIN}(?:再|然后)?(?:向|沿着?|朝向?)\s*{_WORLD}({_DIR})\s*(?:拉伸|挤出|延伸)"
    rf"(?:长度|距离)?\s*(?:为|[:：=])?\s*({_VALUE})", re.I,
)
_NORMAL = re.compile(
    rf"{_JOIN}(?:以|取|把|将)\s*{_WORLD}({_DIR})\s*(?:为|作为|设为)\s*正法向(?:量)?"
    rf"{_JOIN}(?:按|以)?(?:有符号|带符号)的?(?:距离|长度)\s*(?:为|[:：=])?\s*"
    rf"({_VALUE})\s*(?:拉伸|挤出)", re.I,
)
_CLARIFY = re.compile(
    rf"\s*[,，]\s*(?:即|也就是|亦即)(?:向|沿着?|朝向?)\s*{_WORLD}({_DIR})\s*"
    rf"(?:延伸|拉伸|挤出)(?:\s*({_VALUE}))?", re.I,
)


def _direction(label):
    axis = re.search("[XYZ]", label.upper())[0]
    return "XYZ".index(axis), (-1 if re.search(r"[负\-−]", label) else 1)


def _values(raw, size, scale):
    if raw[0] in "(（[" and {"(": ")", "（": "）", "[": "]"}[raw[0]] not in raw:
        raise ValueError("Unmatched coordinate brackets")
    if re.search(r"立方|cubic|³|\^\s*3|(?:m|米)3", raw, re.I):
        raise ValueError("Not a length")
    suffix = _END_UNIT.search(raw)
    if suffix:
        scale = _factor(suffix[1])
    values = [v if unit else v * scale for _, _, v, unit in measurements(raw)]
    if len(values) != size or not all(abs(v) < 1e15 for v in values):
        raise ValueError("Invalid coordinates")
    return values


def _frame(header, scale):
    if header.re is _OFFSET_PLANE:
        # The ordered plane letters label the two positive local axes.
        # Only explicitly local vertices may use this translated frame.
        origin = _values(header[1], 3, scale)
        i, j = ("XYZ".index(a.upper()) for a in (header[2], header[3]))
        if i == j:
            raise ValueError("Repeated world axis")
        return origin, (i, 1), (j, 1), 1 if (j - i) % 3 == 1 else -1
    if header.re is _PRINCIPAL:
        i, j = ("XYZ".index(a.upper()) for a in header.groups())
        if i == j:
            raise ValueError("Repeated world axis")
        return [0.0] * 3, (i, 1), (j, 1), None
    if header.re is _LOCAL_PLANE:
        origin = _values(header[1], 3, scale)
        basis = {header[2].upper(): _direction(header[3]), header[4].upper(): _direction(header[5])}
        if len(basis) != 2:
            raise ValueError("Duplicate local axis")
        (i, u), (j, v) = basis["U"], basis["V"]
        if i == j:
            raise ValueError("Parallel local axes")
        # Right-handed local frame. Winding does not change the positive normal.
        return origin, (i, u), (j, v), u * v * (1 if (j - i) % 3 == 1 else -1)
    labels = header[3].strip().upper()
    if labels[0] not in "XYZ" or labels[-1] not in "XYZ":
        if (labels[0], labels[-1]) not in (("(", ")"), ("（", "）"), ("[", "]")):
            raise ValueError("Unmatched axis labels")
    i, j = ["XYZ".index(a) for a in labels if a in "XYZ"]
    k = "XYZ".index(header[1].upper())
    if len({i, j, k}) != 3:
        raise ValueError("Repeated world axis")
    origin = [0.0] * 3
    origin[k], = _values(header[2], 1, scale)
    return origin, (i, 1), (j, 1), None


def _sweep(text, header, scale):
    frame = _frame(header, scale)
    origin, (i, u), (j, v), normal = frame
    closed = _CLOSED_LOCAL.match(text, header.end()) if normal else None
    order = closed or _ORDER.match(text, header.end())
    if not order or ("局部" in order[0] and normal is None) or ("世界" in order[0] and normal is not None):
        return None
    if header.re is _OFFSET_PLANE and "局部" not in order[0]:
        return None
    entries = []
    pos = order.end()
    while point := _VERTEX.match(text, pos):
        entries.append(point[0])
        if len(entries) > 129:
            return None
        end = point.end()
        separator = _NEXT.match(text, end)
        if not separator:
            break
        pos = separator.end()
    if len(entries) < 3:
        return None
    unit = _END_UNIT.search(entries[-1])
    vertex_scale = _factor(unit[1]) if unit else scale
    points = [_values(entry, 2, vertex_scale) for entry in entries]
    if close := _CLOSE.match(text, end):
        end = close.end()
    elif not closed and points[0] != points[-1]:
        return None
    projected = [[origin[i] + u * x, origin[j] + v * y] for x, y in points]
    vertices = []
    for x, y in validate_profile(projected):
        if max(abs(x), abs(y)) >= 1e15:
            return None
        p = origin.copy()
        p[i], p[j] = x, y
        vertices.append(p)
    if turn := _ROTATION.match(text, end):
        if header.re is _OFFSET_PLANE:
            return None  # The ordered plane does not explicitly name a local rotation axis.
        return _revolution(text, turn, frame, vertices)
    extrusion = _NORMAL.match(text, end) or _DIRECT.match(text, end)
    if not extrusion:
        return None
    k, sign = _direction(extrusion[1])
    length, = _values(extrusion[2], 1, scale)
    if k in (i, j) or not length:
        return None
    if extrusion.re is _NORMAL:
        if normal and sign != normal:
            return None
    elif length < 0:
        return None
    distance = sign * length
    end = extrusion.end()
    if confirm := _CLARIFY.match(text, end):
        if _direction(confirm[1]) != (k, 1 if distance > 0 else -1):
            return None
        if confirm[2] and _values(confirm[2], 1, scale)[0] != abs(distance):
            return None
        end = confirm.end()
    tail = text[end:].lstrip(" \t")
    if tail and not re.match(r"[，,。；;!?！？\r\n]|\.(?:\s|$)", tail):
        return None
    if re.match(r"[,，]\s*(?:即|也就是|亦即|约|或|左右|改为|[±~～]|不闭合|拔模|扭转|"
                r"(?:再|并)?(?:沿|向|朝)[^，,。；;\n]{0,20}(?:延伸|拉伸|挤出))", tail):
        return None
    if header.re is _OFFSET_PLANE and re.match(
        r"[，,。；;]\s*(?:改为|(?:挤出|拉伸)?方向(?:为|改为|是)|(?:局部)?原点(?:为|改为|是)|"
        r"(?:即|实际|应|改为)?(?:沿|向|朝)[^，,。；;\n]{0,20}(?:延伸|拉伸|挤出))", tail,
    ):
        return None
    if abs(origin[k] + distance) >= 1e15 or origin[k] + distance == origin[k]:
        return None
    return end, dict(type="prism", vertices=vertices, axis="XYZ"[k], distance=distance)


def _revolution(text, turn, frame, vertices):
    origin, (i, u), (j, v), normal = frame
    tail = text[turn.end():].lstrip(" \t")
    if tail and not re.match(r"[。；;!?！？\r\n]|\.(?:\s|$)", tail):
        return None
    axis = turn["axis"].upper()
    if axis in "UV":
        if not normal or turn["frame"] != "局部":
            return None
        k, sign = (i, u) if axis == "U" else (j, v)
    else:
        # A translated local frame does not identify a world-axis sweep.
        k, sign = "XYZ".index(axis), 1
        if normal or turn["frame"] == "局部" or k not in (i, j) or any(origin):
            return None
    if turn["sign"] in ("负", "-", "−"):
        sign *= -1
    angle = sign * float(turn["angle"].replace("−", "-"))
    radius = j if k == i else i
    offsets = [point[radius] - origin[radius] for point in vertices]
    if not 0 < abs(angle) <= 360 or min(offsets) < 0 < max(offsets):
        return None
    return turn.end(), dict(type="revolution", vertices=vertices, origin=origin, axis="XYZ"[k], angle=angle)


def profile_spans(text):
    """Yield the half-open source range and a normalized world-space sweep."""
    scale = global_length_scale(text)
    if scale is None:
        return
    headers = [m for pattern in (_LOCAL_PLANE, _OFFSET_PLANE, _FIXED_PLANE, _PRINCIPAL)
               for m in pattern.finditer(text)]
    offset_end = -1
    for header in sorted(headers, key=lambda m: m.start()):
        if header.re is _OFFSET_PLANE:
            offset_end = header.end()
        if header.re is _PRINCIPAL and header.start() < offset_end:
            continue
        prefix = _SENTENCE.split(text[:header.start()])[-1]
        if header.re in (_OFFSET_PLANE, _PRINCIPAL) and "原点" in prefix:
            continue  # Do not clip a conflicting origin and fall back to the world frame.
        if (_UNCERTAIN.search(prefix) or _LOCAL.search(prefix)
                or re.search(r"不|勿|别|禁止|拒绝|避免|相对|切除|切削|减去|偏移|弧线|圆弧|曲线|样条|扭转|拔模", prefix)):
            continue
        try:
            parsed = _sweep(text, header, scale)
        except ValueError:
            continue
        if parsed:
            end, region = parsed
            yield header.start(), end, region
