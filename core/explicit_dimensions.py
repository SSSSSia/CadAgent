"""Conservative global measurements quoted directly from a user request."""
from __future__ import annotations

import math
import re

_NUM = r"(?:(?<!\d)[+\-−])?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+\-]?\d+)?"
_LENGTH = r"(?:毫米|厘米|公分|微米|米|英寸|(?:milli|centi)?met(?:er|re)s?|inches|inch|mm|cm|[μµu]m|m)"
_UNIT = (
    rf"(?:(?:立方|cubic\s+){_LENGTH}|{_LENGTH}(?:³|\s*\^\s*3|3)?)"
    r"(?=$|[^a-z]|x\s*[+\-.\d])"
)
_VALUE = rf"{_NUM}(?:\s*{_UNIT})?"
_TOKEN = re.compile(rf"({_NUM})(?:\s*({_UNIT}))?", re.I)
_END_UNIT = re.compile(rf"({_UNIT})$", re.I)
_EQ = r"\s*(?:为|是|等于|设为|改为|改成|改到|调为|调整为|is\b|of\b|to\b|[:：=])?\s*"
_SEP = r"\s*[,，、]\s*"
_TIMES = r"\s*[×x*]\s*"
_XYZ = re.compile(rf"{_VALUE}{_TIMES}{_VALUE}{_TIMES}{_VALUE}", re.I)
_ORDERED = re.compile(
    rf"(?P<a>[xyz]){_SEP}(?P<b>[xyz]){_SEP}(?P<c>[xyz])\s*(?:轴|方向)?\s*(?:的)?"
    rf"(?:尺寸|长度)\s*(?:分别|依次)?{_EQ}{_VALUE}{_SEP}{_VALUE}{_SEP}{_VALUE}", re.I,
)
_ORIGIN_FACE = re.compile(
    r"(?P<side>底面|顶面)\s*(?:的)?(?:中心点?)?\s*(?:位于|在|对齐到)\s*(?:世界|全局|坐标)?原点"
    r"(?=$|[\s，,、])"
)
_CENTER = re.compile(
    rf"(?:中心(?:点)?(?:坐标)?(?:位于|在)?|cent(?:er|re)(?:\s+coordinates?|\s+at|ed\s+at)?)"
    rf"{_EQ}[(（\[]\s*{_VALUE}{_SEP}{_VALUE}{_SEP}{_VALUE}\s*[)）\]](?:\s*{_UNIT})?", re.I,
)
_FACE_CENTER = re.compile(
    r"(?P<side>底面|顶面|下表面|上表面|\b(?:bottom|top)(?:[ -]face)?)\s*的?\s*"
    + _CENTER.pattern, re.I,
)
_LOCAL_CENTER = re.compile(
    r"(?:面|两端|端部|侧边|两侧|[左右前后]侧|[顶底]部)\s*的?\s*$|"
    r"\b(?:faces?|sides?|end|top|bottom|left|right|front|back)[ -]+$", re.I,
)
_POINT = rf"[(（\[]\s*{_VALUE}{_SEP}{_VALUE}{_SEP}{_VALUE}\s*[)）\]](?:\s*{_UNIT})?"
_CORNER = re.compile(
    rf"(?P<corner>最小|最大|min(?:imum)?|max(?:imum)?)\s*(?:角点?|corner)\s*(?:坐标)?"
    rf"\s*(?:位于|在|是|为|at|is|[:：=])?\s*{_POINT}", re.I,
)
_END_PAIR = re.compile(
    r"(?:(?:(?:两(?:个)?|双)?端面|两端)的?(?:圆心|中心点?)(?:的?(?:世界|全局)?坐标)?"
    r"\s*(?:分别|依次)?\s*(?:位于|为|是|在|[:：=])?|"
    r"\b(?:(?:both |two )?end[ -]faces? cent(?:er|re)s|"
    r"cent(?:er|re)s of (?:the )?(?:two |both )?end faces)\s*"
    r"(?:are )?(?:located )?(?:at|[:=])?)\s*"
    rf"(?P<first>{_POINT})\s*(?:和|与|及|、|，|,|and)\s*(?P<second>{_POINT})", re.I,
)
_END_AXIS = re.compile(
    r"(?:沿着?|平行于?|朝?向|轴(?:向|线(?:方向)?)?\s*(?:为|是|沿|平行于?|[:：=])|"
    r"\b(?:along|parallel to|axis(?: is|:| =)?)\s+(?:the\s+)?)\s*"
    r"(?:(?:世界|全局)(?:坐标系)?|(?:world|global)\s+)?\s*([XYZ])(?![a-z]|\s*[,，、]\s*[XYZ])|"
    r"([XYZ])\s*轴\s*平行", re.I,
)
_RANGE = re.compile(
    rf"(?P<axis>[xyz])\s*(?:轴|向)?\s*(?:范围|区间|range|bounds?){_EQ}"
    rf"[\[（(]\s*{_VALUE}{_SEP}{_VALUE}\s*[\]）)](?:\s*{_UNIT})?", re.I,
)
_EXTENT = re.compile(
    rf"(?P<label>[长宽高厚]度?|\b(?:length|width|height|thickness)\b|"
    rf"[xyz]\s*(?:方向|轴向|向|轴)?\s*(?:尺寸|长度|extent|size)){_EQ}{_VALUE}", re.I,
)
_EXTENT_SUFFIX = re.compile(rf"{_VALUE}\s+(?P<label>long|wide|high|thick)\b", re.I)
_EXTENT_AXES = {"长": "X", "宽": "Y", "高": "Z", "厚": "Z",
                "l": "X", "w": "Y", "h": "Z", "t": "Z"}
