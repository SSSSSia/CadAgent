"""Reason codes and evidence progress must never authorize geometry or reveal inputs."""
from __future__ import annotations

from copy import deepcopy
import json
from types import SimpleNamespace

import pytest

from agent.completion import VerificationProgress, review_gaps
from agent.design_review import DesignReview
from agent.feature_model import Rejection
from agent.verification import GeometryResult
from core.feature_plan import FeatureError


TARGET = "Doc.PrivateObject"
REQUEST = "创建长方体，最小角点 (0,0,0)，尺寸为 9×12×3。"


def _review(text=REQUEST):
    def capture(target):
        return dict(target=target, identity="private:5", snapshot={
            "bounds": {"X": [0, 9], "Y": [0, 12], "Z": [0, 3]},
            "solid_count": 1, "volume": 324, "holes": [], "outer": [], "unsupported": [],
        })

    def measure(target, specs):
        return target, [dict(status="pass", measured="private measurements") for _ in specs]

    result = DesignReview(text, measure, capture=capture)
    if result.collecting:
        result.accept_proposal("[]")
    result.on_edit(TARGET)
    return result


def test_uncovered_request_uses_only_half_open_offsets_and_does_not_mutate_report():
    assert review_gaps(_review(), REQUEST) == dict(
        reasons=[], uncovered=[], unconfirmed=[], retryable=False, repairable=False)
    extra = "加上我的签名"
    request = REQUEST + extra
    review = _review(request)
    original = deepcopy(review.report)
    actual = review_gaps(review, request)
    assert "uncovered" in actual["reasons"]
    assert any(request[g["start"]:g["end"]] == extra for g in actual["uncovered"])
    assert not actual["retryable"] and not actual["repairable"]
    serialized = json.dumps(actual, ensure_ascii=False)
    assert "private" not in serialized.lower() and extra not in serialized
    assert review.report == original


@pytest.mark.parametrize("change,reason,retry,repair", [
    ({"status": "fail"}, "mismatch", False, True),
    ({"status": "unknown"}, "unsupported", False, False),
    ({"status": "unknown", "evidence_error": "unavailable"}, "unavailable", True, False),
    ({"status": "unknown", "evidence_error": "stale"}, "stale", False, False),
    ({"status": "unknown", "measured": ""}, "unavailable", True, False),
])
def test_status_and_machine_readable_cause_are_distinct(change, reason, retry, repair):
    review = _review()
    review.report["rows"][0].update(change)
    result = review_gaps(review, REQUEST)
    assert reason in result["reasons"] and 0 in result["unconfirmed"]
    assert result["retryable"] is retry and result["repairable"] is repair
    assert "private" not in json.dumps(result).lower()


def test_initial_unknown_and_stale_versions_never_become_a_repair_instruction():
    review = _review()
    review.report = review.target = None
    review.requirements = SimpleNamespace(rows=[{"kind": "unknown", "source": "private details"}])
    result = review_gaps(review, REQUEST)
    assert {"pending_edit", "unrecognized"} <= set(result["reasons"])
    assert not result["retryable"] and not result["repairable"]
    assert "private" not in json.dumps(result)
    assert review_gaps(review, REQUEST + " more")["reasons"] == ["request_changed"]
    assert review_gaps(None, REQUEST)["reasons"] == ["no_review"]


@pytest.mark.parametrize("case", ["old_revision", "other_object", "legacy_marker", "conflict", "lost"])
def test_expired_identity_overrides_row_mismatches(case):
    review = _review()
    review.report["rows"][0].update(status="fail")
    if case == "old_revision":
        review.report["revision"] -= 1
    elif case == "other_object":
        review.live["target"] = "Other.Body"
    elif case == "legacy_marker":
        review.report["rows"].append(dict(kind="preserve", status="unknown", source="目标对象版本"))
    elif case == "conflict":
        review.conflict = True
    else:
        review.restoration_failed = True
    gaps = review_gaps(review, REQUEST)
    assert ("rollback_failed" if case == "lost" else "stale") in gaps["reasons"]
    assert not gaps["repairable"] and not gaps["retryable"]


def test_inspections_never_request_edits_and_restored_candidates_do_not_request_rereads():
    review = _review()
    review.inspection = True
    review.report["rows"][0]["status"] = "fail"
    assert not review_gaps(review, REQUEST)["repairable"]
    review.inspection = False
    review.rejected = review.report
    review.report["restored"] = True
    assert review_gaps(review, REQUEST)["repairable"]
    review.report["rows"][0].update(status="unknown", evidence_error="unavailable")
    assert not review_gaps(review, REQUEST)["retryable"]


def test_rejected_replacement_is_repairable_only_if_the_original_was_restored():
    review = _review()
    review.rejected = review.report
    review.report["rows"].append(dict(kind="preserve", source="目标对象版本", status="fail",
                                      measured="candidate targeted a different object"))
    assert not review_gaps(review, REQUEST)["repairable"]
    review.report["restored"] = True
    gaps = review_gaps(review, REQUEST)
    assert gaps["repairable"] and gaps["reasons"] == ["mismatch"]
    review.restoration_failed = True
    assert not review_gaps(review, REQUEST)["repairable"]


def _execution(result, args="{}", *, tool="verify_geometry", key="A", description=""):
    return SimpleNamespace(result=result, tool_name=tool, tool_id=key, tool_args=args,
                           description=description, is_error=result.startswith(("ERROR", "FAIL")))


def _reading(body="volume=1 cm³", *, target=TARGET, tool="verify_geometry", checked=(), **kwargs):
    value = GeometryResult("OK: inspection\nFreeCAD BREP measurements (mm): " + body,
                           target=target, checked=checked)
    return _execution(value, tool=tool, **kwargs)


