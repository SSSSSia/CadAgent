"""A repeated trial must be a different measured execution under the same protocol."""
from copy import deepcopy
import hashlib
import json

import pytest

from scripts import summarize_cad_repeats as reports
from scripts.benchmark_cad import _suite_info
from scripts.compare_cad_runs import ReportError


def encode(report, audit):
    raw = json.dumps(report, sort_keys=True).encode()
    return raw, {**audit, "report_sha256": hashlib.sha256(raw).hexdigest()}


def sample(index=0, suite="transfer"):
    cases = reports._SUITES[suite]
    run = dict(mode="online", report_version=3, execution_id=f"{index:032x}", max_calls_per_turn=5,
               freecad=["1", "1", "1"], python=[3, 11, 0], instructions_id="a"*16, backend_id="b"*16,
               evaluator_id="c"*16, **_suite_info(suite, cases), rows=[], summary={"measured_completions": 999})
    audit = dict(suite=suite, mode="online", cases_id=run["cases_id"], reference_sha256="d"*64,
                 tolerance_mm3=1e-4, freecad=run["freecad"], scheduled=run["expected_turns"], rows=[])
    for case in cases:
        for turn in range(1, len(case["turns"])+1):
            base = {"id": case["id"], "turn": turn}
            request = dict(stage="agent", seconds=index+1, prompt_tokens=3, completion_tokens=1, total_tokens=4)
            row = dict(**base, events=["plan", "committed", "measured_finish"], requests=[request], calls=1,
                       first_outcome="matched", first_match=True, final_match=True, agent_success=True,
                       stop_reason="measured", statuses=["pass"],
                       coverage=dict(complete=True, reasons=[], uncovered_count=0, unconfirmed_count=0),
                       attempts=1, commits=1)
            run["rows"].append(row)
            match = dict(status="match", missing_mm3=0, extra_mm3=0, sample_matched=True)
            audit["rows"].append(dict(**base, first=dict(match), final=dict(match)))
    return run, audit


def test_repeated_checks_distinguish_rays_from_bidirectional_material():
    trials = []
    for index in range(2):
        run, audit = sample(index, "spatial")
        reading = dict(status="relations_match", material_lengths_mm={
            "+X": 4, "-X": 2, "-Y": 0, "+Y": 5, "+Z": 3, "-Z": 3})
        audit["rows"][0].update(first=reading, final=reading)
        trials.append(encode(run, audit))
    result = reports.summarize(trials)
    assert result["overall"]["final"] == 6 and result["overall"]["spot_check_only"] == 0
    assert result["overall"]["material"]["final"] == {"match": 4, "relations_match": 2}
    assert result["metric"] == "analytic_and_audit"


def test_analytic_material_and_actual_measurement_are_distinct():
    run, audit = sample(1)
    audit["rows"][2]["final"].update(status="mismatch", missing_mm3=2)
    run["rows"][0]["events"].remove("measured_finish")
    run["rows"][0]["events"][0] = "repair"
    run["rows"][0].update(agent_success=False, stop_reason="budget",
                          graph_requests=[{"form": "repair", "preflight_rejection": True}])
    run["rows"][2]["requests"][0].pop("total_tokens")
    result = reports.summarize([encode(*sample()), encode(run, audit)])["overall"]
    assert result["scheduled"] == result["first"] == 6
    assert result["final"] == result["measured"] == 5 and result["measured_and_matched"] == 4
    assert result["measured_mismatch"] == result["spot_check_only"] == 1
    assert result["edits"] == {"scheduled": 2, "started": 2, "matched": 2, "local": 0}
    assert result["all_repetitions"]["final"] == 2 and result["unique_turns"] == 3
    assert result["matched_repetitions"] == {"0": 0, "1": 1, "2": 2}
    assert result["repair_outcomes"] == {"committed": 1}
    assert result["usage"]["total_tokens"] == {"reported_sum": 20, "reported_calls": 5, "complete": False}
    assert result["repair_requests"] == result["preflight_rejections"] == 1


def test_duplicate_copy_even_with_a_new_id_or_regenerated_summary_is_refused():
    run, audit = sample()
    copy = deepcopy(run)
    copy.update(summary={}, execution_id="f"*32)
    with pytest.raises(ReportError, match="duplicate_sample"):
        reports.summarize([encode(run, audit), encode(copy, audit)])


def test_unfinished_matching_geometry_separates_unknown_checks_and_missing_coverage():
    run, audit = sample(1)
    for row, statuses in zip(run["rows"], (["pass"], ["pass", "unknown"], [])):
        row.pop("coverage")
        row.update(agent_success=False, statuses=statuses, stop_reason="budget",
                   requests_after_last_commit=1, events=["plan", "committed", "budget"])
    result = reports.summarize([encode(*sample()), encode(run, audit)])["overall"]
    assert result["final"] == 6 and result["measured"] == 3
    assert result["matched_without_measured_finish"] == {
        "count": 3, "budget_stops": 3, "coverage_not_recorded": 3, "requests_after_commit": 3,
        "checks": {"unknown": 1, "listed_checks_pass": 1, "no_checks": 1},
    }