_BOUND = re.compile(
    rf"(?:(?P<side>底面|顶面|\bbottom|\btop)\s*(?:位于|在|(?:face\s+)?(?:is\s+)?at)?\s*z|"
    rf"(?P<axis>[xyz])[\s_]*(?P<kind>min(?:imum)?|max(?:imum)?|center|centre|最小值|最大值|中心))"
    rf"{_EQ}{_VALUE}", re.I,
)
_VOLUME = re.compile(rf"(?:体积|\bvolume\b){_EQ}{_VALUE}", re.I)
_COUNT = re.compile(
    rf"(?:实体数(?:量)?|solid\s+count){_EQ}\d+(?![\d.])|"
    r"(?:(?<![+\-−.\d])\d+\s*个?|单个|单一|一个|单|\b(?:single|one)\s+)(?:实体|\bsolids?\b)",
    re.I,
)


def _factor(unit: str) -> float:
    """Convert lengths to millimetres, and explicit cubic units to mm³."""
    name = unit.lower()
    scale = 1.0
    if re.search(r"厘米|公分|cm|centi", name):
        scale = 10.0
    elif re.search(r"微米|[μµu]m", name):
        scale = 0.001
    elif "英寸" in name or "inch" in name:
        scale = 25.4
    elif name and not re.search(r"毫米|mm|milli", name):
        scale = 1000.0
    return scale ** 3 if re.search(r"立方|cubic|[³3]", name) else scale


_UNIT_NAME = rf"{_LENGTH}(?![a-z0-9²³^/每])"
_DEFAULT_UNIT = re.compile(
    rf"(?:单位\s*(?:均为|为|是|[:：=])?|\bunits?\b\s*(?:are\b|is\b|[:=])?)\s*"
    rf"(?P<named>{_UNIT_NAME})?|"
    rf"(?:用|按|以)\s*(?P<used>{_UNIT_NAME})(?:\s*(?:作为|为|作)单位)?", re.I,
)


def global_length_scale(text: str) -> float | None:
    """Millimetres per declared length unit. Ambiguous declarations stay unknown."""
    scales = set()
    for match in _DEFAULT_UNIT.finditer(text):
        unit = match["named"] or match["used"]
        tail = text[match.end():]
        if (not unit or re.search(r"(?:不要|不能|禁止|不是|不|勿|not)\s*[使采]?\s*$",
                                  text[:match.start()], re.I)
                or re.match(rf"\s*(?:或|还是|or\b|(?:、|和|[,，])\s*{_UNIT_NAME})", tail, re.I)):
            return None
        alias = re.match(rf"\s*[(（]\s*({_UNIT_NAME})\s*[)）]", tail, re.I)
        if alias:
            scales.add(_factor(alias[1]))
        scales.add(_factor(unit))
    return next(iter(scales), 1.0) if len(scales) <= 1 else None


def length_mm(value: float, unit: str, scale: float) -> float:
    """Only unlabelled lengths use the default. Explicit tokens are already in mm."""
    return value if unit else value * scale


