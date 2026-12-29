"""Explicit material regions in Chinese requests, quoted in source order.

All returned coordinates are absolute millimetres. A face operation needs a
unique preceding stock. No missing position or size comes from model output.
"""
from __future__ import annotations

import re

from core.explicit_dimensions import _LENGTH, _NUM, _factor, global_length_scale

_SENTENCE = re.compile(r"(?:[^。；;!！?？\n.]|\.(?!\s|$))+")
_UNSAFE = re.compile(
    r"不要|不用|不必|无需|不做|不能|禁止|取消|删除|移除|并非|不是|原(?!点)|旧|之前|参考|假如|如果|"
    r"大约|近似|约|左右|至少|至多|大于|小于|超过|改为|改成|或者?|相对|局部|偏移|旋转|倾斜|"
    r"[±≈<>≤≥~～]|立方(?:毫米|厘米|米)|[²³]|\^\s*[23]"
)
_EQ = r"\s*(?:(?:分别|依次)\s*)?(?:(?:位于|等于|为|是|在|[:：=])\s*)?"
_SEP = r"\s*[,，、]\s*"
_JOIN = r"\s*(?:[,，、]\s*)?"
_VAL = rf"{_NUM}(?:\s*{_LENGTH})?"
_NUMBER = re.compile(rf"({_NUM})(?:\s*({_LENGTH}))?", re.I)
_TRAILING_UNIT = re.compile(rf"({_LENGTH})$", re.I)
_WORLD = r"(?:(?:世界|全局)(?:坐标系?)?\s*)?"
_AXES = "XYZ"


def _tuple(n):
    body = _SEP.join([_VAL] * n)
    return rf"(?:\(\s*{body}\s*\)|（\s*{body}\s*）|\[\s*{body}\s*\])(?:\s*{_LENGTH})?"


_POINT = _tuple(3)
_FACE = (
    r"顶面|底面|[上下](?:表|端)?面|(?:[XYZ]\s*轴?\s*(?:正|负|[+\-−]|最大|最小)(?:方?向)?|"
    r"(?:正|负|[+\-−])\s*[XYZ]\s*轴?)\s*(?:端面|侧面|表面|面|端)"
)
_SIGN = r"(?:正|负|[+\-−])"
_DIRECTION = (
    rf"(?:沿|朝|向)?\s*(?:{_SIGN}\s*[XYZ]\s*轴?(?:方?向)?|"
    rf"[XYZ]\s*轴?\s*{_SIGN}(?:方?向)?|(?:[XYZ]\s*轴?\s*)?向[上下内外])"
)
_STOCK = re.compile(
    rf"(?:(?:请|帮我)\s*)?(?:[按用]\s*{_LENGTH}\s*)?(?:在[左右上下前后]端\s*)?"
    r"(?:创建|新建|建立|生成|做|建|放置|增加|添加|加)?\s*(?:一[个块片])?\s*"
    r"(?P<stock>长方体板?|矩形块|方块|块体|(?:矩形|长方形)?(?:水平|垂直|竖直|[平立底顶基侧横竖])?板)"
    rf"(?:的)?{_JOIN}", re.I,
)
_CORNERS = re.compile(
    rf"{_WORLD}(?:(?:范围|最小角点(?:坐标)?){_EQ})?(?:从|由)?\s*(?P<low>{_POINT})"
    rf"\s*(?:到|至|[,，]\s*最大角点(?:坐标)?{_EQ})\s*(?P<high>{_POINT})", re.I,
)
_DIAGONAL = re.compile(
    rf"(?:两个?)?对角点(?:坐标)?{_EQ}(?P<low>{_POINT})\s*(?:和|与|、|到|至)\s*(?P<high>{_POINT})", re.I,
)
_ANCHOR = (
    rf"(?:(?P<minimum>最小角点?(?:坐标)?){_EQ}{_WORLD}|(?P<face>{_FACE})\s*的?\s*中心点?(?:坐标)?"
    rf"{_EQ}{_WORLD})(?P<point>原点|{_POINT})"
)
_SIZE = (
    rf"(?:尺寸\s*)?(?:沿|按)?\s*{_WORLD}(?P<order>[XYZ](?:\s*[,，、/]?\s*[XYZ]){{2}})?"
    rf"\s*(?:轴)?(?:正方向|方向|正向)?\s*的?\s*(?:尺寸|长度|长宽高)?(?:均|都)?{_EQ}"
    rf"(?P<size>{_VAL}(?:\s*[×x*]\s*{_VAL}\s*[×x*]\s*{_VAL}|{_SEP}{_VAL}{_SEP}{_VAL}))"
)
_PLACED = [re.compile(a + _JOIN + b, re.I) for a, b in ((_ANCHOR, _SIZE), (_SIZE, _ANCHOR))]
_BOX_NOUN = r"(?:长方体|矩形块|方块|块体)"
_OPERAND = re.compile(r"(?P<verb>从中减去|减去|扣除|切除|挖掉|用|加上|添加|增加|新建|创建|生成)\s*(?:一[个块])?\s*")
_SUFFIX = re.compile(rf"\s*的?\s*{_BOX_NOUN}(?=$|[,，、]|把|将|与|和|并|连接|连成|合并|融合)")
_GROUP = re.compile(
    r"(?:新建|创建|生成|放置|添加|增加)?\s*(?P<count>[2-9]|两|二|三|四|五|六|七|八|九)[个块]\s*"
    + _SIZE
    + rf"\s*的?\s*{_BOX_NOUN}{_JOIN}最小角点?(?:坐标)?\s*分别{_EQ}", re.I)
