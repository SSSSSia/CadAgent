"""Transport envelopes, call accounting and local stop conditions."""
from copy import deepcopy

import pytest

from agent.completion import VerificationProgress
from agent.controller import AgentController
from agent.feature_model import Rejection
from agent.loop import AgentLoop, LoopActionKind, ToolExecution
from agent.verification import GeometryResult
from core import config
from core.feature_plan import FeatureError
from core.session import ChatSession
from core.token_budget import TurnBudget, trim_messages


def pair(key="req", size=0):
    return [
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": key, "function": {"arguments": "a" * size}},
            {"id": key + "2", "function": {"arguments": "{}"}},
        ]},
        {"role": "tool", "tool_call_id": key, "content": "recorded"},
        {"role": "tool", "tool_call_id": key + "2", "content": "also recorded"},
    ]


@pytest.mark.parametrize("tail", range(8))
def test_checkpoint_never_splits_a_native_batch(tail):
    history = [{"role": "system", "content": "constraints"},
               {"role": "user", "content": "old" * 1500}, *pair(),
               *[dict(role="assistant", content="ok") for _ in range(tail)]]
    original = deepcopy(history)
    result = trim_messages(history, 210)
    tools = [m.get("tool_call_id") for m in result if m["role"] == "tool"]
    calls = [c["id"] for m in result for c in m.get("tool_calls", [])]
    assert calls == tools
    assert history == original


def test_active_goal_and_correction_survive_even_when_recent_args_are_huge(monkeypatch):
    monkeypatch.setattr(config, "MAX_CONTEXT_TOKENS", 210)
    history = [{"role": "system", "content": "constraints"}, *pair("old", 8000),
               {"role": "user", "content": "original request " * 20}, *pair("current", 5000),
               {"role": "user", "content": "correction"}]
    messages, used, limit, changed = TurnBudget().prepare(history, None, protect_from=4)
    assert used <= limit and changed
    assert messages == [history[0], history[4], history[-1]]


def test_schema_counted_and_budget_refuses_unshrinkable_mandatory_input(monkeypatch):
    monkeypatch.setattr(config, "MAX_CONTEXT_TOKENS", 200)
    budget = TurnBudget()
    history = [dict(role="system", content="goal"), dict(role="user", content="request")]
    assert budget.prepare(history, [{"schema": "X" * 1000}], protect_from=1) is None
    assert budget.prepare(history + pair("huge", 3000), [], protect_from=1) is None
    assert budget.calls == 0
    loop = AgentLoop(AgentController(ChatSession()), "")
    action = loop.start("hello")
    assert action.kind == LoopActionKind.FINISH and action.summary == "context_limit"
    assert not action.success and loop.budget.calls == 0


def test_estimate_calibration_is_prompt_only_and_scoped_to_this_turn():
    history = [dict(role="user", content="example" * 50)]
    budget = TurnBudget()
    _, old, *_ = budget.prepare(history, [], protect_from=0)
    budget.received({"prompt_tokens": old * 2, "completion_tokens": 8000})
    _, new, *_ = budget.prepare(history, [], protect_from=0)
    assert new == old * 2
    assert budget.total == 2 * old + 8000
    budget.received({"total_tokens": 88})
    budget.received({"total_tokens": 88})  # late/duplicate callback
    assert budget.total == 2 * old + 8088 and budget.reported == budget.calls == 2
    assert TurnBudget().prepare(history, [], protect_from=0)[1] == old


def test_extraction_is_counted_in_request_limit(monkeypatch):
    monkeypatch.setattr(config, "MAX_ITERATIONS", 1)
    loop = AgentLoop(AgentController(ChatSession()), "")
    assert loop.start("画一个孔径5的零件").extracting
    action = loop.handle_stream_done({"choices": [{"finish_reason": "stop", "message": {"content": "[]"}}],
                                      "usage": {"total_tokens": 234}}, False)
    assert action.kind == LoopActionKind.FINISH and not action.success
    assert loop.budget.calls == loop.budget.extractions == 1 and loop.iteration == 0
    assert loop.budget.total == 234 and "Max iterations" in action.summary


def test_usage_never_assumes_complete_records():
    counts = TurnBudget()
    for usage in (None, {}, {"total_tokens": True}, {"prompt_tokens": 5}, {"total_tokens": -9}):
        counts.prepare([{"role": "user", "content": "ok"}], [], protect_from=0)
        counts.received(usage)
    assert counts.calls == 5 and counts.reported == counts.total == 0


def test_stalled_check_includes_rejected_edits_and_stops_repeated_two_step_cycle():
    tracker = VerificationProgress()
    error = Rejection(FeatureError("missing_reference", "no match"))
    inspect = ToolExecution("verify_geometry", "{}", "check", "", GeometryResult("OK"), False)
    rejected = ToolExecution("apply_features", "{}", "edit", "", error, True)
    for ex in (inspect, rejected) * 2 + (inspect,):
        tracker.observe([ex])
        assert tracker.repeats < 2
    tracker.observe([rejected])
    assert tracker.repeats == 2
    tracker.observe([ToolExecution("apply_features", "{}", "edit", "", GeometryResult("OK", edited=True), False)])
    assert tracker.repeats == 0
