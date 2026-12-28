"""18F transport and evidence boundaries, without using a real service."""
from copy import deepcopy
import io
import json
import sys
from types import SimpleNamespace

import pytest

from scripts import audit_cad_geometry as audit, benchmark_cad as bench, benchmark_subset, cad_benchmark_cases


def header():
    return dict(report_version=3, mode="online", freecad=["1", "1", "1"], backend_id="b", evaluator_id="e",
                instructions_id="i", max_calls_per_turn=5, rows=[],
                **bench._suite_info("fresh", cad_benchmark_cases.FRESH_CASES))


def interrupted():
    ident = cad_benchmark_cases.FRESH_CASES[0]["id"]
    return dict(id=ident, turn=1, transport_error="ConnectionError", transport_failures=["ConnectionError"],
                attempts=0, commits=0, calls=1, requests=[dict(response="transport_error", seconds=4.0)],
                seconds=4.1, tokens=None, usage_reported_calls=0)


@pytest.mark.parametrize("key,value", [("mode", "scripted"), ("backend_id", "wrong"), ("instructions_id", "old"),
                                       ("max_calls_per_turn", 10), ("cases_id", "unknown"), ("suite", "holdout")])
def test_mismatch_blocks_resume(tmp_path, key, value):
    prior = header()
    prior["rows"] = [interrupted()]
    prior[key] = value
    with pytest.raises(ValueError):
        bench._resume(prior, header(), cad_benchmark_cases.FRESH_CASES, tmp_path)


@pytest.mark.parametrize("key,value", [("attempts", 1), ("commits", 1), ("calls", 2), ("turn", 2),
                                       ("requests", []), ("transport_error", "HTTP_403")])
def test_resume_is_not_allowed_to_replace_any_prior_attempt(tmp_path, key, value):
    row = interrupted()
    row[key] = value
    with pytest.raises(ValueError):
        bench._resume(dict(header(), rows=[row]), header(), cad_benchmark_cases.FRESH_CASES, tmp_path)


def test_prior_evidence_must_match_original_archive(tmp_path):
    rows = [dict(id=case["id"], turn=1, calls=1) for case in cad_benchmark_cases.HOLDOUT_CASES[:2]]
    rows[1].update(dict(interrupted(), id=rows[1]["id"]))
    bench._archive_shape(rows[0], SimpleNamespace(exportBrepToString=lambda: "first"), tmp_path, 1, "final")
    template = dict(header(), **bench._suite_info("holdout", cad_benchmark_cases.HOLDOUT_CASES))
    old = dict(template, rows=rows)
    new = deepcopy(template)
    assert bench._resume(old, new, cad_benchmark_cases.HOLDOUT_CASES, tmp_path) == rows[-1]
    assert new["rows"] == rows[:1] and new["resumed_calls"] == 2
    (tmp_path / "001-final.brep").write_bytes(b"changed")
    with pytest.raises(ValueError):
        bench._resume(old, template, cad_benchmark_cases.HOLDOUT_CASES, tmp_path)


@pytest.fixture
def run_turn(monkeypatch):
    import agent
    from core.session import ChatSession

    stub = SimpleNamespace(get_param_store=lambda: {})
    monkeypatch.setattr(agent, "tools", stub, raising=False)
    monkeypatch.setitem(sys.modules, "agent.tools", stub)
    monkeypatch.setitem(sys.modules, "core.doc_analyzer", SimpleNamespace(analyze_document=lambda doc: ""))
    monkeypatch.setitem(sys.modules, "benchmark_subset", benchmark_subset)
    monkeypatch.setitem(sys.modules, "cad_benchmark_cases", cad_benchmark_cases)

    def run(replies, resume=None, prompt="hello"):
        sent = []
        def request(action):
            sent.append(action.messages)
            return replies[len(sent) - 1]
        monkeypatch.setattr(bench, "_request", request)
        result = bench._run_turn({"prompt": prompt}, ChatSession(), {}, object(), True, interrupted=resume)
        assert len(sent) == result["calls"] - bool(resume)
        return result
    return run


DONE = {"choices": [{"message": {"content": "untrusted text"}, "finish_reason": "stop"}],
        "usage": {"total_tokens": 11}, "tokens": 11}


def test_resume_counts_unanswered_call_and_original_elapsed_time(run_turn):
    r = run_turn([DONE], interrupted())
    assert r["calls"] == 2 and r["seconds"] >= 4.1 and r["transport_retries"] == 1
    assert r["usage_reported_calls"] == 1 and r["tokens"] == 11
    assert r["additional_attempts"] == 0 and r["requests_after_last_commit"] is None
    assert r["stop_reason"] == "assistant" and "untrusted" not in json.dumps(r)


