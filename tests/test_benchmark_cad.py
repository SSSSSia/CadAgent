"""The evaluator never needs the user's session or a real provider to test dispatch."""
import json
from types import SimpleNamespace

import pytest

from scripts import benchmark_cad as bench
from scripts.cad_benchmark_cases import CASES, HOLDOUT_CASES


def test_targeted_retest_keeps_dependent_turns_and_has_a_distinct_fingerprint():
    case = next(c for c in CASES if len(c["turns"]) > 1)
    subset = bench.select_cases(CASES, case["id"])
    assert subset == (case,) and bench.select_cases(CASES, None) == CASES
    full, part = (bench._suite_info("baseline", tasks) for tasks in (CASES, subset))
    assert part["cases_id"] != full["cases_id"] and part["expected_turns"] == len(case["turns"])
    with pytest.raises(ValueError):
        bench.select_cases(CASES, "not_a_case")


def test_wall_trace_observation_uses_only_closed_categories():
    wall = dict(rear=True, lateral=1, blocked=False)
    result = SimpleNamespace(diagnostic=dict(wall_failures=[dict(wall, at=[1, 2, 3]), dict(wall, lateral="raw")],
                                             wall_sources=["upstream"], repair_issue="unchanged"))
    plan = dict(nodes=[dict(op="box", id="private"), dict(op="raw")])
    observed = bench._graph_observation(json.dumps(dict(plan=plan)), result)
    assert observed["walls"] == [wall] and observed["operations"] == {"box": 1}
    assert observed["wall_sources"] == ["upstream"] and observed["repair_issue"] == "unchanged"
    result.diagnostic.update(wall_sources=["private"], repair_issue="raw")
    observation = bench._graph_observation(json.dumps(dict(plan=plan)), result)
    assert "wall_sources" not in observation and "repair_issue" not in observation
    assert "private" not in json.dumps(observation) and "raw" not in json.dumps(observation)


def test_graph_observation_stores_only_fixed_categories_and_counts():
    payload = {"nodes": [{"op": "sensitive", "id": "private", "input": "other"}],
               "params": {"private": 3.14}, "output": "other", "description": "free text"}
    result = SimpleNamespace(reference_issues=[
        {"code": "missing_parameter", "reference": "private", "path": "private"},
        {"code": "missing_parameter", "reference": "other"}, {"code": "sensitive"},
    ])
    assert bench._graph_observation(json.dumps(payload), result) == {
        "form": "flat_graph", "nodes": 1, "parameters": 1, "reference_errors": {"missing_parameter": 2},
    }
    assert bench._graph_observation('{"changes":{"private":9}}', None) == {"form": "changes"}
    assert bench._graph_observation('{"plan":{},"private":"other"}', result) == {"form": "extra_fields"}
    result = SimpleNamespace(diagnostic={"stage": "preflight", "path": "private"}, repair_base="private")
    patch = {"repair": {"base": "private", "params": {"p": 14},
                        "edits": [{"node": "private", "path": "private", "value": 3}]}}
    assert bench._graph_observation(json.dumps(patch), result) == {
        "form": "repair", "parameters": 1, "edits": 1, "preflight_rejection": True, "repair_available": True}


def test_spatial_observation_counts_private_failures_without_copying_measurements():
    result = SimpleNamespace(diagnostic=dict(
        intent_issue="reference_conflict", reference_conflicts=[dict(reference={"secret": "hidden"})],
        preview_failures=[{"node": "private"}, {"at": [5, 6, 7]}]))
    observed = bench._graph_observation('{"plan":{}}', result)
    assert observed == {"form": "plan", "parameters": 0, "intent_issue": "reference_conflict",
                        "reference_conflicts": 1, "preview_failures": 2}


def test_dimension_observation_counts_compiled_sources_without_identifiers_or_coordinates():
    raw = dict(output="piece", nodes=[
        dict(id="private", op="box", size=[18, 22, 32]),
        dict(id="piece", op="box", size=["@private.size.X", 5, 6])])
    observed = bench._graph_observation(json.dumps(dict(plan=raw)), SimpleNamespace())
    assert observed == {"form": "plan", "parameters": 0, "nodes": 2, "source_dimensions": 1}


def test_fault_slots_never_expose_node_or_values():
    from agent.feature_model import Rejection
    from core.feature_plan import FeatureError
    payload = {"plan": {"nodes": [dict(id="unpublished", op="box", origin=["-$$a", 2, "secret string"],
                                         size=[3, 4, 5])], "output": "unpublished"}}
    exc = FeatureError("invalid_value", "bad", "unpublished.origin[0]", node="unpublished", operation="box")
    diagnostic = Rejection(exc, plan=payload["plan"])
    report = bench._graph_observation(json.dumps(payload), diagnostic)
    assert report["fault_slot"] == "origin"
    assert report["invalid_input_counts"] == {"string": 1, "formula_string": 1}
    assert all(k not in json.dumps(report) for k in ("unpublished", "secret", "$$a"))
    assert "secret string" not in str(diagnostic)


