"""Local, auditable wording for straight cut relations, independent of feature and product names.

A user target is the only thing emitted here. A plan can pick nominal lengths,
but it cannot confer permission, infer a datum from a label, or add a target.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import re

from core.explicit_dimensions import global_length_scale, length_mm, measurements

KIND = "cut_section"
AXES = ("X", "Y", "Z")
_SIDES = tuple(s + a for a in AXES for s in "+-")
_COUNT = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8,
          "one": 1, "two": 2, "both": 2, "three": 3, "four": 4}
_FEATURE = re.compile(
    r"槽|切口|缺口|切除区|切削(?:区|截面|特征)|凹口|直通道|"
    r"(?:两|二|三|四|[2-9]|第[一二三四\d]+|这两|这几)处|"
    r"\b(?:slots?|channels?|notches|notch|grooves?|cutouts?|cuts?)\b", re.I)
_OPTION = re.compile(
    r"(?<!不)(?:允许|可以|可|不必|无需|不用|不要求|不需要|取消|解除|不强制|不必保持|可以不|无需保持)\s*"
    r"(?:两[处边侧]|两[条道个]?槽)?(?:再|保持)?(?:宽度)?(?:不)?(?:等宽|(?:相同|一致|一样|相等|不同|相异)宽度?)|"
    r"宽度?(?:可以|可|无需|不必|不要求|不用|不需要)(?:不)?(?:相同|一致|一样|相等|不同|相异)|"
    r"(?:不要求|无需|不必|不用|不需要|允许|可以)(?:两者|两侧|二者)?宽度?(?:不)?(?:相同|相等|一样|一致|不同)|"
    r"\b(?:need not|do not need to|don't have to|may not|needn't)\s+(?:be |have )?(?:of )?(?:the )?"
    r"(?:equal|same)[ -]?widths?\b|\b(?:unequal|different) widths? (?:are )?(?:allowed|permitted)\b", re.I)
_EQ = re.compile(r"等宽|(?:同样|相同)宽(?:度)?|(?:宽度?|槽宽)(?:要|须|必须|都|需|保持|应|为|完全|是否|均)*"
                 r"(?:一致|一样|相等|相同)|一样宽|同宽|"
                 r"\b(?:same|equal)[ -]?widths?\b|\bwidths? (?:must be |are )?equal\b", re.I)
_SIDES_CLOSED = re.compile(
    r"(?:完整(?:的)?(?:切削)?截面|截面(?:保持|必须|应|需)?完整|不能开边|不(?:允许|得|可)开边|"
    r"(?:两侧|双侧|两边)(?:都|必须|要|需|各|和底部|及底部|均|保)*留(?:料|壁)|"
    r"\b(?:full (?:width |cross[ -])?section|closed sides|both sides intact)\b)", re.I)
_RELEASE = re.compile(r"(?<!不)(?:允许开边|可以开边|可开边|允许侧面开口|允许侧向开口|open sides? (?:allowed|permitted))", re.I)
_AMBIGUOUS = re.compile(r"大约|大概|不超过|约(?=[为\d ])|至少|至多|不小于|不大于|不得小于|最多|最少|"
                        r"(?:不要求|不必|不需要|无需|不用|不要|不可|不能|禁止|别|无需保持|不应|不允许)\s*"
                        r"(?:再|保持|把|将|设|改|用|求|限定|限制|指定|该|这|两|条|道|个|处|槽|的|[XYZ]|向|沿|\s){0,16}"
                        r"(?:宽|深|中心|[左右]边|\d)|(?:宽度?|深度?)(?:不为|不必|不要|不可|不能|不应|不要求)|"
                        r"不要(?:设|改|把|将|等宽|一样宽|相同)|不(?:得|允许|能|可|用|会|是|宜|想)?等宽|不(?:为|是|等于)\s*\d|宽度不同|[<≈>~～≤≥]|或(?:者)?|"
                        r"\b(?:at least|about|or|approx(?:imately)?|unequal|not equal|must not|do not)\b", re.I)
_NUMBER = r"[+\-−]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?"
_UNIT = r"(?:millimet(?:er|re)s?|mm|cm|inch(?:es)?|[μµu]m|m|毫米|厘米|公分|微米|英寸|米)"
_LENGTH = rf"{_NUMBER}\s*(?:{_UNIT})?"
_LINK = r"\s*(?:(?:都|均|各|要|需|应|须|必须|保持|固定|分别|度|改|调|设|变|修改|调整){0,6}[成为到是:=：]?|(?:is|of|to|must be)\b)\s*"
_WIDTH = re.compile(rf"(?:宽(?:度)?|\bwidths?\b){_LINK}(?P<a>{_LENGTH})|(?P<b>{_LENGTH})\s*(?:宽(?!\s*\d)|\bwide\b)", re.I)
_WIDTH_BAND = re.compile(rf"(?P<b>{_LENGTH})\s*(?:±|\+/-)\s*{_LENGTH}\s*(?:宽|\bwide\b)", re.I)
_DEPTH = re.compile(rf"(?:深(?:度)?|\bdepth\b){_LINK}(?P<a>{_LENGTH})|(?P<b>{_LENGTH})\s*(?:深(?!\s*\d)|\bdeep\b)", re.I)
_PLANE = re.compile(rf"(?:在|沿|取|at\s+)?\s*([xyz])\s*=\s*({_LENGTH})\s*(?:处|的)?\s*(?:截面|剖面|截线|section)", re.I)
_PLUS_MINUS = re.compile(rf"\s*(?:±|\+/-)\s*({_LENGTH})", re.I)
_MARK = r"(?:左(?:侧)?(?:边界|边缘|边|端面?)|右(?:侧)?(?:边界|边缘|边|端面?)|最小(?:值|边界|面)?|最大(?:值|边界|面)?|中心(?:线|坐标)?|中线|min(?:imum)?|max(?:imum)?|cent(?:re|er)(?:s|ed)?)"
_POINT_LINK = r"(?:(?:分别|固定|应|需|均|为|改|调|设|到|是|在|位于|at|to|are|is|:|：)\s*){0,5}"
_SEQUENCE = (rf"(?P<first>{_LENGTH})(?:\s*(?:、|和|与|及|and|,|，)\s*"
             rf"(?:[XYZ]\s*=\s*)?{_LENGTH})*")
_LANDMARK = re.compile(
    rf"(?:(?P<pre>[XYZ])\s*(?:轴|向)?\s*)?(?P<datum>{_MARK})\s*{_POINT_LINK}"
    rf"(?P<post>[XYZ])?\s*{_POINT_LINK}(?:=)?\s*{_SEQUENCE}", re.I)
_OFFSET = re.compile(
    rf"(?P<datum>{_MARK})\s*(?:分别)?(?:距离?|离|相对)\s*(?P<post>[XYZ])\s*(?:轴|向)?\s*"
    rf"(?P<base>最小|最大|min|max)\s*(?:面|边界|端|值)?\s*{_POINT_LINK}{_SEQUENCE}", re.I)
_ALONG = re.compile(r"(?:沿|平行于|parallel to|along|through)\s*[-+−正负]?\s*([XYZ])(?!\s*(?:轴|方向|向)?\s*(?:的)?(?:等宽|宽|width))(?:轴|向|方向)?|"
                    r"([XYZ])(?:轴|向|方向)?(?:贯通|贯穿|方向的?直槽)", re.I)
_WIDTH_AXIS = re.compile(r"([XYZ])\s*(?:轴|方向|向)?\s*(?:的)?\s*(?:等宽|宽|width)|"
                         r"(?:宽度?沿|width along)\s*([XYZ])", re.I)
_MEMBER = re.compile(r"第\s*([一二两三四五六七八]|\d{1,2})\s*(?:道|条|处|个|槽|组)|\b(first|second|third|fourth)\b", re.I)
_QUANTITY = re.compile(r"(?<![第\d.])([一二两三四五六七八]|\d{1,2})\s*(?:道|条|处|个|组|(?=槽))(?!实体|零件|物件|模型|长方体|方块)|"
                       r"\b(one|two|both|three|four|\d{1,2})\s+(?=(?:straight |rectangular |parallel |equal.width |"
                       r"the )*(?:slot|channel|notch|cut|groove))", re.I)
_SIDE = re.compile(r"(顶面|上表面|上面|底面|下表面|下面|左侧面|右侧面|\btop\b|\bbottom\b|[+-][XYZ]\s*(?:面|端面))", re.I)
_OPEN = re.compile(r"开边|边缘开口|侧面开口|侧向开口|open side", re.I)
_LIMIT = 32


def _number(value):
    return type(value) in (float, int) and abs(value) <= 1e6 and math.isfinite(value)


def valid_cut_section(row):
    """Strict data boundary for inherited constraints. No inferred executable expressions."""
    if not isinstance(row, dict) or row.get("kind") != KIND or row.keys() - {
        "kind", "axis", "along", "face", "count", "index", "equal", "width", "depth", "closed",
        "datum", "positions", "station", "relative", "through", "width_tolerance",
    }:
        return False
    if not any(k in row for k in ("width", "equal", "positions", "closed")):
        return False
    if any(row[k] is not True for k in ("equal", "closed", "through") if k in row):
        return False
    if any(row[k] not in AXES for k in ("axis", "along") if k in row):
        return False
    if "relative" in row and (row["relative"] not in ("min", "max") or "axis" not in row):
        return False
    if "width_tolerance" in row and (not _number(row["width_tolerance"])
                                    or not 0 < row["width_tolerance"] < row.get("width", 0)):
        return False
    if "face" in row and row["face"] not in _SIDES:
        return False
    axes = [row[k][-1] for k in ("axis", "along", "face") if k in row]
    if len(axes) != len(set(axes)):
        return False
    if any(not _number(row[k]) or row[k] < .001 for k in ("width", "depth") if k in row):
        return False
    if "count" in row and (type(row["count"]) is not int or not 1 <= row["count"] <= _LIMIT):
        return False
    n = row.get("count", _LIMIT)
    if "index" in row and (type(row["index"]) is not int or not 1 <= row["index"] <= n):
        return False
    if row.get("equal") and (n == 1 or "index" in row):
        return False
    if ("datum" in row) != ("positions" in row) or row.get("relative") and "datum" not in row:
        return False
    if "positions" in row:
        pos = row["positions"]
        if (row["datum"] not in ("min", "max", "center") or not isinstance(pos, list)
                or not 1 <= len(pos) <= n or not all(_number(v) for v in pos)
                or "count" in row and "index" not in row and len(pos) != n
                or "index" in row and len(pos) != 1 or len(pos) != len(set(pos))
                or row.get("relative") and min(pos) < 0):
            return False
    if "station" in row:
        station = row["station"]
        if (not isinstance(station, list) or len(station) != 2 or station[0] not in AXES or not _number(station[1])
                or station[0] != row.get("along") or row.get("through")):
            return False
    return True


def _ordinal(m):
    name = (m[1] or m[2]).lower()
    if name.isdigit():
        return int(name)
    return {**_COUNT, "first": 1, "second": 2, "third": 3, "fourth": 4}[name]


@dataclass(frozen=True)
class Parsed:
    start: int
    end: int
    used: frozenset
    row: dict


def _matches(regex, text):
    return {next(x for x in m.groups() if x).upper() for m in regex.finditer(text)}


def release(text):
    return bool(_OPTION.search(text)), bool(_RELEASE.search(text))


def _connected_end(text, start, end):
    """Bind adjacent qualifiers only to a single, already named group.

    Never bridge an unrelated sentence, a second action or conflicting
    cardinalities. Preserve the original offsets including punctuation.
    """
    if end == len(text):
        return end
    first = text[start:end]
    numbers = {_ordinal(m) for m in _QUANTITY.finditer(first)}
    first_named = re.search(r"槽|缺口|切口|切除区|\b(?:slots?|notches|grooves?|cuts?)\b", first, re.I)
    if not first_named:
        return end
    for _ in range(2):
        boundary = re.search(r"[。；;\n!?！？]", text[end+1:])
        following = end+1+boundary.start() if boundary else len(text)
        tail = text[end+1:following].strip()
        if not tail or following-start > 300 or re.search(
                r"另外|另[开一有加]|另两|新增|再|创建|增加|开[一两三四]|不同的|另一组|各自|而是|修改|改为|"
                r"孔|柱|凸|台阶|外形|整体|主体|毛坯|零件|底座|壁厚|\b(?:bores?|holes?|stock|body|ribs?)\b", tail, re.I):
            break
        count = _QUANTITY.match(tail.lstrip("这"))
        named = first_named[0].casefold()
        count_matches = (count and numbers == {_ordinal(count)}
                         and named in tail[:count.end()+10].casefold())
        explicit = re.match(r"上述|这些|它们|二者|两者|\b(?:these|their)\b", tail, re.I)
        if explicit and (next_name := _FEATURE.search(tail)) and next_name[0].casefold() != named:
            break
        if not (count_matches or explicit):
            break
        if not any(p.search(tail) for p in (_LANDMARK, _OFFSET, _EQ, _WIDTH, _DEPTH, _SIDES_CLOSED, _OPTION)):
            break
        if _WIDTH.search(text[start:end]) and _WIDTH.search(tail):
            break
        end = following
        if not boundary:
            break
    return end


def parse(text):
    """Identify a single unambiguous group. Keep every unmatched number available to the normal grounder."""
    if not text or len(text) > 12000 or not (feature := _FEATURE.search(text)):
        return None
    # Start at the feature. Only extend to an explicit continuation of this group.
    left = max(text.rfind(ch, 0, feature.start()) for ch in "。；;\n!?！？") + 1
    end = re.search(r"[。；;\n!?！？]", text[feature.end():])
    right = feature.end() + end.start() if end else len(text)
    if right-left > 600:
        return None
    start = max(left, text.rfind("，", left, feature.start())+1, text.rfind(",", left, feature.start())+1)
    previous = text[left:start].strip(" \t，,")
    if _ALONG.match(previous) and re.fullmatch(
            r"(?:沿|平行于)?\s*[-+−正负]?\s*[XYZ]\s*(?:轴|方向|向)?\s*(?:贯通|贯穿)?", previous, re.I):
        start = left
    for plane in _PLANE.finditer(text, left, start):
        if not text[plane.end():start].strip(" ,，的上"):
            start = plane.start()
    right = _connected_end(text, start, right)
    phrase = text[start:right]
    scrub = _OPTION.sub(lambda m: " "*len(m[0]), phrase)
    if re.search(r"\s{32}", scrub):
        return Parsed(start, right, frozenset(), dict(kind="unknown", source=phrase[:300]))
    equal, closed = bool(_EQ.search(scrub)), bool(_SIDES_CLOSED.search(scrub))
    widths = list(_WIDTH.finditer(scrub))
    for band in _WIDTH_BAND.finditer(scrub):
        widths = [m for m in widths if m.end() <= band.start() or m.start() >= band.end()]
        widths.append(band)
    # Do not bind stock, wall or bore dimensions to the negative space.
    at = feature.start()-start
    widths = [m for m in widths if (m.end() >= at or re.fullmatch(
        r"\s*(?:的|直|长|矩形|平行|条|道|个|一|两|二|切削|方|凹|\s|straight|rectangular)*", scrub[m.end():at], re.I))
        and not re.search(
        r"整体|总宽|外形|板宽|壁宽|主体|毛坯|外径|长方体|\b(?:overall|stock|wall)\b",
        scrub[max(0, m.start()-7):m.start()+1], re.I)]
    offsets = list(_OFFSET.finditer(scrub, at))
    landmarks = [m for m in _LANDMARK.finditer(scrub, at)
                 if not any(d.start() <= m.start() < d.end() for d in offsets)]
    landmarks.extend(offsets)
    if not (equal or closed or widths or landmarks):
        return None
    source = phrase.strip()  # Preserve the exact original quote for review.
    uncertain = frozenset(start+i for i, _, _, _ in measurements(phrase))
    unknown = Parsed(start, right, uncertain, dict(kind="unknown", source=source[:300]))
    if (_AMBIGUOUS.search(scrub) or len(source) > 300 or len(landmarks) > 1
            or re.search(r"槽|切口|切削|缺口", text[right:]) and re.search(r"[宽深]|截面|中心", text[right:])
            or landmarks and re.search(r"相对|距|偏移|离\s*[XYZ]", scrub, re.I) and not offsets
            or re.search(r"[孔壁]宽|孔深|壁厚|孔中心|槽间距", scrub)
            or re.search(r"不(?:要|用|能|可|得|是|需要|必)?(?:保持|要求)?(?:完整截面|截面完整|等宽|相同宽|同宽)", scrub)
            or re.search(r"分别(?:宽|深)(?:度)?\s*\d|宽度?\s*(?:分别)?(?:为)?\s*\d+(?:\.\d+)?(?:\s*mm)?\s*(?:和|与|、)\s*\d", scrub)
            or re.search(r"(?:槽|切口).{0,12}(?:另外|另一个|另一个槽|另一组)", scrub)):
        return unknown
    scale = global_length_scale(text)
    if not scale:
        return unknown
    used = set()
    spec = {"kind": KIND}

    def values(a, b, shared=""):
        found = []
        tokens = measurements(phrase[a:b])
        if len(tokens) > 1 and tokens[-1][3] and not any(t[3] for t in tokens[:-1]):
            shared = tokens[-1][3]
        factor = measurements("1"+shared)[0][2] if shared else scale
        for i, _, value, unit in tokens:
            used.add(start+a+i)
            found.append(length_mm(value, unit, factor))
        return found

    def scalar(m):
        a, b = m.span("a" if m.groupdict().get("a") else "b")
        return values(a, b)[0]

    try:
        if widths:
            sizes = {scalar(m) for m in widths}
            if len(sizes) != 1:
                return unknown
            spec["width"] = sizes.pop()
        if "±" in scrub or "+/-" in scrub:
            if len(widths) != 1 or scrub.count("±")+scrub.count("+/-") != 1:
                return unknown
            a, b = widths[0].span("a" if widths[0].groupdict().get("a") else "b")
            pm = _PLUS_MINUS.match(scrub, b)
            if not pm:
                return unknown
            shared = measurements(pm[1])[0][3]
            spec["width"] = values(a, b, shared)[0]
            spec["width_tolerance"] = values(*pm.span(1), measurements(scrub[a:b])[0][3])[0]
        depths = [m for m in _DEPTH.finditer(scrub) if m.start() >= feature.start()-start]
        if depths:
            if len(depths) > 1:
                return unknown
            spec["depth"] = scalar(depths[0])
        if equal:
            spec["equal"] = True
        if closed:
            spec["closed"] = True
        if _OPEN.search(scrub) and closed and _RELEASE.search(scrub):
            return unknown
        along, width_axes = _matches(_ALONG, scrub), _matches(_WIDTH_AXIS, scrub)
        for match in _PLANE.finditer(scrub):
            if "station" in spec:
                return unknown
            along.add(match[1].upper())
            spec["station"] = [match[1].upper(), values(*match.span(2))[0]]
        if re.search(r"贯通|贯穿|\bthrough\b", scrub, re.I):
            spec["through"] = True
        if landmarks:
            m = landmarks[0]
            key = m["datum"]
            spec["datum"] = ("min" if re.match("左|最小|min", key, re.I) else
                             "max" if re.match("右|最大|max", key, re.I) else "center")
            width_axes.update(x.upper() for x in (m.groupdict().get("pre"), m["post"]) if x)
            width_axes.update(re.findall(r"([XYZ])\s*=", m[0].upper()))
            if offsets:
                spec["relative"] = "min" if m["base"].lower() in ("最小", "min") else "max"
            if key.startswith(("左", "右")):
                width_axes.add("X")
            spec["positions"] = sorted(values(m.start("first"), m.end()), reverse=spec.get("relative") == "max")
        for key, axes in (("axis", width_axes), ("along", along)):
            if len(axes) > 1:
                return unknown
            if axes:
                spec[key] = axes.pop()
        faces = set()
        for m in _SIDE.finditer(scrub):
            name = m[1].lower()
            faces.add({"顶面": "+Z", "上表面": "+Z", "上面": "+Z", "底面": "-Z", "下表面": "-Z",
                       "下面": "-Z", "top": "+Z", "bottom": "-Z", "左侧面": "-X", "右侧面": "+X"}.get(
                           name, name[:2].upper()))
        if len(faces) > 1:
            return unknown
        if faces:
            spec["face"] = faces.pop()
        counts = []
        for m in _QUANTITY.finditer(scrub):
            if m[0].endswith("个") and not re.match(
                    r"(?:矩形|平行|贯穿|贯通|等宽|同宽|直|凹|方|长|的|\s|沿|[XYZ]){0,14}(?:槽|切口|缺口|切除区|凹口|直通道)",
                    scrub[m.end():], re.I):
                continue
            if not _FEATURE.search(scrub[m.start():m.end()+36]):
                continue
            counts.append(_ordinal(m))
            if (m[1] or m[2]).isdigit():
                used.add(start+m.start())
        if re.search(r"两边的?槽|两侧的槽|两个位置|一对|左右两|\bboth\b", scrub, re.I):
            counts.append(2)
        if len(set(counts)) > 1:
            return unknown
        if counts:
            spec["count"] = counts[0]
        ordinals = list(_MEMBER.finditer(scrub))
        if not equal:
            numbers = {_ordinal(m) for m in ordinals if not re.match(
                r"(?:直|矩形)?槽?(?:保持不变|不动|不要变|不变|不修改|不改)", scrub[m.end():])}
            if len(numbers) > 1:
                return unknown
            if numbers:
                spec["index"] = numbers.pop()
            for m in ordinals:
                if m[1] and m[1].isdigit():
                    used.add(start+m.start(1))
            if re.search(r"(?:左|右)(?:侧|边)?(?:的)?槽|\b(?:left|right) (?:slot|groove)", scrub, re.I):
                member = 1 if re.search("左|left", scrub, re.I) else 2
                if (spec.get("axis", "X") != "X" or spec.get("count", 2) != 2
                        or spec.get("index", member) != member):
                    return unknown
                spec.update(count=2, axis="X", index=member)
        if not valid_cut_section(spec):
            return unknown
        return Parsed(start, right, frozenset(used), dict(spec, source=source))
    except (ValueError, TypeError, IndexError, OverflowError):
        return unknown


_FIELDS = {"equal", "width", "closed", "positions"}
_GROUP = ("axis", "along", "face", "count", "station")


def retain_sections(old, new, text):
    """Supersede only the named measurement. Never discard locks on other instances.

    Preserve the source quote of each remaining condition. A request about a
    plane cannot supersede a requirement covering a whole length, or vice versa.
    """
    rows = [r for r in old if r["kind"] == KIND]
    changes = [r for r in new if r["kind"] == KIND]
    if not rows or len(changes) != 1:
        return old
    update = changes[0]
    equal_free, open_sides = release(text)
    reference = 0
    if update.get("equal") and "width" not in update:
        from core.section_change import authority
        spec = {k: v for k, v in update.items() if k not in ("source", "inherited")}
        permission = authority(text, spec)
        reference = permission.reference if permission else 0
    inherited = [r for r in old if r["kind"] != KIND]
    matches = [r for r in rows if r.get("station") == update.get("station")
               and all(k not in update or k not in r or update[k] == r[k] for k in _GROUP)]
    if not matches or any(len({r[k] for r in matches if k in r}) > 1 for k in _GROUP if k != "station"):
        return old
    # Carry explicit group selectors forward when the old scalar is superseded.
    for k in _GROUP:
        for row in matches:
            if k in row:
                update.setdefault(k, row[k])
    if not valid_cut_section({k: v for k, v in update.items() if k not in ("source", "inherited")}):
        return None
    for row in rows:
        if row not in matches or "index" in update and row.get("index", update["index"]) != update["index"]:
            inherited.append(row)
            continue
        kept = dict(row)
        if equal_free or "equal" in update:
            kept.pop("equal", None)
        if reference and "width" in kept and kept.get("index") != reference:
            if "index" not in row:
                anchor = {k: v for k, v in row.items()
                          if k in (*_GROUP, "kind", "source", "inherited", "width", "width_tolerance")}
                inherited.append(dict(anchor, index=reference))
            kept.pop("width")
            kept.pop("width_tolerance", None)
        if open_sides or "closed" in update and "index" not in update:
            kept.pop("closed", None)
        for key, deps in (("width", ("width_tolerance",)), ("positions", ("datum", "relative")), ("depth", ())):
            if key not in update or key not in kept:
                continue
            if "index" in update and "index" not in row:
                count = row.get("count") or len(row.get("positions", []))
                if (not count or count > _LIMIT or key == "depth"
                        or key == "positions" and len(row[key]) != count):
                    return None
                for member in range(1, count+1):
                    if member == update["index"]:
                        continue
                    other = {k: v for k, v in row.items()
                             if k in (*_GROUP, "kind", "source", "inherited", key, *deps)}
                    other["index"] = member
                    if key == "positions":
                        other[key] = [row[key][member-1]]
                    inherited.append(other)
            for k in (key, *deps):
                kept.pop(k, None)
        if _FIELDS.intersection(kept):
            inherited.append(kept)
        else:
            # Depth and passage still belong to the same group. Do not
            # silently change their scope from all members to a single one.
            for k in ("through", "depth"):
                if k in kept:
                    if "index" in update and "index" not in kept:
                        for member in range(1, kept.get("count", 0)+1):
                            if member != update["index"]:
                                related = [s for s in inherited if s.get("source") == kept["source"]
                                           and s.get("index") == member]
                                if not related:
                                    return None
                                related[0][k] = kept[k]
                    update.setdefault(k, kept[k])
    return inherited if len(inherited)+len(new) <= 128 else None