def measurements(text: str) -> list[tuple[int, int, float, str]]:
    """Return number spans, normalized values and their original units.

    A trailing unit applies to all otherwise unitless entries of an explicit
    dimension triple, coordinate tuple or axis interval.
    """
    shared = {}
    for pattern in (_XYZ, _CENTER, _RANGE, _ORDERED, _CORNER):
        for group in pattern.finditer(text):
            suffix = _END_UNIT.search(group[0])
            if suffix:
                for token in _TOKEN.finditer(group[0]):
                    shared[group.start() + token.start()] = suffix[1]
    for pair in _END_PAIR.finditer(text):
        for key in ("first", "second"):
            suffix = _END_UNIT.search(pair[key]) or _END_UNIT.search(pair["second"])
            if suffix:
                for token in _TOKEN.finditer(pair[key]):
                    shared[pair.start(key) + token.start()] = suffix[1]
    numbers = []
    for m in _TOKEN.finditer(text):
        unit = m[2] or shared.get(m.start(), "")
        value = float(m[1].replace("−", "-")) * _factor(unit)
        if math.isfinite(value):
            numbers.append((*m.span(1), value, unit))
    return numbers


def source_numbers(text: str) -> list[tuple[int, int, float]]:
    """Return half-open character spans of numbers and their normalized values."""
    return [(start, end, value) for start, end, value, _ in measurements(text)]


def center_spans(text: str):
    """Explicit ordered center tuples, also used to ground local feature positions."""
    return (match.span() for match in _CENTER.finditer(text))


_BORE_ANCHOR = re.compile(
    r"(?:孔的?(?:轴线?|心|中心|位置?)|\b(?:hole|bore)\s+(?:axis|axes|cent(?:er|re)s?|positions?)\b)"
    r"\s*的?\s*(?:位于|在|为|移至|改为|(?:(?:is|are) )?(?:located )?at\b|[:：=])?\s*"
    r"(?:(?:世界|全局)(?:坐标系)?|(?:world|global)\b)?\s*"
    r"(?:(?:坐标|coordinates?)\s*(?:分别)?\s*(?:为|是|are|is|[:：=])?\s*)?", re.I,
)
_NAMED_PAIR = re.compile(
    rf"(?P<bracket>[(（\[]\s*)?(?P<a>[XYZ])\s*[=:：]\s*{_VALUE}(?:{_SEP}|\s+|\s*(?:和|与|and)\s*)"
    rf"(?P<b>[XYZ])\s*[=:：]\s*{_VALUE}(?(bracket)\s*[)）\]](?:\s*{_UNIT})?)", re.I,
)
_PAIR2 = rf"[(（\[]\s*{_VALUE}{_SEP}{_VALUE}\s*[)）\]](?:\s*{_UNIT})?"
_PLANE_POINTS = re.compile(
    r"(?P<a>[XYZ])\s*(?:[,，、/]\s*)?(?P<b>[XYZ])\s*(?:坐标|位置|coordinates?|positions?)?\s*"
    r"(?:分别|依次)?\s*(?:位于|在|为|是|are|is|at|[:：=])?\s*"
    rf"{_PAIR2}(?:\s*(?:和|与|及|、|，|,|and)\s*{_PAIR2})*", re.I,
)


def bore_positions(text, *, default_scale=None):
    """Only axis-labelled, absolute pairs refer to the transverse bore location."""
    if default_scale is None:
        default_scale = global_length_scale(text)
    if default_scale is None:
        return
    for anchor in _BORE_ANCHOR.finditer(text):
        before = re.split(r"[，,。;；\n]", text[:anchor.start()])[-1]
        scope = _SENTENCE.split(text[:anchor.start()])[-1] + _SENTENCE.split(text[anchor.end():], 1)[0]
        if _UNCERTAIN.search(before) or re.search(
            r"相对|局部|阵列|偏移|间距|斜|倾|local|relative|offset|pattern|tilted|oblique|angled",
            scope, re.I,
        ):
            continue
        match = _NAMED_PAIR.match(text, anchor.end()) or _PLANE_POINTS.match(text, anchor.end())
        if not match or match.end() - anchor.start() > 300:
            continue
        axes = (match["a"] + match["b"]).upper()
        tail = text[match.end():].lstrip()
        if (axes[0] == axes[1] or re.search(r"立方|cubic|³|\^\s*3|(?:m|米)3", match[0], re.I)
                or tail and not re.match(r"[，,。；;!?！？\n]|\.(?:\s|$)", tail)
                or re.match(r"[,，、]\s*(?:[XYZ]\s*[=:：]|[(（\[]|左右|约)", tail, re.I)):
            continue
        entries = [match[0]] if match.re is _NAMED_PAIR else re.findall(_PAIR2, match[0], re.I)
        points = []
        for entry in entries:
            # X=4,Y=5mm labels two independent quantities. Only a suffix
            # outside parentheses, e.g. (X=4,Y=5)mm, applies to both.
            unit = None
            if match.re is _PLANE_POINTS or match["bracket"]:
                unit = _END_UNIT.search(entry) or _END_UNIT.search(match[0])
            scale = _factor(unit[1]) if unit else default_scale
            values = [length_mm(value, explicit, scale)
                      for _, _, value, explicit in measurements(entry)]
            if len(values) != 2:
                break
            points.append(dict(zip(axes, values)))
        if points and len(points) == len(entries):
            yield anchor.start(), match.end(), points