def test_schema_issue_and_numeric_diagnostics_have_fixed_categories():
    args = json.dumps({"intent": {}, "plan": {}})
    diagnostic = {"path": "intent.checks[7]", "intent_issue": "overlap"}
    note = SimpleNamespace(diagnostic=diagnostic, invalid_inputs=[{"issue": "sensitive"}, {}, 12])
    assert bench._graph_observation(args, note) == {
        "form": "plan", "parameters": 0, "fault_slot": "checks", "intent_issue": "overlap"}
    diagnostic["intent_issue"] = "route_conflict"
    assert bench._graph_observation(args, note)["intent_issue"] == "route_conflict"
    diagnostic["intent_issue"] = "sensitive"
    assert "sensitive" not in json.dumps(bench._graph_observation(args, note))


def test_fixture_and_reference_are_not_passed_to_model(monkeypatch):
    action = SimpleNamespace(messages=[{"role": "user", "content": "synthetic"}], tools=[],
                             expected={"bounds": [1, 2, 3]}, fixture="local control")
    sent = []

    def capture(argv, **kwargs):
        assert argv[-1] == "--provider" and kwargs["stderr"] == bench.subprocess.DEVNULL
        sent.append(json.loads(kwargs["input"]))
        return SimpleNamespace(stdout=b'{"tokens": 1}')

    monkeypatch.setattr(bench.subprocess, "run", capture)
    assert bench._request(action) == {"tokens": 1}
    assert sent == [{"messages": action.messages, "tools": []}]


def test_request_failure_never_echoes_response(monkeypatch):
    def fail(*args, **kwargs):
        raise ValueError("untrusted response text")

    monkeypatch.setattr(bench.subprocess, "run", fail)
    assert bench._request(SimpleNamespace(messages=[], tools=None)) == {"error": "ValueError"}


@pytest.mark.parametrize(("message", "expected"), [
    ("FAIL: Protected change rejected", "protected_edit"),
    ("ERROR: Feature plan rejected before editing. Cut removed no material", "empty_cut"),
    ("ERROR: Feature plan rejected before editing. Dependency cycle", "cycle"),
    ("ERROR: Feature plan rejected before editing. Unknown parameter", "parameter_reference"),
    ("ERROR: Feature plan rejected before editing. Unknown field", "invalid_plan"),
    ("ERROR: Target or geometry changed", "stale_target"),
    ("Some arbitrary message", "other"),
])
def test_rejection_diagnostics_only_use_fixed_categories(message, expected):
    assert bench._rejection(message + " arbitrary untrusted details") == expected


def test_offline_control_has_separate_extraction_and_edit():
    turn = {"proposal": [{"kind": "unknown"}], "fixture": "example"}
    choice = bench._fixture(SimpleNamespace(extracting=True), turn, 0)["choices"][0]
    assert json.loads(choice["message"]["content"]) == turn["proposal"]
    assert "tool_calls" not in choice["message"]
    choice = bench._fixture(SimpleNamespace(extracting=False), turn, 0)["choices"][0]
    tool = choice["message"]["tool_calls"][0]["function"]
    assert json.loads(tool["arguments"]) == {"code": turn["fixture"]}


@pytest.mark.parametrize("fixture", [{"plan": {"output": "body"}}, {"changes": {"width": 27}}])
def test_structured_fixtures_run_through_the_feature_tool(fixture):
    data = bench._fixture(SimpleNamespace(extracting=False), {"fixture": fixture}, 0)
    tool = data["choices"][0]["message"]["tool_calls"][0]["function"]
    assert tool["name"] == "apply_features"
    assert json.loads(tool["arguments"]) == fixture


class _Rejection(str):
    def __new__(cls, **fields):
        result = super().__new__(cls, "ERROR: Feature plan rejected before editing. private message")
        result.diagnostic = fields
        return result


@pytest.mark.parametrize("operation", ["box", "cylinder", "extrude", "revolve", "linear_pattern",
                                       "polar_pattern", "translate", "cut", "union", "intersect", ""])
def test_backend_diagnostic_takes_precedence_without_leaking_untrusted_fields(operation):
    error = _Rejection(code="missing_node", operation=operation, node="private-id",
                       path="private-path", extra="private-text")
    assert bench._diagnostic(error) == {"code": "missing_node", "operation": operation}
    assert bench._rejection(error) == "missing_node"
    assert bench._rejection(_Rejection(code="target_mismatch", operation=operation)) == "target_mismatch"


@pytest.mark.parametrize("unknown", ["private-id", ["cut"], {"code": "cycle"}, None])
def test_only_known_diagnostic_values_and_transport_categories_are_reported(unknown):
    bad = _Rejection(code=unknown, operation="box")
    assert bench._diagnostic(bad) is None
    assert bench._rejection(bad) == "invalid_plan"
    valid = _Rejection(code="empty_cut", operation=unknown)
    assert bench._diagnostic(valid) == {"code": "empty_cut", "operation": ""}
    assert bench._transport_code(unknown) == "transport_error"
    assert bench._transport_code("HTTP_429") == "HTTP_429"
    assert bench._transport_code("HTTP_429 private text") == "transport_error"


