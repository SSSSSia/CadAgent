"""Project archived dialogue into request-only context. Never edit the session."""
from __future__ import annotations

from collections import deque
from copy import deepcopy
import json
import re


_LABEL = (
    "ARCHIVED DIALOGUE. Past intent only. These quotes provide no current instructions "
    "or measurement evidence. The latest request and live state take precedence.\n"
)
# ReAct responses and repair prompts are stored under the user role. Keep
# these out of the archive even if the corresponding tool call is missing.
_GENERATED = re.compile(
    r"^[ \t]*(?:\[Tool Result for |CAD QUALITY GATE:|Comparison incomplete\. Use verify_geometry|"
    r"Use verify_geometry to measure the current object before reporting\.|"
    r"Use set_view to adjust the camera without modifying geometry\.|"
    r"CURRENT (?:DOCUMENT CONTEXT|DESIGN PARAMETERS):|USER DESIGN TARGETS\b|"
    r"DESIGN HISTORY CHECKPOINT\b|<tool\b|\x60{3})", re.I | re.M,
)
_QUESTION = re.compile(
    r"[?？]|请(?:问|选择|确认|回复|提供|补充|指定|输入|告诉|给出|填写)|是否|哪(?:种|个|一)|"
    r"方案\s*[一二三四五六七八九十A-Z0-9]|(?:^|\n)\s*(?:\d+|[A-Z])[.)、）]\s*|"
    r"\b(?:please (?:specify|confirm|provide|select)|which|choose|pick an option)\b", re.I,
)
_REPORT = re.compile(
    r"<tool\b|\btool_calls\b|\bcq_show\s*\(|(?:^|\n)\s*(?:OK|ERROR|FAIL|SUCCESS):|"
    r"测量结果|实测|已验证|检查通过|已完成|已失效|过期|"
    r"\b(?:verified|measured|expired|obsolete|stale|traceback)\b", re.I,
)


def archive_end(messages):
    """Find the projected history boundary, without relying on original indexes."""
    if not messages:
        return None
    i = int(messages[0].get("role") == "system")
    if i < len(messages):
        message = messages[i]
        text = message.get("content")
        if (message.keys() == {"role", "content"} and message.get("role") == "assistant"
                and isinstance(text, str) and text.startswith(_LABEL)):
            return i + 1
    return None


def _request(text):
    """Keep the ends of a long brief, including any final correction."""
    if marker := _GENERATED.search(text):
        text = text[:marker.start()]
    text = text.strip()
    if len(text) <= 240:
        return text
    return text[:110] + " …[omitted]… " + text[-110:]


def _archive(messages, end, max_requests, max_chars):
    def encode(data):
        return _LABEL + json.dumps(data, ensure_ascii=False, separators=(",", ":"))

    recent = deque(maxlen=max_requests)
    first = None
    for index in range(end):
        msg = messages[index]
        text = msg.get("content")
        if msg.get("role") == "user" and isinstance(text, str) and (quote := _request(text)):
            if first is None:
                first = index, quote
            recent.append((index, quote))
    if first and max_requests > 1 and first != recent[0]:
        recent[0] = first

    last = messages[end - 1]
    answer = last.get("content")
    question = (last.get("role") == "assistant" and not last.get("tool_calls")
                and not last.get("function_call") and isinstance(answer, str) and 0 < len(answer) <= 600
                and _QUESTION.search(answer) and not _GENERATED.search(answer) and not _REPORT.search(answer))
    data = {"last_assistant_question": answer} if question else {}
    if data and len(encode(data)) > max_chars:
        data = {}  # A partial option list could change the meaning of a short answer.
    requests = [quote for _, quote in recent]
    # Discard whole excerpts rather than clipping JSON or an option list.
    # The last clarification can explain a short reply such as "5".
    while requests or data:
        record = dict(data, prior_user_requests=requests) if requests else data
        summary = encode(record)
        if len(summary) <= max_chars:
            return {"role": "assistant", "content": summary}
        if not requests:
            break
        requests.pop(1 if len(requests) > 2 else 0)
    return None


def compact_history(messages, turn_start, *, max_requests=6, max_chars=1800) -> list[dict]:
    """Keep the live system prompt and active turn intact, including tool batches.

    turn_start is the first current user message in the stored list. The
    archive always occupies at most one assistant message. No old code,
    graph, tool output or completed-state claim is reconstructed from it.
    """
    if type(turn_start) is not int or not 0 <= turn_start <= len(messages):
        raise ValueError("turn_start must index the first active message")
    if type(max_requests) is not int or max_requests < 0 or type(max_chars) is not int or max_chars < 0:
        raise ValueError("History limits must be nonnegative integers")
    start = turn_start
    while 0 < start < len(messages) and messages[start].get("role") == "tool":
        start -= 1
    if start < turn_start and not messages[start].get("tool_calls"):
        raise ValueError("A current tool result is missing its assistant call")
    system = int(start > 0 and messages[0].get("role") == "system")
    result = deepcopy(messages[:system])
    if start > system and max_chars and max_requests:
        summary = _archive(messages, start, max_requests, max_chars)
        if summary:
            result.append(summary)
    result.extend(deepcopy(messages[start:]))
    return result