# A feature name can govern several comma-separated dimensions. Require a
# fresh sentence or an explicit overall-size marker to return to global scope.
_SENTENCE = re.compile(r"[。；;!！?？\n]|\.(?=\s|$)")
_GLOBAL = re.compile(r"整体|总体|外形|总(?=[长宽高])|包围盒|\boverall\b|\bbounding box\b", re.I)
_LOCAL = re.compile(
    r"孔|洞|槽|壁|内腔|凸台|切口|支撑|支脚|子件|部件|组件|局部|底板|顶板|底座|肋|加强筋|阵列|截面|圆角|倒角|"
    r"减去|扣除|切除|挖掉|差集|求交|交集|交运算|(?:尺寸|长宽高)(?:均|都)|(?:用|加上|添加|增加)最小角点?|"
    r"\b(?:subtract|subtracting|cutter|tool|operand|intersection|difference)\b|"
    r"\b(?:hole|bore|slot|wall|pocket|boss|notch|rib|support|leg|component|subassembly|"
    r"cutout|base plate|array|chamfer|fillet)s?\b", re.I,
)
_REPLACE = re.compile(r"(?:修改|调整|更改|替换|改|换|变)(?:为|成|到)|→|->")
_CHANGE = re.compile(r"而是|现在|最终|\b(?:new|now|instead|to)\b", re.I)
_UNCERTAIN = re.compile(
    r"不要|不是|不需要|不应|不能|不做|非\s*$|无需|删去|删除|取消|排除|原(?!点)|之前|旧|近似|约|大概|大致|"
    r"不超过|至少|至多|最多|大于|小于|介于|或|[~～≈±≤≥<>]|\d\s*[至到]|"
    r"\b(?:no|not|or|without|exclude|old|previous|original|formerly|from|about|roughly|"
    r"approx(?:imately)?|around|at least|at most|between|under|over)\b", re.I,
)
_AFTER = re.compile(
    r"^\s*(?:左右|以上|以下|以内|上下|之间|范围|或|至|到|[~～±≈≤≥<>]|\+/-|"
    r"[-–—×x*]\s*[\d.]|[°%²]|度|(?:to|or|approx(?:imately)?|deg(?:rees?)?|radians?)\b)", re.I,
)


def _ambiguous(sentence: str, m: re.Match) -> bool:
    before, after = sentence[:m.start()], sentence[m.end():]
    if m.re is _COUNT and re.match(rf"\s*{_UNIT}", after, re.I):
        return True
    if m.re is _BOUND or m.re is _COUNT:
        # "开四个孔，底面位于 Z=0" still has an explicit world boundary.
        before = re.split(r"[,，、]", before)[-1]
    scope = _GLOBAL.split(before)[-1]
    if _LOCAL.search(scope) or _LOCAL.match(after.lstrip(" 的")):
        return True
    if re.match(r"^\s*(?:的\s*)?[凹方圆通盲长条形]*[孔槽]", after):
        return True
    current = _REPLACE.split(before)[-1]
    if _UNCERTAIN.search(_CHANGE.split(current)[-1]) or _AFTER.match(after):
        return True
    if _REPLACE.search(after):
        return True
    return bool(re.search(r"\d\s*[x×*]\s*$", before, re.I))


