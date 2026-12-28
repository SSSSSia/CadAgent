"""Reconstruct historical tool steps without interpreting chat text as results."""
from __future__ import annotations

from collections import Counter, defaultdict
from typing import NamedTuple

from agent.tool_defs import edit_description


class ToolStep(NamedTuple):
    iteration: int
    name: str
    description: str
    result: str
    is_error: bool | None


def _text(value):
    # In-memory replay may still hold GeometryResult, a str subclass.
    # Do not transfer live evidence metadata to the historical display.
    return str(value) if isinstance(value, str) else ""


def _status(content: str) -> bool | None:
    # A synthetic acknowledgement keeps the API history valid after Stop.
    # It does not tell us what happened to the operation.
    text = content.strip()
    if text.startswith("ERROR: Tool execution was interrupted."):
        return None
    if text.startswith(("ERROR", "FAIL")):
        return True
    if text in ("OK", "SUCCESS") or text.startswith(("OK:", "SUCCESS:")):
        return False
    # Free-form text (including vision responses) has no reliable verdict.
    return None


def tool_steps(messages: list[dict], feedback=None) -> dict[int, list[ToolStep]]:
    """Index native steps and explicitly tagged ReAct results by message position.

    Only the contiguous tool replies following an assistant batch belong to it.
    IDs may be reused in later batches. Count matches on both sides before
    assigning a verdict, so duplicate results can never mask a failure.
    """
    events = {}
    iteration = 0
    for index, msg in enumerate(messages, 1):
        if feedback and feedback.get(index) and msg.get("role") == "user":
            name = feedback[index]
            prefix = f"[Tool Result for {name}]:\n"
            text = _text(msg.get("content"))
            result = text[len(prefix):] if text.startswith(prefix) else ""
            iteration += 1
            events[index] = [ToolStep(iteration, name, "", result, _status(result))]
            continue
        calls = msg.get("tool_calls") if msg.get("role") == "assistant" else None
        if not isinstance(calls, list) or not calls:
            if msg.get("role") == "tool" and index not in events:
                events[index] = [ToolStep(iteration, "tool_result", "", "", None)]
            continue

        iteration += 1
        steps = events[index] = []
        batch = [call if isinstance(call, dict) else {} for call in calls]
        ids = Counter(_text(call.get("id")) for call in batch)
        replies = defaultdict(list)
        for pos in range(index, len(messages)):
            reply = messages[pos]
            if reply.get("role") != "tool":
                break
            key = _text(reply.get("tool_call_id"))
            if key in ids:
                # Already rendered with its call. Keep the original message
                # position intact for any design reports attached to it.
                events[pos + 1] = []
                replies[key].append(_text(reply.get("content")))

        for call in batch:
            key = _text(call.get("id"))
            fn = call.get("function")
            fn = fn if isinstance(fn, dict) else {}
            name = _text(fn.get("name"))
            try:
                desc = edit_description(name, _text(fn.get("arguments")))
            except RecursionError:
                desc = ""
            unique = name.strip() and key.strip() and ids[key] == 1 and len(replies[key]) == 1
            result = replies[key][0] if unique else ""
            steps.append(ToolStep(iteration, name or "tool_result", desc, result, _status(result)))
    return events
