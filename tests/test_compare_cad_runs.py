"""Anonymous paired comparisons use the original v2/v3 spot-check fields."""
from copy import deepcopy
import hashlib
import json

import pytest

from scripts.compare_cad_runs import ReportError, compare_runs, main


def _row(name, turn=1, *, attempts=1, calls=1, first=True, final=True, success=True):
    return dict(id=name, turn=turn, calls=calls, attempts=attempts, first_match=first,
                final_match=final, agent_success=success, seconds=1.5, events=[],
                requests=[dict(prompt_tokens=100, completion_tokens=10, total_tokens=110)
                          for _ in range(calls)])


def _report(version=2):
    return dict(
        mode="online", freecad=["1", "1", "1"], cases_id="private-fingerprint", cases_id_version=2,
        suite="private-suite", report_version=version, max_calls_per_turn=5,
        expected_turns=3, expected_preserve_edits=1, summary={"agent_successes": 999},
        rows=[_row("private-a", calls=5, success=False),
              _row("private-a", 2, calls=3, attempts=3, first=False),
              _row("private-b", calls=2, attempts=0, first=None, final=None, success=False)],
    )


def test_different_report_versions_and_reordered_rows_use_original_outcomes():
    old, new = _report(), _report(3)
    new["rows"] = [_row("private-b", attempts=2, first=False), _row("private-a", 2),
                   _row("private-a", attempts=2, first=False)]
    for row in new["rows"]:
        row.update(additional_attempts=999, stop_reason="private", review_issues=["private"])
        for req in row["requests"]:
            req.update(seconds=0.33, response="private")
    original = deepcopy(new)
    result = compare_runs(old, new)
    assert new == original and "private" not in json.dumps(result)
    assert result["scoring"] == "reference_spot_check"
    before, after, paired = result["before"], result["after"], result["paired"]
    assert [before[k] for k in ("attempted", "first_match", "final_match", "agent_success")] == [2, 1, 2, 1]
    assert before["attempts"] == 4 and before["calls"] == 10 and before["additional_attempts"] == 2
    assert after["attempts"] == 5 and after["calls"] == 3 and after["additional_attempts"] == 2
    assert paired["both_started"] == 3
    assert paired["transitions"]["first_match"] == dict(both=0, gained=1, lost=1, neither=1)
    assert paired["transitions"]["agent_success"]["gained"] == 2
    assert paired["after_minus_before"]["additional_attempts"] == 0
    assert paired["after_minus_before"]["calls"] == -7
    assert paired["after_minus_before"]["prompt_tokens"] == -700
    assert before["usage"]["request_seconds"] is None
    assert after["usage"]["timed_calls"] == 3 and after["usage"]["request_seconds"] == 0.99


def test_skipped_edits_and_missing_turns_remain_in_denominators():
    old, new = _report(), _report(3)
    old["rows"] = [_row("private-a", first=False, final=False, success=False),
                   dict(id="private-a", turn=2, skipped="no_valid_base")]
    new["rows"].pop()
    result = compare_runs(old, new)
    assert result["before"]["scheduled"] == 3 and result["before"]["started"] == 1
    assert result["before"]["not_run"] == result["after"]["not_run"] == 1
    assert result["before"]["skipped"] == result["before"]["preserve_edits"]["skipped"] == 1
    assert result["after"]["preserve_edits"]["started"] == 1
    paired = result["paired"]
    assert paired["both_started"] == paired["after_only"] == paired["neither_started"] == 1
    assert paired["transitions"]["final_match"]["gained"] == 1
    assert paired["after_minus_before"]["calls"] == 4  # the extra edit is outside the pair


def test_no_comparable_turns_do_not_imply_zero_cost_change():
    old = _report()
    old["rows"] = []
    result = compare_runs(old, _report())
    assert result["before"]["not_run"] == 3
    assert result["before"]["preserve_edits"]["not_run"] == 1
    assert result["paired"]["both_started"] == 0
    assert all(value is None for value in result["paired"]["after_minus_before"].values())


def test_incomplete_usage_preserves_coverage_without_imputing_missing_tokens():
    old, new = _report(), _report(3)
    new["rows"][0]["requests"][0].pop("completion_tokens")
    new["rows"][0]["requests"][1]["completion_tokens"] = False
    new["rows"][1]["requests"][0]["completion_tokens"] = 0  # genuine zero
    new["rows"][0].pop("seconds")
    result = compare_runs(old, new)
    usage = result["after"]["usage"]
    assert usage["completion_tokens"] == dict(reported_calls=8, reported_sum=70, complete=False)
    assert usage["input_output_reported_calls"] == 8 and usage["prompt_tokens"]["complete"]
    delta = result["paired"]["after_minus_before"]
    assert delta["completion_tokens"] is None and delta["seconds"] is None
    assert delta["prompt_tokens"] == 0


