"""Bind complete, ordered construction clauses before any model or kernel call.

Only explicit world frames, signed distances and unambiguous operands have a
local interpretation. An unconsumed word invalidates this shortcut. Selection,
stateful edits, inferred dimensions and free design stay with the normal loop.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import math
import re

from core.explicit_dimensions import _LENGTH, _factor, global_length_scale
from core.material_requirements import valid_material
from core.region_dimensions import (
    _CORNERS, _DIAGONAL, _FACE, _POINT, _SIZE, _VAL, _face, _point_pair, _values,
)

_AXES = "XYZ"
_BOX = r"(?:长方体|矩形块|方块|块体)"
_START = r"(?:请|帮我)?(?:创建|新建|生成|建立|做|建造|构造)(?:一[个块])?"
_ADD = r"(?:增加|添加|加上|加|并入|合并|并上|融合)"
_CUT = r"(?:从中减去|切除|减去|切去|扣除|挖掉)"
_NEXT = r"(?:并且|然后|接着|并|先|再)?"
_ORDER = r"[XYZ](?:,?[XYZ]){2}"
_DIM = r"(?:半径|直径)"
_SIGN = r"(?:[+\-正负][XYZ]|[XYZ]轴?[+\-正负])"
_REQ = r"(?:要求|需|保持|保留|形成|使|两个?部分|两者|二者)?"
_END = r"(?:合并为?|融合为?|成为|生成|作为)?(?:一个|单一|单个)实体"
_SUFFIX = re.compile(rf"{_REQ}(?P<claim>{_END}|连成一体|连为一体|"
                     r"(?:空腔|内腔|空区)(?:需|应|须|必须)?(?:与|和)外界(?:连通|相通)|"
                     r"(?:封闭|密闭|密封)的?(?:空腔|内腔))(?=,|$)")


class _Incomplete(ValueError):
    """A parse that cannot authorize a local construction."""


def _require(value):
    if not value:
        raise _Incomplete


def _order(raw):
    result = (raw or _AXES).replace(",", "").upper()
    _require(len(result) == 3 and set(result) == set(_AXES))
    return result


def _axis(raw):
    key = next(k for k in _AXES if k in raw.upper())
    return key, -1 if "-" in raw or "负" in raw else 1


def _finite(values):
    _require(all(math.isfinite(v) and abs(v) <= 1e6 for v in values))
    return values


@dataclass(frozen=True)
class Contract:
    """Immutable physical obligations. Graph lowering is a separate operation."""
    encoded: str
    # For a centered attachment keep the construction relationship as well
    # as the independently resolved world limits in the material target.
    attachment: tuple[int, str, int] | None = None

    @property
    def rows(self):
        return json.loads(self.encoded)


class _Cursor:
    def __init__(self, text, scale):
        self.scale = scale
        self.text = text
        self.pos = 0
        self.order = ""
        self.attach = None
        self.regions = []
        self.sources = []
        self.rows = []
        # Keep source offsets and never split a triple on internal commas.
        chars, offsets = [], []
        for i, c in enumerate(text):
            if c.isspace() and c != "\n":
                continue
            chars.append("," if c in "，、。；;\n" else "-" if c in "−－" else "+" if c == "＋" else c)
            offsets.append(i)
        self.raw = "".join(chars)
        self.offsets = offsets

    def quote(self, start):
        return self.text[self.offsets[start]:self.offsets[self.pos - 1] + 1]

    def take(self, pattern):
        rule = re.compile(pattern, re.I) if isinstance(pattern, str) else pattern
        m = rule.match(self.raw, self.pos)
        if m:
            self.pos = m.end()
        return m

    def values(self, raw, count=1):
        numbers = _finite(_values(raw, self.scale))
        _require(len(numbers) == count)
        return numbers

    def pair(self, first, second):
        a, b = _point_pair(first, second, self.scale)
        _require(len(a) == len(b) == 3)
        return _finite(a), _finite(b)

    def length(self, raw):
        n, = self.values(raw)
        _require(n > 0)
        return n

    def header(self):
        unit = self.take(rf"(?:单位(?:均为|为|是|[:：=])?|(?:用|按|以))({_LENGTH})(?:作为单位|为单位)?(?=,|$)")
        if unit:
            _require(_factor(unit[1]) == self.scale)
            return True
        m = self.take(rf"(?:以下|所有|各)?(?:{_BOX}|实体|区域)(?:均|都)?(?:用|按|以)"
                      rf"最小角点(?:和|与|及|,)(?:沿|按)?(?:世界)?({_ORDER})(?:轴)?"
                      r"(?:正方向|正向|方向)?的?尺寸(?:表示|定义|给出|描述)?(?=,|$)")
        if m:
            _require(not self.order)
            self.order = _order(m[1])
            return True
        return False

    def box(self):
        noun = self.take(_BOX)
        if noun:
            self.take(",")
        for pattern in (_CORNERS, _DIAGONAL):
            if m := self.take(pattern):
                lo, hi = self.pair(m["low"], m["high"])
                if pattern is _DIAGONAL:
                    lo, hi = list(map(min, lo, hi)), list(map(max, lo, hi))
                _require(noun or self.take(rf"的?{_BOX}"))
                _require(all(x < y for x, y in zip(lo, hi)))
                return dict(type="box", low=lo, high=hi)
        # A coordinate alone has no meaning without a declared origin convention.
        anchor = self.take(r"(?:世界|全局)?(?:最小角点?)(?:坐标)?(?:为|在|位于|是|[:：=])?")
        _require(anchor or self.order)
        point = self.take(_POINT)
        _require(point)
        lo = self.values(point[0], 3)
        if not noun:
            noun = self.take(rf"的?{_BOX}")
        self.take(",")
        size = self.take(_SIZE)
        _require(size)
        order = _order(size["order"] or self.order)
        _require(not self.order or order == self.order)
        _require(size["order"] or self.order or re.search(r"[x×*]", size["size"], re.I))
        dims = dict(zip(order, self.values(size["size"], 3)))
        _require(min(dims.values()) > 0)
        hi = _finite([x + dims[k] for k, x in zip(_AXES, lo)])
        _require(noun or self.take(rf"的?(?:{_BOX}|实体)"))
        return dict(type="box", low=lo, high=hi)

    def cylinder(self):
        noun = self.take(r"(?:实心)?圆柱体?,?")
        size = self.take(rf"({_DIM})(?:为|是|[:：=])?({_VAL})")
        _require(size)
        radius = self.length(size[2]) / (2 if size[1] == "直径" else 1)
        _require(noun or self.take(r"的?(?:实心)?圆柱体?"))
        self.take(",")
        path = self.take(rf"(?:轴线|轴心线|中心轴线|两端(?:面)?圆心)(?:分别)?(?:为|是|从|由|[:：=])?"
                         rf"({_POINT})(?:到|至|与|和|,)({_POINT})")
        _require(path)
        a, b = self.pair(path[1], path[2])
        _require(math.dist(a, b) > 1e-5)
        return dict(type="cylinder", start=a, end=b, radius=radius)

    def placement(self):
        """A rectangular cross-section centered on a signed planar end."""
        start = self.pos
        frame = self.take(rf"在(?:(?:它|该实体|主体|其)的?)?({_FACE})(?:的)?(?:正)?中心(?:处)?"
                          rf"{_ADD}(?:一[个块])?(?:{_BOX}|矩形)(?:凸台|凸起|块)?,?")
        if not frame:
            return False
        _require(len(self.regions) == 1 and self.regions[0]["type"] == "box" and not self.rows)
        axis, side = _face(frame[1])
        sign = 1 if side == "max" else -1
        dims = {}
        for n in range(3):
            if n:
                _require(self.take(","))
            item = self.take(rf"(?:沿|朝|向)?({_SIGN}|[XYZ])(?:轴)?(?:方向|向)?(向外|外)?"
                             rf"(伸出|凸出|突出|宽|高|长|尺寸)(?:度)?(?:为|是|[:：=])?({_VAL})")
            _require(item)
            k, direction = _axis(item[1])
            _require(k not in dims)
            if k == axis:
                _require((len(item[1]) == 1 or direction == sign)
                         and (item[2] or item[3] in ("伸出", "凸出", "突出")))
            else:
                _require(len(item[1]) == 1 and not item[2] and item[3] in ("长", "宽", "高", "尺寸"))
            dims[k] = self.length(item[4])
        self.take(r",(?:根部|底面)(?:贴合|与端面贴合|与该面贴合)(?:端面|该面)?(?=,|$)")
        lo, hi = [], []
        base = self.regions[0]
        for k, a, b in zip(_AXES, base["low"], base["high"]):
            width = dims[k]
            if k == axis:
                low = b if sign > 0 else a - width
            else:
                _require(width < b - a)
                low = (a + b - width) / 2
            lo.append(low)
            hi.append(low + width)
        self.attach = len(self.regions), axis, sign
        self.regions.append(dict(type="box", low=_finite(lo), high=_finite(hi)))
        self.sources.append(self.quote(start))
        return True

    def drilling(self):
        start = self.pos
        entry = self.take(rf"(?:从|由)({_POINT}),?(?:沿|向|朝)({_SIGN})(?:轴)?(?:方向|向)?"
                          r"(?:钻|打|开|钻削)(?:一[个处])?")
        if not entry:
            return False
        _require(len(self.regions) == 1 and self.regions[0]["type"] == "box")
        base = self.regions[0]
        axis, sign = _axis(entry[2])
        point = self.values(entry[1], 3)
        noun = self.take(r"(?:平底)?盲孔,?")
        size = self.take(rf"({_DIM})(?:为|是|[:：=])?({_VAL}),?深度?(?:为|是|[:：=])?({_VAL})")
        _require(size and (noun or self.take(r"的?(?:平底)?盲孔")))
        diameter = self.length(size[2]) * (2 if size[1] == "半径" else 1)
        depth = self.length(size[3])
        positions = {}
        for k, a, b, value in zip(_AXES, base["low"], base["high"], point):
            if k == axis:
                _require(abs(value - (a if sign > 0 else b)) <= 1e-7 and depth < b - a)
            else:
                _require(a + diameter / 2 < value < b - diameter / 2)
                positions[k] = value
        self.rows.append(dict(kind="bore_group", source=self.quote(start), axis=axis,
                              diameter=diameter, depth=depth, count=1, through=False, positions=[positions],
                              entry=dict(side="min" if sign > 0 else "max", value=point[_AXES.index(axis)])))
        return True

    def operand(self):
        start = self.pos
        cut = False
        if not self.regions:
            _require(self.take(_START) or self.order and self.take(r"从|以|取"))
        else:
            self.take(_NEXT)
            if self.placement() or self.drilling():
                return
            cut = bool(self.take(_CUT))
            _require(cut or self.take(_ADD))
            self.take("一[个块]")
            _require(not self.rows)
        if self.take(r"(?=(?:实心)?圆柱|半径|直径)"):
            region = self.cylinder()
        else:
            region = self.box()
        if cut:
            region["operation"] = "cut"
        self.regions.append(region)
        self.sources.append(self.quote(start))

    def parse(self):
        self.take(",*")
        while self.header():
            _require(self.take(",+"))
        count = None
        tail = False
        while self.pos < len(self.raw):
            start = self.pos
            if self.regions and (claim := self.take(_SUFFIX)):
                tail = True
                if re.fullmatch(_END, claim["claim"]):
                    _require(count is None)
                    count = dict(kind="solid_count", value=1, source=self.quote(start))
                else:
                    role = ("connected" if claim["claim"].startswith("连") else
                            "open_void" if "外界" in claim["claim"] else "sealed_void")
                    _require(not any(r.get("relation") == role for r in self.rows))
                    self.rows.append(dict(kind="relation", relation=role, source=self.quote(start)))
            else:
                _require(not tail and len(self.regions) + len(self.rows) < 16)
                self.operand()
            _require(self.pos > start)
            if self.pos != len(self.raw):
                _require(self.take(",+") or re.match(r"(?:先|再|并|然后|接着)", self.raw[self.pos:]))
        material = dict(kind="material", regions=self.regions)
        _require(valid_material(material))
        relations = {r["relation"] for r in self.rows if r["kind"] == "relation"}
        _require(not {"open_void", "sealed_void"} <= relations)
        if relations & {"open_void", "sealed_void"}:
            _require(any(r.get("operation") == "cut" for r in self.regions))
        if "connected" in relations:
            _require(any(not r.get("operation") for r in self.regions[1:]))
        rows = [dict(material, source=" · ".join(self.sources)), *self.rows]
        if count:
            rows.append(count)
        return Contract(json.dumps(rows, ensure_ascii=False, allow_nan=False), self.attach)


def _stock_frame(head):
    """An explicit, single Cartesian stock. Consume the entire stock clause."""
    from core.explicit_dimensions import _CORNER, _RANGE, _VALUE, _XYZ, extract_explicit, measurements

    _require("#" not in head and "@" not in head)
    # Accept a coordinate interval in words only inside a new complete
    # XYZ frame. A single "from ... to ..." could be a request to move.
    interval = re.compile(
        rf"(?P<axis>[XYZ])\s*(?:轴|向)?\s*(?:范围|区间)?\s*从\s*{_VALUE}\s*(?:到|至)\s*{_VALUE}", re.I)
    ranges = sorted([*_RANGE.finditer(head), *interval.finditer(head)], key=lambda m: m.start())
    if ranges:
        _require(len(ranges) == 3 and set(_AXES) == {m["axis"].upper() for m in ranges})
        facts = []
        for m in reversed(ranges):
            axis = m["axis"].upper()
            a, b = measurements(m[0])
            _require(bool(a[3]) == bool(b[3]) and a[2] < b[2])
            facts.extend([dict(kind=k, axis=axis, value=v, source=m[0]) for k, v in (("min", a[2]), ("max", b[2]))])
            head = head[:m.start()] + "#" + head[m.end():]
        _require(re.fullmatch(rf"{_START}{_BOX}###", re.sub(r"[\s,，、。；;]", "", head)))
        low, high = [[next(r["value"] for r in facts if r["axis"] == a and r["kind"] == kind)
                      for a in _AXES] for kind in ("min", "max")]
        return facts, low, high

    facts = extract_explicit(head)
    _require(len(facts) == 6)
    dim, = {r["source"] for r in facts if r["kind"] == "extent"}
    corner, = {r["source"] for r in facts if r["kind"] in ("min", "max")}
    _require(_XYZ.fullmatch(dim) and _CORNER.fullmatch(corner))
    header = re.sub(r"[\s,，、。；;]", "", head.replace(dim, "#", 1).replace(corner, "@", 1))
    _require(re.fullmatch(rf"{_START}(?:{_BOX}(?:尺寸)?#@|{_BOX}@(?:尺寸)?#|#的?{_BOX}@)", header))
    sizes = [next(r["value"] for r in facts if r["axis"] == a and r["kind"] == "extent") for a in _AXES]
    _require(min(sizes) > 0)
    anchor = [next(r for r in facts if r["axis"] == a and r["source"] == corner) for a in _AXES]
    low = [r["value"] - (d if r["kind"] == "max" else 0) for r, d in zip(anchor, sizes)]
    high = [a+b for a, b in zip(low, sizes)]
    return facts, low, high


def _section_construction(text):
    """Lower only a fully located, fully consumed group of straight subtractions.

    Width, depth, position and entry come from user text, never from a proposed
    cutter or from the final bounds. A partial description remains a normal
    Agent task, with individual checks but no authority to complete it locally.
    """
    from core.section_requirements import (
        _ALONG, _DEPTH, _EQ, _FEATURE, _LANDMARK, _OFFSET, _QUANTITY, _SIDE, _SIDES_CLOSED, _WIDTH, parse,
    )

    group = parse(text)
    punctuation = " ,，、。；;.\n\t"
    _require(group and not text[group.end:].strip(punctuation))
    spec = group.row
    required = {"kind", "count", "width", "depth", "axis", "along", "face", "through", "datum", "positions", "source"}
    _require(set(spec) - {"closed", "equal", "relative"} == required)
    _require(1 <= spec["count"] == len(spec["positions"]) <= 8)
    _require(len(text) <= 300 and not re.search(r"立方|cubic|³|\^|(?:mm|cm|毫米|厘米)3", text, re.I))
    facts, low, high = _stock_frame(text[:group.start].strip(punctuation))
    # Consume measured phrases. A second operation, a prohibition or an
    # unverified property must keep the fallback path, even without numbers.
    quote = spec["source"]
    _require(re.match(r"(?:在)?(?:顶面|上表面|底面|下表面|左侧面|右侧面|[+-][XYZ]\s*面)上?(?:开|切出|加工)", quote, re.I))
    _require(1 <= len(_FEATURE.findall(quote)) == len(_QUANTITY.findall(quote)) <= 2)
    _require(len(re.findall("贯通|贯穿", quote)) == 1)
    rest = re.sub(r"开|切出|加工", "", quote, count=1)
    position = _OFFSET if "relative" in spec else _LANDMARK
    for phrase in (position, _WIDTH, _DEPTH, _SIDE, _ALONG):
        rest, n = phrase.subn(" ", rest)
        _require(n == 1)
    for phrase in (_QUANTITY, _FEATURE, _SIDES_CLOSED, _EQ):
        rest = phrase.sub(" ", rest)
    rest = re.sub(rf"{spec['axis']}\s*(?:轴|方向|向)?", "", rest, flags=re.I)
    _require(not re.sub(r"(?:贯通|贯穿|矩形|平行|的|直|在|上|[，。、,;；\s])", "", rest))
    width = _AXES.index(spec["axis"])
    entry = _AXES.index(spec["face"][1])
    _require(spec["depth"] < high[entry]-low[entry])
    regions = [dict(type="box", low=low, high=high)]
    last = low[width]
    shift = {"min": 0, "center": spec["width"]/2, "max": spec["width"]}[spec["datum"]]
    for value in spec["positions"]:
        if spec.get("relative") == "min":
            value = low[width] + value
        elif spec.get("relative") == "max":
            value = high[width] - value
        lo, hi = low.copy(), high.copy()
        lo[width], hi[width] = value-shift, value-shift+spec["width"]
        _require(last < lo[width] < hi[width] < high[width])
        last = hi[width]
        if spec["face"][0] == "-":
            hi[entry] = low[entry] + spec["depth"]
        else:
            lo[entry] = high[entry] - spec["depth"]
        regions.append(dict(type="box", operation="cut", low=lo, high=hi))
    material = dict(kind="material", regions=regions)
    _require(valid_material(material))
    rows = [dict(material, source=text), *facts, spec]
    return Contract(json.dumps(rows, ensure_ascii=False, allow_nan=False))


def construction(text):
    """No guessed roles. A failed parse leaves the regular Agent path available."""
    if (not isinstance(text, str) or not 1 <= len(text) <= 2048
            or re.search(r"(?<=[\d.])\s+(?=[\d.])", text)
            or not re.search(r"[(（\[]|从", text)):
        return None
    scale = global_length_scale(text)
    if scale is None:
        return None
    try:
        return _Cursor(text, scale).parse()
    except (ValueError, OverflowError, IndexError):
        pass
    try:
        return _section_construction(text)
    except (ValueError, OverflowError, IndexError, StopIteration):
        return None
