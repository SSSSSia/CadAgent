"""Operation-level guards shared by the native and ReAct tool paths."""
from __future__ import annotations

import ast
import re

from core.design_action import creation_request, discussion_only
from core.text_utils import strip_markdown


_VIEW = re.compile(
    r"^(?:请)?(?:帮我|please\s+)?(?:只|仅|只需|只要|just\s+|only\s+)?"
    r"(?:展示|显示|查看|切换到?|调整视角|适合视图|缩放至全部|看一下|"
    r"show\b|display\b|fit\b|zoom\b|switch to\b|rotate (?:the )?view\b)"
    r"|^(?:底|俯|仰|主|前|后|左|右|等轴测)视图[。！! ]*$", re.I,
)
_EDIT = re.compile(
    r"^(?:请|帮我|给我|再|现在|麻烦|\s)*(?:做|建)(?:一?个|一?件|一?组)(?!说明|介绍|分析|报告|总结|测量|检查|对比|截图)|"
    r"^(?:请|帮我|给我|再|现在|麻烦|\s)*构建|"
    r"新建|建模|创建|生成|制作|修改|画|绘制|增加|添加|打孔|钻孔|切削|拉伸|改成|改为|"
    r"(?:删除|去掉|移除|填平)(?=[^，。,;\n]*(?:孔|槽|特征|实体|零件|对象|圆角|倒角))|"
    r"\b(?:create|make|draw|build|change|add|remove|delete|edit|modify|cut|drill)\b",
    re.I,
)
_NO_EDITS = re.compile(
    r"^[。，,.!！\s]*(?:请)?(?:只|仅)(?:需|要)?(?:报告|汇报|检查|核验|验证|核对|测量)|"
    r"^(?:please\s+)?only (?:report|verify|measure|inspect)\b|"
    r"(?:不(?:要|用)?|无需|禁止)(?:修改|改动|改变|编辑|重建)(?:任何|当前|已有|原有)?"
    r"(?:几何(?:体|形状)?|模型|文档|零件)?(?=$|[\s，。！？、,!.])|"
    r"(?:只读|仅查看|只查看)|\bread[- ]only\b|"
    r"\b(?:do not|don't|never)\s+(?:modify|edit|change|rebuild)"
    r"(?:\s+(?:the\s+)?(?:model|geometry|part|document|anything))?(?=$|[,.!?\n])",
    re.I,
)
_FINISHES = {
    "fillet": r"圆角|倒圆|圆滑过渡|\bfillets?\b|\bround(?:ed)? (?:the )?(?:edges?|corners?)\b",
    "chamfer": r"倒角|倒棱|斜角|\bchamfers?\b|\bbevels?\b",
}


def read_only(request: str) -> bool:
    """An explicit instruction to leave the document intact also applies to inspection."""
    return bool(_NO_EDITS.search(request.strip()) or discussion_only(request))


def view_only(request: str) -> bool:
    """Recognize explicit camera commands, leaving mixed design requests editable."""
    text = request.strip()
    if re.search(r"导出|截图|测量|分析|检查|\b(?:export|screenshot|measure|inspect)\b", text, re.I):
        return False
    if re.search(r"^(?:请)?(?:只|仅)(?:展示|显示|查看|调整视角)|view only\b", text, re.I):
        return True
    text = _NO_EDITS.sub("", text).strip(" ，,。")
    return bool(_VIEW.search(text) and not _EDIT.search(text))


def requests_edit(request: str) -> bool:
    """A document alone is not evidence that the user wants it changed."""
    text = request.strip()
    if read_only(text):
        return False
    return bool(_EDIT.search(text) or creation_request(text))


def continued_request(previous: str, message: str) -> str:
    """Keep chat history separate from active design and delivery authority."""
    from core.design_requirements import restarts_design
    if requests_edit(message) and restarts_design(message):
        return message
    return previous + "\n" + message


def inspection_request(request: str) -> bool:
    """A check of the current geometry needs live evidence, even without 'only'."""
    if requests_edit(request) or view_only(request):
        return False
    if re.search(r"上次检查|历史记录|如何|怎么|为什么|\b(?:history|last report|how|why)\b", request, re.I):
        return False
    return bool(re.search(
        r"核对|核验|校验|检查|验证|测量|实测|量一下|\b(?:verify|inspect|measure|check)\b|"
        r"(?:报告|report).*(?:体积|尺寸|孔|volume|dimension|size)", request, re.I
    ))


def unrequested_finish(request: str, code: str) -> str:
    """Check actual calls, ignoring comments, labels and the model's description."""
    try:
        tree = ast.parse(strip_markdown(code))
    except (SyntaxError, ValueError):
        return ""  # normal code validation will report the syntax error
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        operation = node.func.attr.lower().removeprefix("make")
        if operation not in _FINISHES:
            continue
        terms = _FINISHES[operation]
        negated = (r"(?:不要|不用|无需|禁止|不加|去掉|取消|without|no\b|do not|don't)\s*"
                   r"(?:额外|擅自)?(?:添加|加|使用|做|add)?\s*(?:任何|any\s+)?"
                   r"(?:(?:倒角|圆角|chamfers?|fillets?)\s*(?:和|或|、|and|or)\s*)?")
        # Last explicit instruction wins, including in-turn corrections.
        mentions = list(re.finditer(f"({negated})?(?:{terms})", request, flags=re.I))
        if not mentions or mentions[-1].group(1):
            return operation
    return ""
