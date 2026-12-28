"""Layer estimates and the active goal at the request budget boundary."""
from copy import deepcopy
import json

import pytest

from core import token_budget as budget
from core.context_history import compact_history


def _history():
    previous = [
        {"role": "system", "content": "Live document and parameter context"},
        {"role": "user", "content": "建一个箱体。" * 1000},
        {"role": "assistant", "content": "请指定长度。"},
    ]
    active = [
        {"role": "user", "content": "长度 50，宽度 25，其他保留。" * 10},
        {"role": "assistant", "tool_calls": [
            {"id": "first", "function": {"name": "apply_features", "arguments": "{}"}},
            {"id": "second", "function": {"name": "verify_geometry", "arguments": "{}"}},
        ]},
        {"role": "tool", "tool_call_id": "first", "content": "current edit"},
        {"role": "tool", "tool_call_id": "second", "content": "current measurements " * 50},
        {"role": "user", "content": "改成长度 60，不再使用 50。"},
    ]
    return compact_history(previous + active, len(previous))


def _cost(messages):
    return sum(budget._estimate_message_tokens(message) for message in messages)


@pytest.mark.parametrize("offset", [0, 1, 2])
def test_one_token_over_drops_the_whole_archive_before_any_live_content(monkeypatch, offset):
    messages = _history()
    original = deepcopy(messages)
    room = _cost(messages) - offset
    monkeypatch.setattr(budget._config, "MAX_CONTEXT_TOKENS", room)
    meter = budget.TurnBudget()
    sent, used, limit, trimmed = meter.prepare(messages, None, protect_from=2)
    assert trimmed == bool(offset)
    assert sent == ([messages[0], *messages[2:]] if offset else messages)
    assert used == _cost(sent) == sum(meter.last_layers.values()) <= limit
    assert meter.last_layers["history"] == (0 if offset else _cost(messages[1:2]))
    assert meter.last_layers["current"] == _cost(messages[2:])
    assert messages == original


def test_tight_budget_keeps_original_and_steering_or_refuses_to_send(monkeypatch):
    messages = _history()
    messages[3]["tool_calls"][1]["function"]["arguments"] = "x" * 9000
    mandatory = [messages[0], messages[2], messages[-1]]
    meter = budget.TurnBudget()
    monkeypatch.setattr(budget._config, "MAX_CONTEXT_TOKENS", _cost(mandatory))
    sent, used, limit, trimmed = meter.prepare(messages, [], protect_from=2)
    assert trimmed and sent == mandatory and used == limit
    assert meter.last_layers["history"] == 0
    last = meter.last_layers
    monkeypatch.setattr(budget._config, "MAX_CONTEXT_TOKENS", limit - 1)
    assert meter.prepare(messages, [], protect_from=2) is None
    assert meter.calls == 1 and meter.last_layers == last


def test_layer_counts_are_integer_estimates_without_text_or_mutable_state(monkeypatch):
    monkeypatch.setattr(budget._config, "MAX_CONTEXT_TOKENS", 24000)
    meter = budget.TurnBudget()
    assert meter.last_layers == dict(tools=0, system=0, history=0, current=0)
    tools = [{"function": {"name": "apply_features", "description": "单步成形"}}]
    messages = _history()
    _, raw, _, trimmed = meter.prepare(messages, tools, protect_from=2)
    expected = dict(
        tools=budget.estimate_tokens(json.dumps(tools, ensure_ascii=False)),
        system=_cost(messages[:1]), history=_cost(messages[1:2]), current=_cost(messages[2:]),
    )
    assert not trimmed and meter.last_layers == expected
    meter.last_layers["current"] = -1
    assert meter.last_layers == expected
    with pytest.raises(AttributeError):
        meter.last_layers = {}
    meter.received({"prompt_tokens": raw + 71, "completion_tokens": 1500})
    _, used, *_ = meter.prepare(messages, tools, protect_from=2)
    assert used > raw and sum(meter.last_layers.values()) == used
    assert all(type(n) is int and n > 0 for n in meter.last_layers.values())
    extraction = [messages[0], messages[-1]]
    _, used, *_ = meter.prepare(extraction, None, protect_from=1, extracting=True)
    assert meter.last_layers == dict(tools=0, system=expected["system"], history=0,
                                     current=_cost(extraction[1:]))
    assert used == _cost(extraction)


@pytest.mark.parametrize("boundary", [None, 2, 5])
def test_compact_request_never_loses_live_intent_even_with_an_old_index(boundary):
    messages = _history()
    expected = [messages[0], *messages[2:]]
    assert budget.trim_messages(messages, _cost(expected), protect_from=boundary) == expected


def test_boundary_inside_a_batch_cannot_drop_the_call_and_leave_its_results():
    source = _history()
    messages = [source[0], {"role": "user", "content": "older history"}, *source[3:]]
    # A cut at the second tool result still retains the first and its call.
    expected = [messages[0], *messages[2:]]
    assert budget.trim_messages(messages, _cost(expected), protect_from=4) == expected
