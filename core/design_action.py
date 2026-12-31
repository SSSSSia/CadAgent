"""Recognise a new design by the requested action, independent of the object name."""
from __future__ import annotations

import re

# The same decision must reach revision selection, planning and the completion
# gate. An optional dimension or a particular product name is never required.
_POLITE = (r"^(?:(?:请|帮我|给我|替我|帮忙|再|现在|麻烦|直接|先|试着|试试|我想让你|我想|我需要你|"
           r"你能不能|你能|能不能|能否|能|可不可以|可以|你可以|你|来)\s*){0,8}")
_CLASSIFIER = r"\s*(?:一?[个件组只款套把张台座根种对块支盏架条]|一份)"
_DESIGN = re.compile(
    _POLITE + r"(?:创建|生成|构建|制作|绘制|画|设计|建模|(?:建|做|弄)" + _CLASSIFIER + r")|"
    r"^(?:请(?:给我)?|给我|帮我|麻烦)?(?:我?(?:想要|需要|想做|想画)|来|给我)" + _CLASSIFIER + r"|"
    r"^(?:(?:can|could|would) you\s+)?(?:please\s+)?(?:help me\s+)?"
    r"(?:(?:create|make|build|draw|design)\b|model\s+(?:me\s+)?(?:an?|the|some)\b)|"
    r"^i(?: (?:want|need|would like)|['’]d like) (?:an?|to (?:make|draw|design|model))\s+", re.I,
)
_DISCUSSION = re.compile(
    r"(?:不要|不用|不必|无需|不需要|别|先不|暂不|禁止)(?:直接|真的|实际|开始|进行|动手)?"
    r"(?:建模|动手|画图|画出来|(?:创建|生成)(?:实际|真实|三维|3D)?模型|画(?=$|[，。！,\s]))|"
    r"(?:只|仅)(?:要|需|需要|想)?(?:讨论|讲解|说明|解释|给出?方案|聊聊|给建议|说说|知道|了解)|"
    r"\b(?:do not|don't|never)\s+(?:model|build|draw|create)\b|\b(?:discussion|advice) only\b", re.I,
)
_HOLD = re.compile(
    r"(?:等(?:待)?我|待我|经我|在我|我)(?:先)?(?:确认|同意|批准|说可以)(?:方案|设计)?(?:后|之后|前|再|才)|"
    r"(?:先|请先)(?:问我|征求我|让我确认|跟我确认|和我确认)(?:意见|一下|方案|设计)?(?:再|后|，|。|$)|"
    r"\b(?:wait for (?:my )?(?:approval|confirmation)|ask me before (?:building|creating|modeling)|"
    r"(?:only )?after (?:i (?:approve|confirm)|my (?:approval|confirmation)))\b", re.I,
)
_CAPABILITY = re.compile(
    _POLITE + r"(?:画|绘制|创建|生成|制作|设计|建模|构建)(?:出)?(?:什么|哪些|哪几种|多少种)|"
    r"^(?:请问)?(?:你|您)?(?:能|可以|会|擅长)(?:不能|否)?(?:帮我)?(?:画图|建模|绘图|画|做设计|设计)"
    r"(?:吗|么|嘛)?[？?。 ]*$|"
    r"^(?:what|which)\b.*\b(?:can|could) you (?:make|draw|build|create|model|design)\b|"
    r"^(?:can|could) you (?:make|draw|build|create|design|model)(?: (?:3d |cad )?models?)?[? ]*$", re.I,
)
_HOW = re.compile(
    r"^(?:请问|想知道|我想知道|请告诉我|能否告诉我|请教一下|请解释|解释一下|请讲讲)?\s*(?:如何|怎样|怎么|为什么|能否解释)|"
    r"^(?:how (?:to|do|can|would|should)|why\b|(?:can you )?explain\b)", re.I,
)
_TEXT_OUTPUT = re.compile(
    r"(?:一份|一篇|一封|一段|一个|个)?(?:项目周报|周报|会议纪要|报告|总结|建议|说明书?|列表|"
    r"计划书?|教程|文案|邮件|截图|测量|分析|介绍|对比|检查|提示词|脚本|代码|方案|思路)|"
    r"\s*(?:(?:me|an?|the)\s+)*(?:report|summary|description|list|tutorial|suggestion|script|plan|email)\b",
    re.I,
)


def discussion_only(text: str) -> bool:
    text = text.strip()
    if _DISCUSSION.search(text) or _CAPABILITY.match(text):
        return True
    if _HOLD.search(text) and not re.search(
            r"(?:无需|不用|不必|不要|不需要)等(?:待)?我|\b(?:don't|do not|no need to) wait\b", text, re.I):
        return True
    if _HOW.match(text):
        return not re.search(r"(?:然后|并请|再帮我|and then)\s*(?:请|帮我)?(?:创建|建模|画|制作|生成|修改|build|draw|make)", text, re.I)
    verb = _DESIGN.match(text)
    return bool(verb and _TEXT_OUTPUT.match(text[verb.end():].lstrip()))


def creation_request(text: str) -> bool:
    text = text.strip()
    match = _DESIGN.match(text)
    if not match or discussion_only(text):
        return False
    subject = text[match.end():].lstrip()
    return bool(subject.strip("，。！？、,.!? "))


def polite_request(text: str) -> bool:
    """Ignore only the question mark on a single, direct creation request."""
    text = text.strip()
    if not text.endswith(("?", "？")) or not creation_request(text):
        return False
    if re.search(r"[，,;；。！？?\n]|\b(?:what|which|how|where|why|would it|will it|should|can it)\b|"
                 r"如何|为什么|怎么|什么|多少|哪些|是否|能否用|需要哪些|有什么", text[:-1], re.I):
        return False
    return bool(re.match(r"^(?:你)?(?:能不能|能否|可以|可不可以|能)(?:帮我|替我|给我|请)?|"
                         r"^(?:can|could|would) you\b", text, re.I)
                or re.search(r"(?:可以吗|行吗|好吗|好么|好不好|行不行)[?？]$", text))