def test_legacy_total_does_not_become_an_input_or_output_estimate():
    old = _report()
    for row in old["rows"]:
        row.pop("requests")
        row.update(tokens=110 * row["calls"], usage_reported_calls=row["calls"])
    result = compare_runs(old, _report())
    usage = result["before"]["usage"]
    assert usage["total_tokens"] == dict(reported_calls=10, reported_sum=1100, complete=True)
    assert usage["prompt_tokens"] == dict(reported_calls=0, reported_sum=None, complete=False)
    assert result["paired"]["after_minus_before"]["total_tokens"] == 0
    assert result["paired"]["after_minus_before"]["prompt_tokens"] is None


def test_partial_billing_excludes_whole_pair_and_never_substitutes_second_main_request():
    old, new = _report(), _report(3)
    for source in (old, new):
        for row in source["rows"]:
            for index, request in enumerate(row["requests"]):
                request["stage"] = "agent" if index else "extraction"
                request["prompt_tokens"] = 100 + index
    del new["rows"][0]["requests"][1]["prompt_tokens"]
    del new["rows"][0]["requests"][1]["total_tokens"]
    metrics = compare_runs(old, new)["paired"]["complete_usage_pairs"]
    assert metrics["first_main_input"] == {"turns": 2, "excluded": 1, "before": 202, "after": 202}
    assert metrics["total_tokens"] == {"turns": 2, "excluded": 1, "before": 550, "after": 550}
    assert metrics["completion_tokens"]["turns"] == 3


@pytest.mark.parametrize("key,value", [
    ("mode", "scripted"), ("report_version", 4), ("freecad", ["1", "1", "2"]),
    ("cases_id", "different"), ("cases_id_version", 8), ("suite", "other"),
    ("expected_turns", 5), ("expected_preserve_edits", 2), ("max_calls_per_turn", 6),
])
def test_incompatible_protocols_are_rejected(key, value):
    second = _report()
    second[key] = value
    with pytest.raises(ReportError, match=key):
        compare_runs(_report(), second)


@pytest.mark.parametrize("field,value", [
    ("turn", 0), ("turn", True), ("turn", 2), ("id", "other"),
    ("calls", 6), ("attempts", -1), ("agent_success", 1), ("first_match", "true"),
])
def test_duplicate_turns_incompatible_rosters_and_malformed_rows_fail(field, value):
    bad = _report()
    bad["rows"][0][field] = value
    with pytest.raises(ReportError):
        compare_runs(_report(), bad)


def test_cli_emits_only_fixed_categories_and_never_clobbers_output(tmp_path, capsys):
    source, dest = tmp_path / "private-input.json", tmp_path / "private-output.json"
    source.write_text(json.dumps(_report()), encoding="utf-8-sig")
    args = ["--before", str(source), "--after", str(source)]
    assert main(args) == 0
    text = capsys.readouterr().out
    assert "private" not in text and json.loads(text)["paired"]["both_started"] == 3
    assert main(args + ["--output", str(dest)]) == 0
    assert main(args + ["--output", str(dest)]) == 2
    assert json.loads(dest.read_text(encoding="utf8")) == json.loads(text)
    source.write_text("private malformed input", encoding="utf8")
    assert main(args) == 2
    with pytest.raises(SystemExit):
        main([*args, "--private-flag"])
    captured = capsys.readouterr()
    assert not captured.out and "private" not in captured.err


def test_ordered_v3_rosters_allow_early_stop_but_reject_shuffled_or_missing_prefix():
    old, new = _report(3), _report(3)
    new["rows"].pop()
    result = compare_runs(old, new)
    assert result["protocol"]["roster"] == "ordered_prefix"
    assert result["turns"][2]["after"]["completion"] == "not_run"
    new["rows"].reverse()
    with pytest.raises(ReportError, match="turn_order"):
        compare_runs(old, new)
    with pytest.raises(ReportError, match="turn_order"):
        compare_runs(new, new)


