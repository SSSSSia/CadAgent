"""Text processing utilities."""
from __future__ import annotations

import re


def strip_markdown(text: str) -> str:
    """去掉 LLM 输出中可能包裹的 markdown 代码块标记。

    语言标识用 \\w+ 通配——```py / ```python3 围栏此前不被剥离，代码带着
    围栏进 exec 必然 SyntaxError（S11-R4）。
    """
    text = text.strip()
    text = re.sub(r"^```\w*\s*\n?", "", text)
    text = re.sub(r"\n?```\s*$", "", text)
    return text.strip()