def test_only_one_retry_per_transport_failure_and_no_retry_for_permission(run_turn):
    r = run_turn([{"error": "invalid_stream"}, {"error": "TimeoutError"}])
    assert r["calls"] == 2 and r["transport_retries"] == 1
    assert r["transport_failures"] == ["invalid_stream", "TimeoutError"]
    r = run_turn([{"error": "HTTP_403"}])
    assert r["calls"] == 1 and r["stop_reason"] == "transport_error"
    r = run_turn([{"error": "TimeoutExpired"}], interrupted())
    assert r["calls"] == 2 and not r["agent_success"]


def test_retry_exhausts_same_five_call_limit_as_model_requests(run_turn):
    row = run_turn([{"error": "TimeoutError"}, DONE] * 3, prompt="请创建模型")
    assert row["calls"] == 5 and not row["agent_success"]
    assert row["transport_retries"] == 2 and row["additional_attempts"] == 0
    assert row["usage_reported_calls"] == 2 and row["tokens"] == 22


@pytest.mark.parametrize("reason", ["budget", "transport_error"])
def test_evaluator_stop_closes_the_live_review_without_an_extra_call(monkeypatch, run_turn, reason):
    from agent.loop import AgentLoop

    original = AgentLoop.abort
    closed = []

    def abort(loop, cause):
        closed.append(cause)
        action = original(loop, cause)
        assert not action.success and not action.verified_count
        return action

    monkeypatch.setattr(AgentLoop, "abort", abort)
    if reason == "budget":
        monkeypatch.setattr(bench, "MAX_CALLS", 0)
        row = run_turn([])
        assert not row["calls"]
    else:
        row = run_turn([{"error": "HTTP_403"}])
        assert row["calls"] == 1
    assert closed == [reason] and row["stop_reason"] == reason
    assert not row["agent_success"] and "measured_finish" not in row["events"]


@pytest.mark.parametrize("kind", ["verification", "modeling", "other_tool"])
def test_kind_does_not_echo_provider_arguments_or_tool_names(kind):
    name = {"verification": "verify_geometry", "modeling": "apply_features", "other_tool": "private"}[kind]
    call = {"function": {"name": name, "arguments": "private"}}
    data = {"choices": [{"finish_reason": "tool_calls", "message": {"tool_calls": [call]}}]}
    assert bench._response_kind(data, False) == kind


def test_partial_stream_cannot_be_mistaken_for_a_completed_edit(monkeypatch):
    chunks = [{"choices": [{"delta": {"content": "not complete"}}]}, {"usage": {"total_tokens": 42}}]
    monkeypatch.setitem(sys.modules, "core.llm_client", SimpleNamespace(call_llm_streaming=lambda *a, **kw: chunks))
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(b'{"messages":[]}')))
    monkeypatch.setattr(sys, "path", sys.path.copy())
    monkeypatch.setattr(bench.urllib.request, "urlopen", None)
    monkeypatch.setattr(bench.logging, "disable", lambda level: None)
    assert bench._provider() == {"error": "incomplete_response", "usage": {"total_tokens": 42}, "tokens": 42}


def test_local_evidence_checks_content_identity_and_never_overwrites(tmp_path):
    row = dict(id=cad_benchmark_cases.FRESH_CASES[0]["id"], turn=1, commits=1, first_outcome="matched",
               first_match=True, final_match=True)
    shape = SimpleNamespace(exportBrepToString=lambda: "shape")
    for stage in ("first", "final"):
        bench._archive_shape(row, shape, tmp_path, 1, stage)
    bench._archive_shape(row, SimpleNamespace(exportBrepToString=lambda: "overwrite"), tmp_path, 1, "final")
    assert row["archive_errors"] == ["final"]
    assert (tmp_path / "001-final.brep").read_text() == "shape"
    (tmp_path / "001-first.brep").write_text("wrong")
    def check(raw, ident, turn):
        assert raw == b"shape"
        return dict(status="mismatch", missing_mm3=1.5, extra_mm3=1.5)
    report = dict(header(), rows=[row])
    checked = audit.audit(report, tmp_path, cad_benchmark_cases.FRESH_CASES, bytes, check, 1e-4)
    assert checked["summary"]["first"] == {"digest_mismatch": 1, "not_run": 2}
    assert checked["summary"]["final"] == {"mismatch": 1, "not_run": 2}
    assert checked["rows"][0]["final"]["sample_matched"]
    row["id"] = "unknown"
    with pytest.raises(ValueError):
        audit.audit(report, tmp_path, cad_benchmark_cases.FRESH_CASES, bytes, check, 1e-4)


@pytest.mark.parametrize("status", ["not_run", "skipped", "not_committed", "missing_evidence", "unknown"])
def test_missing_evidence_never_passes(tmp_path, status):
    row = {"not_run": None, "skipped": {"skipped": "no_valid_base"}, "not_committed": {"commits": 0},
           "unknown": {"commits": 1}, "missing_evidence": {"commits": 1, "geometry_sha256": {"final": ""}}}[status]
    assert audit._evidence(tmp_path, 1, "final", row, None, None) == {"status": status}