@pytest.mark.parametrize("problem", ["skipped", "partial", "missing", "unconfirmed", "status", "stop",
                                     "unknown", "summary", "empty", "attempts", "first", "after"])
def test_measured_finish_requires_host_evidence_and_correct_order(problem):
    run, audit = sample(1)
    row = run["rows"][0]
    if problem == "skipped":
        row.update(final_match=False)
        audit["rows"][0]["final"].update(status="mismatch", missing_mm3=1, sample_matched=False)
        run["rows"][1] = dict(id=row["id"], turn=2, skipped="no_valid_base", events=["measured_finish"])
        audit["rows"][1].update(first={"status": "skipped"}, final={"status": "skipped"})
    elif problem == "partial":
        row["coverage"]["complete"] = False
    elif problem == "missing":
        del row["coverage"]
    elif problem == "unconfirmed":
        row["coverage"]["unconfirmed_count"] = 1
    elif problem == "status":
        row["statuses"] = ["untrusted"]
    elif problem == "stop":
        row["stop_reason"] = "budget"
    elif problem == "unknown":
        row["statuses"] = ["pass", "unknown"]
    elif problem == "summary":
        row["agent_success"] = False
    elif problem == "empty":
        row["statuses"] = []
    elif problem == "attempts":
        row["attempts"] = 2
    elif problem == "first":
        row["attempts"] = 2
        row["events"][:0] = ["plan", "rejected"]
    elif problem == "after":
        row["events"].append("budget")
    with pytest.raises(ReportError):
        reports.summarize([encode(*sample()), encode(run, audit)])


@pytest.mark.parametrize("field, value", [
    ("report_version", 2), ("python", [3, 12, 3]), ("max_calls_per_turn", 6), ("backend_id", "d"*16),
    ("evaluator_id", "e"*16), ("instructions_id", "d"*16), ("mode", "scripted"), ("controls_id", "z"*16),
    ("resumed_evaluator_id", "e"*16), ("cases_id_version", 1), ("execution_id", "0"*32),
    ("execution_id", "../name"),
])
def test_protocol_changes_and_copied_runs_do_not_enter_one_pool(field, value):
    run, audit = sample(1)
    run[field] = value
    with pytest.raises(ReportError):
        reports.summarize([encode(*sample()), encode(run, audit)])


def test_unrun_and_skipped_turns_remain_in_the_denominator():
    run, audit = sample(1)
    run["rows"] = run["rows"][:2]
    run["rows"][0]["final_match"] = False
    audit["rows"][0]["final"].update(status="mismatch", missing_mm3=2, sample_matched=False)
    second = run["rows"][1]
    run["rows"][1] = dict(id=second["id"], turn=2, skipped="no_valid_base")
    for entry, status in zip(audit["rows"][1:], ("skipped", "not_run")):
        entry.update(first={"status": status}, final={"status": status})
    total = reports.summarize([encode(*sample()), encode(run, audit)])["overall"]
    assert total["scheduled"] == 6 and total["started"] == 4 and total["final"] == 3
    assert total["edits"]["scheduled"] == 2 and total["edits"]["matched"] == 1
    assert total["not_run"] == total["skipped"] == 1
    assert total["all_repetitions"]["final"] == 0


@pytest.mark.parametrize("error", ["missing", "audit", "duplicate", "seconds", "commit", "stage", "skip", "roster"])
def test_require_bound_audits_same_schedule_and_distinct_sources(error):
    run, audit = sample(1)
    first = run["rows"][0]
    if error == "audit":
        audit["reference_sha256"] = "f"*64
    elif error == "duplicate":
        run["rows"][2]["id"] = first["id"]
    elif error == "seconds":
        first["requests"].clear()
    elif error == "commit":
        first["commits"] = 0
    elif error == "stage":
        first["requests"][0]["stage"] = "untrusted"
    elif error == "skip":
        run["rows"][1].update(skipped=True)
    elif error == "roster":
        audit["rows"][1]["turn"] = 1
    trial = encode(run, audit)
    if error == "missing":
        trial = trial[0], None
    with pytest.raises(ReportError):
        reports.summarize([encode(*sample()), trial])


def test_multiple_suites_equally_weight_every_planned_turn(tmp_path):
    files = []
    trials = []
    for i, suite in enumerate(("transfer", "fresh", "transfer", "fresh")):
        raw, audit = encode(*sample(i, suite))
        report = tmp_path / f"report{i}.json"
        evidence = tmp_path / f"material{i}.json"
        report.write_bytes(raw)
        evidence.write_text(json.dumps(audit), encoding="utf8")
        files.extend(["--run", str(report), str(evidence)])
        trials.append((raw, audit))
    with pytest.raises(ReportError, match="unbalanced"):
        reports.summarize(trials[:-1])
    dest = tmp_path / "summary.json"
    assert reports.main([*files, "--output", str(dest)]) == 0
    result = json.loads(dest.read_bytes())
    assert result["overall"]["final"] == 12 and result["overall"]["unique_turns"] == 6
    assert result["repetitions"] == 2
    assert reports.main([*files, "--output", str(dest)]) == 2