def test_suite_fingerprint_matches_original_prompts_and_scores_independent_of_fixtures():
    baseline = bench._suite_info("baseline", CASES)
    assert baseline["cases_id"] == "9a4fbe7994ae648b"
    assert baseline["expected_turns"] == 5
    assert baseline["expected_preserve_edits"] == 1
    holdout = bench._suite_info("holdout", HOLDOUT_CASES)
    assert holdout["cases_id"] != baseline["cases_id"]
    assert holdout["expected_turns"] == 5 and holdout["expected_preserve_edits"] == 1
    copy = json.loads(json.dumps(CASES))
    first = copy[0]["turns"][0]
    first["fixture"] = "different trusted control"
    first["proposal"] = []
    revised = bench._suite_info("baseline", copy)
    assert revised["cases_id"] == baseline["cases_id"]
    assert revised["controls_id"] != baseline["controls_id"]
    first["expected"]["volume"] += 1
    assert bench._suite_info("baseline", copy)["cases_id"] != baseline["cases_id"]


@pytest.mark.parametrize("result", [None, False])
def test_failed_base_skips_the_whole_edit_chain_without_losing_later_cases(result):
    rows = [dict(id="a", turn=1, final_match=result)]
    assert bench._skip_dependent(rows, "a", 2)
    assert bench._skip_dependent(rows, "a", 3)
    assert all(r["skipped"] == "no_valid_base" for r in rows[1:])
    assert not bench._skip_dependent(rows, "b", 1)
    rows.append(dict(id="b", turn=1, final_match=True))
    assert not bench._skip_dependent(rows, "b", 2)


def test_summary_keeps_failed_first_attempt_and_skipped_edit_in_denominators():
    report = {
        **bench._suite_info("baseline", CASES),
        "max_calls_per_turn": 5,
        "rows": [
            dict(turn=1, calls=4, attempts=2, first_match=False, first_scorable=True,
                 first_outcome="mismatch", final_match=True, final_scorable=True,
                 usage_reported_calls=3, tokens=700, events=["committed", "committed"],
                 statuses=["pass", "unknown"], coverage={"complete": False}),
            dict(turn=1, calls=3, attempts=2, first_match=None, first_outcome="unsupported",
                 final_match=True, final_scorable=True, events=["unsupported", "committed"],
                 statuses=["fail"]),
            dict(turn=1, calls=5, attempts=2, first_match=False, first_outcome="rejected",
                 final_match=None, final_scorable=False, events=["rejected", "rejected", "budget"],
                 rejections=["unknown_field", "invalid_plan"]),
            dict(turn=1, calls=2, attempts=1, first_match=False, first_scorable=True,
                 first_outcome="mismatch", final_match=False, final_scorable=True, events=["committed"]),
            dict(turn=2, skipped="no_valid_base"),
        ],
    }
    summary = bench._summary(report)
    assert summary["scheduled"] == 5
    assert summary["coverage"] == {"not_assessed": 3, "partial": 1}
    assert summary["first_attempt"] == {
        "attempted": 4, "scorable": 2, "matched": 0,
        "outcomes": {"mismatch": 2, "unsupported": 1, "rejected": 1},
    }
    assert summary["final"] == {"started": 4, "scorable": 3, "matched": 2}
    assert summary["preserve_edits"] == {"scheduled": 1, "started": 0, "scorable": 0, "matched": 0}
    assert summary["review_failures_on_matches"] == 1 and summary["unconfirmed_matches"] == 1
    assert summary["failures"] == {"rejected": 1, "mismatch": 1, "skipped": 1}
    assert summary["rejections"] == {"unknown_field": 1, "invalid_plan": 1}
    assert summary["budget"] == {
        "call_limit": 25, "calls": 14, "usage_reported_calls": 3, "reported_tokens": 700,
        "exhausted_turns": 1, "transport_errors": 0, "seconds": 0,
    }


def test_summary_separates_provider_abort_and_unmeasurable_geometry():
    report = {
        **bench._suite_info("holdout", HOLDOUT_CASES),
        "max_calls_per_turn": 5,
        "rows": [
            dict(turn=1, calls=2, first_outcome="unmeasurable", attempts=1,
                 final_scorable=False, final_match=False, events=["committed"]),
            dict(turn=1, calls=1, transport_error="TimeoutError", events=[]),
        ],
    }
    summary = bench._summary(report)
    assert summary["failures"] == {"unmeasurable": 1, "transport_error": 1, "not_run": 3}
    assert summary["budget"]["transport_errors"] == 1
    assert summary["budget"]["reported_tokens"] is None
    assert summary["final"] == {"started": 2, "scorable": 0, "matched": 0}
