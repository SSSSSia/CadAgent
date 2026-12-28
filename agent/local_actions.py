"""Complete, literal offline instructions. No model, session or FreeCAD imports."""
from __future__ import annotations

import math
import re
from typing import NamedTuple

from core.edit_scope import _NUMBER, named_patch, split_bounds
from core.explicit_dimensions import _LENGTH, _NUM, _factor


class LocalAction(NamedTuple):
    tool: str
    args: dict
    regions: list | None = None


_VIEWS = {
    "俯视图": "top", "顶视图": "top", "仰视图": "bottom", "底视图": "bottom",
    "主视图": "front", "前视图": "front", "正视图": "front", "后视图": "back",
    "左视图": "left", "右视图": "right", "等轴测图": "isometric", "等轴测视图": "isometric",
}
_FIT = r"(?:适合(?:视图|窗口)|缩放至全部|适应窗口)"
_PART = r"(?:模型|零件|实体)"
_SUBJECT = rf"(?:(?:当前|现有|已有)?{_PART}的?)?"
_VIEW = re.compile(
    rf"(?:(?:展示|显示|查看|切换到?|切到|调整为){_SUBJECT})?(?P<zh>{'|'.join(_VIEWS)})"
    rf"(?:[，,]?(?:并|并且)?{_FIT})?"
    r"|(?:(?:show|display|switch to) (?:the )?)?(?P<en>top|bottom|front|back|left|right|isometric|rear)"
    r" view(?: and (?:fit all|zoom to fit))?", re.I,
)
_CURRENT = re.compile(
    rf"{_FIT}|(?:展示|显示|查看)(?:当前|现有|已有)?{_PART}"
    r"|(?:show|display) (?:the )?(?:current |existing )?(?:model|part|object)|fit all|zoom to fit", re.I,
)
_READ_ONLY_END = re.compile(
    r"(?:[,，、]\s*)?(?:请)?(?:无需|不用|不要|不|勿)(?:改动|修改|改变|编辑)(?:任何|当前)?"
    r"(?:模型|几何(?:体|形状)?|零件|文档)$|"
    r"(?:,? (?:and )?)(?:do not|don't) (?:change|modify|edit) (?:the )?(?:model|geometry|part)$", re.I,
)
_ITEM = r"(?:(?:整体|外形|包围盒)?尺寸|包围盒(?:中心|范围)?|体积|实体数(?:量)?)"
_EN_ITEM = r"(?:(?:overall )?dimensions|size|bounding box(?: cent(?:er|re))?|volume|solid count)"
_MEASURE = re.compile(
    rf"(?:测量|实测|量一下|查看|报告){_SUBJECT}{_ITEM}(?:\s*[，,、和及与]\s*{_ITEM})*"
    rf"|当前{_PART}的?{_ITEM}(?:是多少|是多少呢)"
    rf"|(?:measure|report) (?:the )?(?:(?:current |active )?(?:model|part)'s )?"
    rf"{_EN_ITEM}(?:(?:, | and ){_EN_ITEM})*", re.I,
)
_CHECK = re.compile(
    rf"(?:核对|检查|验证|校验|核验)当前{_PART}的?(?P<field>整体尺寸|外形尺寸|包围盒尺寸|"
    r"包围盒中心|体积|实体数量|实体数)\s*(?:是否[为是]|是否等于|等于|为|=)\s*(?P<value>.+)"
)
_SIZE = re.compile(rf"({_NUM})\s*[×x*]\s*({_NUM})\s*[×x*]\s*({_NUM})\s*({_LENGTH})", re.I)
_CENTER = re.compile(rf"\(\s*({_NUM})\s*,\s*({_NUM})\s*,\s*({_NUM})\s*\)\s*({_LENGTH})", re.I)
_VOLUME = re.compile(rf"({_NUM})\s*((?:立方|cubic ){_LENGTH}|{_LENGTH}(?:³|\^3|3))", re.I)
# Keep explicit units intact so named_patch rejects them locally. The saved
# parameter values carry no unit metadata, so never infer a conversion.
_LITERAL = rf"{_NUMBER}(?:\s*(?:{_LENGTH}(?:[²³]|\^[23])?|度|°|degrees?|弧度|rad|%))?"
_SET = r"(?:改为|改成|设为|设置为|调整为|调为)"
_EDIT = re.compile(
    rf"(?:(?:把|将)(?:当前模型的)?参数\s*((?:(?!{_SET})\w)+)\s*{_SET}\s*"
    rf"|(?:set|change) (?:the )?parameter (\w+) to )({_LITERAL})", re.I,
)
_FIELD = rf"\w+\s*=\s*{_LITERAL}"
_ASSIGN = re.compile(rf"(?:设置参数\s*|set parameters? )({_FIELD}(?:\s*[,，]\s*{_FIELD})*)", re.I)
_PATH = re.compile(r"[a-z]+(?:\.[a-z]+){0,2}(?:\[(?:0|[1-9][0-9]{0,2})\]){0,2}")