_LIST_SEP = re.compile(r"\s*(?:和|与|以及|、|[,，])\s*")
_TRIPLE = re.compile(_POINT, re.I)
_AT_FACE = re.compile(rf"(?:在|从)?\s*(?P<face>{_FACE})\s*(?:上|处)?\s*(?P<dir>{_DIRECTION})?\s*", re.I)
_INTERVAL = rf"(?:从\s*)?{_VAL}\s*(?:到|至)\s*{_VAL}|{_tuple(2)}"
_SLOT = r"(?:矩形|长方形)(?:盲槽|凹槽|槽|凹腔)"
_BOSS = r"圆柱(?:形)?凸台"


def _interval(label):
    return rf"(?P<{label}>[XYZ])\s*轴?\s*(?:范围|区间)?{_EQ}(?P<r{label}>{_INTERVAL})"


def _dimension(noun, label):
    return (
        rf"(?:{label}{_EQ}(?P<before>{_VAL})\s*的?\s*{noun}|"
        rf"{noun}{_JOIN}{label}{_EQ}(?P<after>{_VAL}))"
    )


_POCKET = re.compile(
    r"(?:开出?|切出?|挖出?|铣出?|切削)\s*(?:一个)?\s*"
    + _dimension(_SLOT, "深度?")
    + rf"{_JOIN}{_WORLD}{_interval('a')}{_SEP}{_interval('b')}", re.I,
)
_PROJECTION = re.compile(
    r"(?:有|设有|添加|增加|加|做|创建)?\s*(?:一个)?\s*"
    + _dimension(_BOSS, "直径")
    + rf"{_JOIN}(?P<out>{_DIRECTION})?\s*(?:突出|凸出|伸出|高度?){_EQ}(?P<height>{_VAL})"
    + rf"{_JOIN}(?:轴线|轴心|圆心|中心)(?:坐标)?{_EQ}{_WORLD}"
    + rf"(?P<pos>(?P<a>[XYZ])\s*[=:：]\s*{_VAL}{_SEP}(?P<b>[XYZ])\s*[=:：]\s*{_VAL})", re.I,
)


def _unit(fragment, default):
    suffix = _TRAILING_UNIT.search(fragment)
    return _factor(suffix[1]) if suffix else default


def _values(fragment, default):
    scale = _unit(fragment, default)
    return [
        float(m[1].replace("−", "-")) * (_factor(m[2]) if m[2] else scale)
        for m in _NUMBER.finditer(fragment)
    ]