def test_equivalent_world_measurements_ignore_expected_numbers_descriptions_and_stdout():
    progress = VerificationProgress()
    for i, value in enumerate(("1 cm³", "1000.00 mm3", "1e3 立方毫米")):
        args = json.dumps({"volume": 1000 + i, "description": str(i)})
        reading = _reading("volume=" + value + "\nGenerated stdout (unverified):" + str(i), args=args,
                           tool="execute_code" if i == 1 else "verify_geometry", key=str(i), description=str(i))
        progress.observe([reading])
        assert progress.repeats == i
    progress.observe([_reading("volume=1100 mm³")])
    assert progress.repeats == 0


def test_world_coordinate_lists_and_reordered_batches_are_the_same_observation():
    progress = VerificationProgress()
    a = _reading("center=(10.0,20,-30) mm")
    b = _reading("center=(1,2,-3) cm")
    c = _reading("center=[10,20,-30]毫米", target="Doc.Another")
    for i, batch in enumerate(([a, c], [c, b], [a, a, c])):
        progress.observe(batch)
        assert progress.repeats == i
    progress.observe([_reading("center=(10,20,-29.9) mm")])
    assert progress.repeats == 0


def test_rechecking_a_failure_with_changing_expected_values_is_not_progress():
    progress = VerificationProgress()
    for i in (0, 1, 2):
        result = GeometryResult(f"ERROR: Expected volume={i}, measured 52.000 mm3.", failed=True,
                                mismatch=(TARGET, "volume", i))
        progress.observe([_execution(result, json.dumps({"volume": i}))])
        assert progress.repeats == i
    changed = GeometryResult("ERROR: Expected volume=8, measured 51 mm3.", failed=True,
                             mismatch=(TARGET, "volume", 8))
    progress.observe([_execution(changed)])
    assert not progress.repeats


def test_distinct_fields_or_changed_target_receive_another_attempt():
    progress = VerificationProgress()
    for item in (_reading(), _reading(checked=[{"solid_count": 1}]),
                 _reading(checked=[{"volume": 1000}]), _reading(target="Other.Body")):
        progress.observe([item])
        assert progress.repeats == 0
        progress.observe([item])
        assert progress.repeats == 1


def test_reordered_checks_and_grouped_calls_do_not_create_evidence():
    progress = VerificationProgress()
    size = {"size": [10, 20, 30]}
    volume = {"volume": 6000}
    for i, checks in enumerate(([size, volume], [volume, size], [{**volume, **size}])):
        result = GeometryResult("OK: compared", target=TARGET, checked=checks)
        progress.observe([_execution(result)])
        assert progress.repeats == i
    progress.reset()
    for i, batch in enumerate(([_reading(checked=[size]), _reading(checked=[volume])],
                               [_reading(checked=[{**size, **volume}])], [_reading()])):
        progress.observe(batch)
        assert progress.repeats == i


def test_alternating_unavailable_outputs_and_measurements_stop_without_edit():
    progress = VerificationProgress()
    broken = _execution("ERROR: Vision unavailable for this turn.", tool="capture_view")
    for i, batch in enumerate(([broken], [_reading()], [broken], [_reading()])):
        progress.observe(batch)
        assert progress.repeats == max(0, i - 1)
    progress.observe([_execution(GeometryResult("OK", edited=True), tool="apply_features"), _reading()])
    assert progress.repeats == 0
    progress.observe([_reading()])
    assert progress.repeats == 0
    progress.observe([_reading()])
    assert progress.repeats == 1
    progress.reset()  # new steering request
    progress.observe([_reading()])
    assert progress.repeats == 0


def test_unavailable_output_does_not_become_new_evidence_by_changing_arguments():
    progress = VerificationProgress()
    for i in (0, 1, 2):
        result = GeometryResult("ERROR: No document to measure.", failed=True)
        progress.observe([_execution(result, json.dumps({"document": "Doc", "volume": i}))])
        assert progress.repeats == i
    progress.observe([_execution(result, '{"document":"Another"}')])
    assert progress.repeats == 0


def test_visual_rephrasing_is_not_evidence_and_a_different_image_is_new_work():
    progress = VerificationProgress()
    for i in range(3):
        progress.observe([_execution(f"image analysis {i}", '{"image_path":"first"}', tool="analyze_image")])
        assert progress.repeats == i
    progress.observe([_execution("image analysis", '{"image_path":"second"}', tool="analyze_image")])
    assert not progress.repeats


def test_rejection_key_order_and_number_spelling_collapse_but_new_corrections_survive():
    progress = VerificationProgress()
    rejected = Rejection(FeatureError("invalid_value", "Nonpositive length.", "a.length"))
    for i, args in enumerate((
        '{"changes":{"length":0,"k":5}}',
        '{"changes":{"k":5.0,"length":-0.0},"description":"another spelling"}',
        '{"description":"try again","changes":{"length":0,"k":5e0}}',
    )):
        progress.observe([_execution(rejected, args, tool="apply_features", key=str(i))])
        assert progress.repeats == i
    progress.observe([_execution(rejected, '{"changes":{"length":1,"k":5}}', tool="apply_features")])
    assert progress.repeats == 0


@pytest.mark.parametrize("reverse", [False, True])
def test_full_three_cycle_threshold_in_both_tool_orders(reverse):
    result = Rejection(FeatureError("missing_reference", "No matching geometry"))
    actions = [_execution(result, tool="apply_features"), _reading()]
    progress = VerificationProgress()
    if reverse:
        actions.reverse()
    for i, action in enumerate(actions * 3):
        progress.observe([action])
        assert (progress.repeats == 2) == (i == 5)