def _expectation(field, value):
    """Exactly one complete comparison, ordered XYZ, with explicit physical units."""
    if field.startswith("实体数"):
        if re.fullmatch(r"[0-9]{1,8}\s*个?", value):
            return {"solid_count": int(value.removesuffix("个"))}
        return None
    if field == "体积":
        key, pattern = "volume", _VOLUME
    elif field == "包围盒中心":
        key, pattern = "center", _CENTER
    else:
        key, pattern = "size", _SIZE
    match = pattern.fullmatch(value.translate(str.maketrans("（），", "(),")))
    if not match:
        return None
    *items, unit = match.groups()
    numbers = [float(n.replace("−", "-")) * _factor(unit) for n in items]
    if not all(math.isfinite(n) and (key == "center" or n > 0) for n in numbers):
        return None
    return {key: numbers[0] if key == "volume" else numbers}


def _patch(text):
    """Keep malformed /edit commands offline. Named prose uses the same validator."""
    try:
        if text.lower().startswith("/edit"):
            params, regions = named_patch(text)
        else:
            request, regions = split_bounds(text)
            direct = _EDIT.fullmatch(request)
            assign = _ASSIGN.fullmatch(request)
            if direct:
                fields = f"{direct[1] or direct[2]}={direct[3]}"
            elif assign:
                fields = assign[1]
            else:
                return None
            params, _ = named_patch("/edit " + fields)
        return LocalAction("apply_features", {"changes": params}, regions)
    except ValueError:
        return LocalAction("apply_features", {})


def _feature(text):
    """Parse a single declared input. Resolve it only on the live editor state."""
    try:
        request, regions = split_bounds(text)
        command, assignment = request.split(maxsplit=1)
        key, sep, raw = assignment.partition("=")
        node, _, path = key.strip().partition(".")
        raw = raw.strip()
        if (command.lower() == "/feature" and node.isidentifier() and _PATH.fullmatch(path)
                and sep and re.fullmatch(_NUMBER, raw) and math.isfinite(float(raw))):
            feature = dict(node=node, path=path, value=float(raw))
            return LocalAction("apply_features", {"feature": feature}, regions)
    except ValueError:
        pass
    return LocalAction("apply_features", {"feature": None})


def local_action(text: str) -> LocalAction | None:
    """Return None for open-ended, mixed, hypothetical or unsupported requests."""
    request = text.strip()
    # Reserve these prefixes even on bad JSON or typos. A local document
    # reference must not accidentally become an online prompt.
    if request.lower().startswith("/assembly"):
        parts = request.split(maxsplit=1)
        if parts[0].lower() != "/assembly":
            return LocalAction("assembly", {"mode": "invalid"})
        if len(parts) == 1:
            return LocalAction("assembly", {"mode": "dialog"})
        if parts[1].lower() in ("verify", "update"):
            return LocalAction("assembly", {"mode": parts[1].lower()})
        return LocalAction("assembly", {"mode": "create", "text": parts[1]})
    if request.lower().startswith(("/native", "/graph")):
        mode = {"/native": "create", "/native verify": "verify", "/graph": "graph"}
        return LocalAction("native", {"mode": mode.get(" ".join(request.lower().split()), "invalid")})
    if request.lower().startswith("/feature"):
        return _feature(request)
    if request.lower().startswith("/edit"):
        return _patch(request)
    if not request or len(request) > 1024:
        return None
    request = re.sub(r"[ \t]+", " ", request)
    request = re.sub(r"^(?:请(?:帮我)?|帮我|please )\s*", "", request, flags=re.I)
    request = re.sub(r"^(?:只|仅|only |just )", "", request, flags=re.I)
    request = re.sub(r"[。.!！]$", "", request).strip()
    if request in ("转换为原生特征", "转换为特征图", "校验原生特征", "校验装配", "更新装配约束"):
        commands = {"转换为原生特征": "/native", "转换为特征图": "/graph", "校验原生特征": "/native verify",
                    "校验装配": "/assembly verify", "更新装配约束": "/assembly update"}
        return local_action(commands[request])
    if re.match(r"(?:把|将)(?:当前模型的)?参数|设置参数|(?:set|change) (?:the )?parameters? ", request, re.I):
        return _patch(request)
    request = _READ_ONLY_END.sub("", request).strip()
    view = _VIEW.fullmatch(request)
    if view or _CURRENT.fullmatch(request):
        direction = (view["zh"] or view["en"]).lower() if view else "current"
        orientation = "back" if direction == "rear" else _VIEWS.get(direction, direction)
        return LocalAction("set_view", {"orientation": orientation, "fit": True})
    request = re.sub(r"[？?]$", "", request).strip()
    if _MEASURE.fullmatch(request):
        return LocalAction("verify_geometry", {})
    target = _CHECK.fullmatch(request)
    if target:
        expected = _expectation(target["field"], target["value"])
        if expected:
            return LocalAction("verify_geometry", expected)
    return None