def _point_pair(first, second, default):
    """A trailing unit qualifies the pair. Local point and scalar units win."""
    return _values(first, _unit(second, default)), _values(second, default)


def _face(text):
    axis = re.search("[XYZ]", text.upper())
    side = "min" if re.search(r"下|底|负|最小|[-−]", text) else "max"
    return (axis[0] if axis else "Z"), side


def _box(m, default):
    if m.re in (_CORNERS, _DIAGONAL):
        low, high = _point_pair(m["low"], m["high"], default)
        if m.re is _DIAGONAL:
            low, high = list(map(min, low, high)), list(map(max, low, high))
    else:
        order = re.findall("[XYZ]", (m["order"] or _AXES).upper())
        if len(set(order)) != 3 or not m["order"] and not re.search(r"[×x*]", m["size"], re.I):
            return
        sizes = dict(zip(order, _values(m["size"], default)))
        point = [0.0] * 3 if m["point"] == "原点" else _values(m["point"], default)
        low = point.copy()
        if not m["minimum"]:
            axis, side = _face(m["face"])
            for i, a in enumerate(_AXES):
                if a != axis:
                    low[i] -= sizes[a] / 2
                elif side == "max":
                    low[i] -= sizes[a]
        high = [v + sizes[a] for a, v in zip(_AXES, low)]
    if all(-1e15 < a < b < 1e15 for a, b in zip(low, high)):
        return {"type": "box", "low": low, "high": high}


def _aligned(direction, axis, side, inward):
    if not direction:
        return True
    stated = re.search("[XYZ]", direction.upper())
    if stated and stated[0] != axis:
        return False
    if direction.endswith(("内", "外")):
        return inward == direction.endswith("内")
    if direction.endswith(("上", "下")) and axis != "Z":
        return False
    direction_axis, sign = _face(direction)
    return direction_axis == axis and (sign != side) == inward


def _feature(face, m, base, default):
    axis, side = _face(face["face"])
    pocket = m.re is _POCKET
    axes = (m["a"] + m["b"]).upper()
    if set(axes) != set(_AXES) - {axis} or not _aligned(face["dir"], axis, side, pocket):
        return
    bounds = dict(zip(_AXES, zip(base["low"], base["high"])))
    size, = _values(m["before"] or m["after"], default)
    if not 0 < size < 1e15:
        return
    if pocket:
        ranges = {a: _values(m[key], default) for a, key in zip(axes, ("ra", "rb"))}
        if size >= bounds[axis][1] - bounds[axis][0]:
            return
        if all(bounds[a][0] < lo < hi < bounds[a][1] for a, (lo, hi) in ranges.items()):
            return dict(type="pocket", axis=axis, side=side, ranges=ranges, depth=size)
    else:
        height, = _values(m["height"], default)
        if not 0 < height < 1e15 or not _aligned(m["out"], axis, side, False):
            return
        position = dict(zip(axes, _values(m["pos"], default)))
        if all(bounds[a][0] + size / 2 < v < bounds[a][1] - size / 2 for a, v in position.items()):
            return dict(type="boss", axis=axis, side=side, position=position, diameter=size, height=height)


def _group_boxes(text, start, scale):
    """One explicit world size and a counted list of distinct minimum corners."""
    header = _GROUP.match(text, start)
    if not header:
        return []
    word = header["count"]
    count = int(word) if word.isdigit() else "零一二三四五六七八九".index(word.replace("两", "二"))
    order = re.findall("[XYZ]", (header["order"] or _AXES).upper())
    if len(set(order)) != 3 or not header["order"] and not re.search("[×x*]", header["size"], re.I):
        return []
    sizes = dict(zip(order, _values(header["size"], scale)))
    cursor = header.end()
    result = []
    for i in range(count):
        if i:
            sep = _LIST_SEP.match(text, cursor)
            if not sep:
                return []
            cursor = sep.end()
        point = _TRIPLE.match(text, cursor)
        if not point:
            return []
        low = _values(point[0], scale)
        high = [v + sizes[a] for a, v in zip(_AXES, low)]
        if not all(-1e15 < x < y < 1e15 for x, y in zip(low, high)):
            return []
        result.append((start if not i else cursor, point.end(), dict(type="box", low=low, high=high)))
        cursor = point.end()
    if not _end(text, cursor) or len({tuple(r["low"]) for _, _, r in result}) != count:
        return []
    return result