def test_v3_editor_changes_scheduled_rates_and_usage_keep_unreported_values_missing():
    old, new = _report(3), _report(3)
    for field in ("backend_id", "instructions_id", "evaluator_id"):
        old[field], new[field] = "private-old", "private-new"
    old["rows"][0].update(events=["extract", "plan", "committed", "verification"])
    old["rows"][1].update(events=["changes", "rejected", "committed", "committed"])
    new["rows"][0].update(first_tool="execute_code", events=["committed", "plan", "rejected"])
    new["rows"][1].update(first_tool="apply_features", events=["local_edit", "changes", "committed"],
                          calls=0, requests=[], coverage={"complete": True, "reasons": ["private"]})
    new["rows"][2].update(events=["verification_stalled"], stop_reason="private")
    new["rows"][0]["requests"][0].pop("total_tokens")
    result = compare_runs(old, new)
    assert "private" not in json.dumps(result)
    assert all(result["protocol"][key] == "changed" for key in ("backend_id", "instructions_id", "evaluator_id"))
    assert result["before"]["first_editor"]["structured"]["started"] == 2
    after = result["after"]
    assert after["first_editor"]["python"]["first_match"] == 1
    assert after["first_editor"]["local"]["calls"] == 0
    assert after["first_editor"]["none"]["started"] == after["stalled_turns"] == 1
    assert after["preserve_edits"]["rates_over_scheduled"]["final_match"] == 1
    assert after["rates_over_scheduled"]["final_match"] == 2/3
    assert after["coverage"] == {"complete": 1, "partial": 0, "not_assessed": 2}
    assert after["matched_without_completion"] == 1 and after["failed"] == 2
    assert after["usage"]["cost"] is None and after["usage"]["missing_calls"]["total_tokens"] == 1


@pytest.mark.parametrize("events,category", [
    (["verification", "blocked", "committed", "plan", "committed"], "python"),
    (["extract", "unsupported", "changes", "committed"], "python"),
    (["execution_error", "plan", "committed"], "unknown"),
    (["verification", "changes", "execution_error"], "structured"),
    (["private"], "unknown"),
])
def test_legacy_v3_route_uses_only_first_attempt(events, category):
    report = _report(3)
    report["rows"][0]["events"] = events
    assert compare_runs(report, report)["turns"][0]["before"]["first_editor"] == category


def _material_pair():
    report = _report(3)
    report["rows"][0].update(first_outcome="matched", commits=1)
    report["rows"][1].update(first_outcome="rejected", commits=1)
    report["rows"][2].update(commits=0)
    raw = json.dumps(report, indent=2).encode("utf8") + b"\r\n"
    def measurement(status):
        if status == "not_committed":
            return dict(status=status)
        return dict(status=status, missing_mm3=1 if status == "mismatch" else 0,
                    extra_mm3=0, sample_matched=True)
    records = [dict(id=row["id"], turn=row["turn"], first=measurement(first), final=measurement(final))
               for row, (first, final) in zip(report["rows"], [
                   ("match", "mismatch"), ("not_committed", "match"), ("not_committed", "not_committed")])]
    return raw, dict(suite=report["suite"], cases_id=report["cases_id"], freecad=report["freecad"],
                     scheduled=3, mode="online", tolerance_mm3=1e-4, rows=records,
                     report_sha256=hashlib.sha256(raw).hexdigest(), reference_sha256="a"*64,
                     summary={"final": {"match": 999}})


def test_material_comparison_keeps_independent_disagreement_and_recounts_rows(tmp_path):
    raw, audit = _material_pair()
    result = compare_runs(raw, raw, before_material=audit)
    before = result["before"]
    assert before["final_match"] == 2 and before["material"]["final"]["match"] == 1
    assert before["material"]["first"]["not_committed"] == 2
    assert before["material"]["final"]["spot_check_false_positive"] == 1
    assert before["material"]["final"]["rate_over_scheduled"] == 1/3
    assert result["after"]["material"] is None and "private" not in json.dumps(result)
    source, material, dest = (tmp_path / n for n in ("run.json", "audit.json", "compare.json"))
    source.write_bytes(raw)
    material.write_text(json.dumps(audit), encoding="utf8")
    assert main(["--before", str(source), "--before-material", str(material), "--after", str(source),
                 "--after-material", str(material), "--output", str(dest)]) == 0
    cli = json.loads(dest.read_text(encoding="utf8"))
    assert cli["protocol"]["material_reference"] == "same"
    assert cli["before"]["material"] == cli["after"]["material"] == before["material"]


@pytest.mark.parametrize("tamper", ["report", "suite", "order", "volume", "status", "sample", "no_commit"])
def test_material_audit_rejects_substitution_and_inconsistent_measurement(tamper):
    raw, audit = _material_pair()
    first = audit["rows"][0]["first"]
    if tamper == "report":
        raw += b"\n"
    elif tamper == "suite":
        audit["suite"] = "other"
    elif tamper == "order":
        audit["rows"].reverse()
    elif tamper == "volume":
        first["extra_mm3"] = 0.01
    elif tamper == "status":
        first["status"] = "private"
    elif tamper == "sample":
        first["sample_matched"] = False
    else:
        audit["rows"][-1]["first"] = first
    with pytest.raises(ReportError, match="material"):
        compare_runs(raw, raw, after_material=audit)
