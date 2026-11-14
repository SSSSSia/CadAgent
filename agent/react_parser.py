"""ReAct text parser — extract <tool> tags from LLM text output.

Supports multiple fallback strategies for robustness with weak models:
1. Standard paired tags with relaxed whitespace
2. Self-closing tags
3. Unclosed tags (model stopped generating)

NOTE (S5-A17): tool names are matched with word characters only — all 5
built-in tools comply; a tool name containing dashes/dots would not parse
and is rejected as an unknown tool.
"""
from __future__ import annotations

import json
import re

# Strategy 1: Standard paired tags (relaxed whitespace, case-insensitive)
_TOOL_TAG_RE = re.compile(
    r'<tool\s+name\s*=\s*["\'](\w+)["\']\s*>\s*(.*?)\s*</tool\s*>',
    re.DOTALL | re.IGNORECASE,
)

# Strategy 2: Self-closing tags
_TOOL_SELF_CLOSE_RE = re.compile(
    r'<tool\s+name\s*=\s*["\'](\w+)["\']\s*/>',
    re.IGNORECASE,
)

# Strategy 3: Unclosed tags (model stopped generating)
_TOOL_UNCLOSED_RE = re.compile(
    r'<tool\s+name\s*=\s*["\'](\w+)["\']\s*>\s*(.*?)(?=\s*<tool\s|$)',
    re.DOTALL | re.IGNORECASE,
)

# Display helper: strip <tool> blocks (paired / self-closing / truncated)
# from streamed text so ReAct rounds don't show raw XML (S3-D15)
_TOOL_BLOCK_RE = re.compile(
    r'<tool\s+name\s*=\s*["\']\w+["\']\s*>.*?</tool\s*>',
    re.DOTALL | re.IGNORECASE,
)
_TOOL_SELF_CLOSE_STRIP_RE = re.compile(
    r'<tool\s+name\s*=\s*["\']\w+["\']\s*/>', re.IGNORECASE
)
_TOOL_UNCLOSED_STRIP_RE = re.compile(
    r'<tool\s+name\s*=\s*["\']\w+["\']\s*>.*?(?=\s*<tool\s|$)',
    re.DOTALL | re.IGNORECASE,
)


def strip_tool_tags(text: str) -> str:
    """Remove <tool> blocks from text for display purposes.

    Handles paired tags, self-closing tags, and a truncated trailing block
    (model stopped mid-call). Leaves surrounding prose intact.
    """
    text = _TOOL_BLOCK_RE.sub("", text)
    text = _TOOL_SELF_CLOSE_STRIP_RE.sub("", text)
    text = _TOOL_UNCLOSED_STRIP_RE.sub("", text)
    return text.strip("\n")


def _clean_args(args_raw: str) -> str:
    """Strip markdown fences and normalize whitespace."""
    args_raw = args_raw.strip()
    args_raw = re.sub(r'^```(?:json)?\s*\n?', '', args_raw)
    args_raw = re.sub(r'\n?```\s*$', '', args_raw)
    return args_raw.strip()


def _normalize_args(args_raw: str) -> str:
    """Ensure arguments is valid JSON, with fixups for common mistakes."""
    args_raw = _clean_args(args_raw)

    if not args_raw or args_raw == "{}":
        return "{}"

    # Try as-is (strict=False allows newlines inside JSON strings — needed for multi-line code)
    try:
        json.loads(args_raw, strict=False)
        return args_raw
    except (json.JSONDecodeError, ValueError):
        pass

    # Fixup: missing closing brace
    if args_raw.startswith("{") and not args_raw.rstrip().endswith("}"):
        args_raw = args_raw.rstrip() + "}"
    try:
        json.loads(args_raw, strict=False)
        return args_raw
    except (json.JSONDecodeError, ValueError):
        pass

    # Fixup: trailing comma before closing brace
    args_raw = re.sub(r',\s*}', '}', args_raw)
    try:
        json.loads(args_raw, strict=False)
        return args_raw
    except (json.JSONDecodeError, ValueError):
        pass

    # Last resort: wrap as {"input": ...}
    return json.dumps({"input": args_raw})


def _strict_args(args_raw: str) -> str | None:
    """JSON args for an unclosed tag, or None when it is not plausibly JSON.

    The last-resort ``{"input": ...}`` wrap is deliberately absent here:
    prose that merely quotes the tag format must not become a tool call
    (S11-R4). Truncated-but-parseable objects (cut mid-args) pass after the
    missing-brace / trailing-comma fixups.
    """
    args_raw = _clean_args(args_raw)
    if not args_raw:
        return "{}"
    if not args_raw.startswith("{"):
        return None
    candidates = [args_raw]
    if not args_raw.rstrip().endswith("}"):
        candidates.append(args_raw.rstrip() + "}")
    for cand in candidates:
        cand = re.sub(r',\s*}', '}', cand)
        try:
            json.loads(cand, strict=False)
            return cand
        except (json.JSONDecodeError, ValueError):
            continue
    return None


def parse_react_tool_calls(text: str) -> list[dict]:
    """Parse <tool name="xxx">...</tool> tags from LLM text output.

    Returns list of synthetic tool_call dicts matching the OpenAI format:
        [{"id": "react_N", "function": {"name": "...", "arguments": "..."}}]
    """
    # Strategy 1: Standard paired tags
    calls = []
    for i, m in enumerate(_TOOL_TAG_RE.finditer(text)):
        calls.append({
            "id": f"react_{i}",
            "function": {
                "name": m.group(1),
                "arguments": _normalize_args(m.group(2)),
            },
        })
    if calls:
        return calls

    # Strategy 2: Self-closing tags
    for i, m in enumerate(_TOOL_SELF_CLOSE_RE.finditer(text)):
        calls.append({
            "id": f"react_{i}",
            "function": {"name": m.group(1), "arguments": "{}"},
        })
    if calls:
        return calls

    # Strategy 3: Unclosed tags (model stopped generating). The args must
    # parse as a JSON object after fixups — prose that merely quotes the
    # format never does, and executing it used to fire spurious tools such
    # as undo_last (S11-R4).
    index = 0
    for m in _TOOL_UNCLOSED_RE.finditer(text):
        args = _strict_args(m.group(2))
        if args is None:
            continue
        calls.append({
            "id": f"react_{index}",
            "function": {
                "name": m.group(1),
                "arguments": args,
            },
        })
        index += 1
    return calls