def _operand_box(text, start, scale):
    """A verb followed by a placed region, including a trailing primitive noun."""
    verb = _OPERAND.match(text, start)
    if not verb:
        return
    stock = _STOCK.match(text, verb.end())
    for pattern in (*_PLACED, _CORNERS, _DIAGONAL):
        match = pattern.match(text, stock.end() if stock else verb.end())
        if not match or not (region := _box(match, scale)):
            continue
        if stock:
            if not _end(text, match.end()):
                continue
            end = match.end()
        else:
            suffix = _SUFFIX.match(text, match.end())
            if not suffix:
                continue
            end = suffix.end()
        subtract = verb["verb"] in ("从中减去", "减去", "扣除", "切除", "挖掉")
        if subtract:
            region["operation"] = "cut"
        return start if subtract else verb.end(), end, region


def _end(text, end):
    tail = text[end:].strip()
    return not tail or bool(re.match(
        r"[,，](?!\s*(?:[XYZ]\s*(?:[=:：]|从|范围|区间)|[\d(（]|或|约|深|直径|高度|范围))", tail, re.I,
    ))


def region_spans(text):
    """Yield half-open source spans and independent plain-data regions."""
    # Avoid redistributing runs of spaces between adjacent optional words.
    # Keep the user's actual offsets, including tabs and full-width spaces.
    offsets = range(len(text) + 1)
    if re.search(r"[^\S\n]{2}", text):
        offsets = [m.start() for m in re.finditer(r"\S|\n|[^\S\n]+", text)] + [len(text)]
        text = re.sub(r"[^\S\n]+", " ", text)
    default = global_length_scale(text)
    if default is None:
        return
    boxes, attachments = [], []
    stocks = 0
    for sentence in _SENTENCE.finditer(text):
        s, offset = sentence[0], sentence.start()
        if _UNSAFE.search(s):
            continue
        consumed = 0
        for part in re.finditer(r"(?:^|[,，])\s*", s):
            if part.end() < consumed:
                continue
            group = _group_boxes(s, part.end(), default)
            if group:
                stocks += len(group)
                boxes.extend((offsets[offset + a], offsets[offset + b], r) for a, b, r in group)
                consumed = group[-1][1]
                continue
            stock = _STOCK.match(s, part.end())
            if stock:
                stocks += 1
                for pattern in (_CORNERS, _DIAGONAL, *_PLACED):
                    m = pattern.match(s, stock.end())
                    if m and _end(s, m.end()) and (region := _box(m, default)):
                        boxes.append((offsets[offset + stock.start("stock")], offsets[offset + m.end()], region))
                        consumed = m.end()
                        break
                continue
            operand = _operand_box(s, part.end(), default)
            if operand:
                a, b, region = operand
                if region.get("operation") and not boxes:
                    continue  # A tool on its own cannot define the stock.
                boxes.append((offsets[offset + a], offsets[offset + b], region))
                stocks += 1
                consumed = b
                continue
            face = _AT_FACE.match(s, part.end())
            if face:
                m = _POCKET.match(s, face.end()) or _PROJECTION.match(s, face.end())
                if m and _end(s, m.end()):
                    attachments.append((offsets[offset + face.start("face")], offsets[offset + m.end()], face, m))
                    consumed = m.end()
    yield from boxes
    if len(boxes) == stocks == 1:
        for start, end, face, m in attachments:
            if start >= boxes[0][1] and (region := _feature(face, m, boxes[0][2], default)):
                yield start, end, region
