"""Turn metrics are local numerical data, never ground truth for a design."""
from __future__ import annotations

import json
import math

import pytest

from core.session import ChatSession
from core.turn_stats import MAX_TURNS, clean_history, estimate_cost, totals
from ui.run_journal import Journal

LAYERS = dict(system=30, tools=18, history=20, current=44)


def _record(**kw):
    return dict(dict(ended=100, model_ms=120, tool_ms=450, wall_ms=800, result="finished", requests=2,
                     extractions=1, tools=2, failures=1, usage={"prompt_tokens": [2, 125],
                                                             "completion_tokens": [2, 25],
                                                             "total_tokens": [2, 150]}), **kw)


def test_round_trip_no_tool_or_request_data_saved_in_usage():
    session = ChatSession()
    j = Journal("agent", 12)
    j.begin_request(True, LAYERS)
    j.finish_request("ok", {"prompt_tokens": 200, "completion_tokens": 10})
    j.begin_request(False, LAYERS)
    j.finish_request("cancel", {"total_tokens": 50})
    j.tool(dict(label="not for storage", detail="not for storage", status="failed", advice=""), .3)
    j.archive(session, "cancelled")
    j.archive(session, "failed")
    data = session.to_dict()
    assert "not for storage" not in json.dumps(data)
    restored = ChatSession.from_dict(json.loads(json.dumps(data)))
    row, = restored.turn_stats
    assert row["requests"] == 2 and row["extractions"] == row["tools"] == row["failures"] == 1
    assert row["tool_ms"] == 300 and row["result"] == "cancelled"
    assert row["usage"] == dict(total_tokens=[2, 260], prompt_tokens=[1, 200], completion_tokens=[1, 10])
    assert not restored.get_messages()
    restored.clear()
    assert not restored.turn_stats and not ChatSession.from_dict({}).turn_stats


@pytest.mark.parametrize("changes", [
    {"requests": True}, {"requests": -1}, {"extractions": 3}, {"result": "successful"},
    {"tool_ms": -1}, {"ended": 1e20}, {"usage": []}, {"failures": 3}, {"model_ms": math.nan},
])
def test_corrupt_stats_cannot_supply_estimates(changes):
    bad = _record(**changes)
    assert clean_history([None, {}, bad]) == []


def test_history_bound_and_allowlist():
    values = [_record(ended=i, extra_field="omit") for i in range(MAX_TURNS+20)]
    values[-1]["usage"] = dict(prompt_tokens=[1, -23], total_tokens=[3, 4], extra="omit")
    restored = ChatSession.from_dict({"turn_stats": values})
    assert len(restored.turn_stats) == MAX_TURNS and restored.turn_stats[0]["ended"] == 20
    assert "omit" not in json.dumps(restored.turn_stats) and restored.turn_stats[-1]["usage"] == {}
    assert clean_history({}) == []


@pytest.mark.parametrize("rate", [None, -2, math.inf, math.nan, True, "1"])
def test_invalid_rate_is_not_free(rate):
    assert estimate_cost(totals([_record()]), rate, 2) is None


def test_missing_fields_prevent_estimation_and_zero_rate_is_explicit():
    complete = totals([_record(), _record()])
    assert estimate_cost(complete, 0, 0) == 0
    assert estimate_cost(complete, 1, 5) == pytest.approx(.0005)
    assert complete["requests"] == 4 and complete["usage"]["total_tokens"] == [4, 300]
    for key in ("prompt_tokens", "completion_tokens"):
        r = _record()
        r["usage"][key][0] = 1
        assert estimate_cost(totals([r]), 1, 2) is None
    r = _record(usage={"prompt_tokens": [2, 0], "completion_tokens": [2, 0]})
    assert estimate_cost(totals([r]), 1, 1) is None


def test_all_zero_usage_placeholder_is_unavailable_but_empty_output_is_valid():
    j = Journal("agent", 4)
    j.begin_request(False, LAYERS)
    j.finish_request("failed", dict(prompt_tokens=0, completion_tokens=0, total_tokens=0))
    assert j.usage == {}
    j.begin_request(False, LAYERS)
    j.finish_request("ok", dict(prompt_tokens=20, completion_tokens=0))
    assert j.usage == dict(prompt_tokens=(1, 20), completion_tokens=(1, 0), total_tokens=(1, 20))
    session = ChatSession()
    j.archive(session, "finished")
    assert estimate_cost(totals(session.turn_stats), 2, 3) is None