def extract_explicit(text: str) -> list[dict]:
    """Extract only explicit world-axis dimensions, boundaries and totals."""
    facts = []
    default_scale = global_length_scale(text)
    if default_scale is None:
        return facts
    sentences = _SENTENCE.split(text)
    directions = {
        (match[1] or match[2]).upper() for sentence in sentences for match in _END_AXIS.finditer(sentence)
        if not _ambiguous(sentence, match)
    }
    multi = len(list(_XYZ.finditer(text))) > 1
    for sentence in sentences:
        ordered = list(_ORDERED.finditer(sentence))
        pairs = list(_END_PAIR.finditer(sentence))
        matches = [m for p in (_XYZ, _CENTER, _FACE_CENTER, _RANGE, _EXTENT, _EXTENT_SUFFIX, _BOUND, _CORNER,
                               _VOLUME, _COUNT, _ORIGIN_FACE)
                   for m in p.finditer(sentence)]
        for m in sorted(matches + ordered + pairs, key=lambda hit: hit.start()):
            if m.re is _CENTER and (
                any(pair.start() <= m.start() < pair.end() for pair in pairs)
                or _LOCAL_CENTER.search(sentence[:m.start()])
            ):
                continue  # An end face centre is never the global box midpoint.
            # The last axis label of a list is not a standalone dimension.
            if m.re is _EXTENT and any(group.start() <= m.start() < group.end() for group in ordered):
                continue
            # Several dimension triples are not several alternative sets of
            # overall bounds. Material parsing binds placed operands independently.
            if (multi and m.re is _XYZ and not _GLOBAL.search(sentence[:m.start()])
                    and not _REPLACE.search(sentence[:m.start()])):
                continue
            if _ambiguous(sentence, m):
                continue
            if m.re is _ORIGIN_FACE:
                # This constrains Z only. Face centre and bounding-box
                # centre need not coincide in the transverse plane.
                if not sentence[m.end():].strip().startswith(("上", "下", "附", "左", "右", "偏")):
                    facts.append(dict(source=m[0], kind="min" if m["side"] == "底面" else "max",
                                      axis="Z", value=0))
                continue
            tokens = measurements(m[0])
            if m.re is _COUNT:
                count = int(tokens[0][2]) if tokens else 1
                if count > 0:
                    facts.append(dict(source=m[0], kind="solid_count", value=count))
                continue
            scale = default_scale ** 3 if m.re is _VOLUME else default_scale
            values = [length_mm(v, unit, scale) for _, _, v, unit in tokens]
            cubic = bool(re.search(r"立方|cubic|³|(?:m|米)\s*\^?\s*3\b", m[0], re.I))
            if m.re is _VOLUME:
                if len(values) == 1 and values[0] > 0 and (cubic or not _END_UNIT.search(m[0])):
                    facts.append(dict(source=m[0], kind="volume", value=values[0]))
                continue
            if cubic or not values:
                continue
            if m.re is _FACE_CENTER:
                # Only the supporting plane is a global bound. The two
                # in-plane coordinates need separate evidence.
                if len(values) == 3 and directions <= {"Z"}:
                    bottom = m["side"].lower().startswith(("底", "下", "bottom"))
                    facts.append(dict(source=m[0], kind="min" if bottom else "max",
                                      axis="Z", value=values[2]))
                continue
            if m.re is _END_PAIR:
                if len(values) != 6 or len(directions) != 1:
                    continue
                points = [values[:3], values[3:]]
                axes = [a for a, x, y in zip("XYZ", *points) if x != y]
                if len(axes) == 1 and axes[0] in directions:
                    facts.append(dict(source=m[0], kind="end_centers", axis=axes[0], points=sorted(points)))
                continue
            if m.re is _ORDERED:
                axes = (m["a"] + m["b"] + m["c"]).upper()
                if len(set(axes)) != 3:
                    continue
                kinds = ["extent"] * 3
            elif m.re in (_XYZ, _CENTER):
                axes = "XYZ"
                kinds = ["extent" if m.re is _XYZ else "center"] * 3
            elif m.re is _CORNER:
                # A corner of one operand is not a bound of an assembly.
                if (multi or len(list(_CORNER.finditer(text))) != 1) and not _GLOBAL.search(sentence[:m.start()]):
                    continue
                axes = "XYZ"
                kinds = ["min" if m["corner"].lower().startswith(("min", "最小")) else "max"] * 3
            elif m.re is _RANGE:
                if len(values) != 2 or values[0] >= values[1]:
                    continue
                axes = m["axis"].upper() * 2
                kinds = ["min", "max"]
            elif m.re is _BOUND:
                axes = (m["axis"] or "Z").upper()
                label = (m["side"] or m["kind"]).lower()
                if label.startswith(("min", "底", "最小", "bottom")):
                    kinds = ["min"]
                elif label.startswith(("max", "顶", "最大", "top")):
                    kinds = ["max"]
                else:
                    kinds = ["center"]
            else:
                axis = m["label"][0].lower()
                axes = _EXTENT_AXES.get(axis, axis.upper())
                kinds = ["extent"]
            if len(values) != len(axes) or (kinds[0] == "extent" and min(values) <= 0):
                continue
            for axis, kind, value in zip(axes, kinds, values):
                facts.append(dict(source=m[0], kind=kind, value=value, axis=axis))
    return facts
