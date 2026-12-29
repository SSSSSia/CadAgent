"""The dock must distinguish measured conditions, request coverage and evidence age."""
from copy import deepcopy

import pytest

from ui.design_report import render_design_report
from ui.report_state import summarize_report, uncovered_spans
from ui.strings import t
from ui.theme import _DARK_COLORS, _LIGHT_COLORS


@pytest.mark.parametrize("lang", ["en", "zh"])
def test_material_reference_updated_by_same_request_keeps_both_results_and_one_quote(monkeypatch, lang):
    monkeypatch.setenv("CADAGENT_LANG", lang)
    request = "change length"
    report = {"rows": [
        dict(kind="material", source=request, inherited=True, measured="0 mm³", status="pass"),
        dict(kind="min", source=request, axis="Z", measured="3 mm", status="pass")]}
    before = deepcopy(report)
    html = render_design_report(report, _LIGHT_COLORS, compact=True, links=[1])
    assert html.count(request) == 1 and html.index(request) < html.index(t("design_updated_material"))
    assert t("design_inherited") not in html and 'href="locate:1"' in html
    assert "0 mm³" in html and "3 mm" in html and report == before
    report["rows"][0]["status"] = "fail"
    html = render_design_report(report, _DARK_COLORS, compact=True)
    assert html.index(t("design_updated_material")) < html.index(request)
    assert t("design_fail") in html
    assert render_design_report(report, _LIGHT_COLORS).count(request) == 2


def _report():
    return dict(
        revision=3, target="Design.Result",
        rows=[
            dict(source="width", kind="extent", axis="X", measured="8 mm", status="pass"),
            dict(source="height", kind="extent", axis="Z", measured="6 mm", status="pass"),
            dict(source="bottom", kind="min", axis="Z", measured=0, status="pass"),
        ],
        coverage=dict(complete=True, reasons=[], uncovered=[], unconfirmed=[]),
        gaps=dict(reasons=[], uncovered=[], unconfirmed=[], retryable=False, repairable=False),
    )


@pytest.mark.parametrize("data", [None, {}, [], {"rows": "invalid"}, {"rows": []}])
def test_no_report_never_means_success(data):
    summary = summarize_report(data)
    assert summary["state"] == "empty"
    assert summary["total"] == summary["passed"] == 0


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_complete_needs_coverage_and_measurements(monkeypatch, lang):
    monkeypatch.setenv("CADAGENT_LANG", lang)
    r = _report()
    summary = summarize_report(r)
    assert summary["state"] == "verified"
    assert summary["passed"] == summary["total"] == 3
    assert summary["failed"] == summary["unknown"] == summary["uncovered"] == 0
    assert ("已核验" if lang == "zh" else "Checks passed") == summary["title"]
    assert "3" in summary["detail"]
    assert t("design_covered") in render_design_report(r, _LIGHT_COLORS, compact=True)
    del r["coverage"]  # Example: reassessing old targets after manual parameter edits
    assert summarize_report(r)["state"] == "partial"


@pytest.mark.parametrize("field,value", [
    ("measured", None), ("measured", "   "), ("measured", []), ("measured", True),
    ("measured", float("nan")), ("measured", float("inf")), ("kind", "unknown"),
    ("kind", {}), ("kind", "not_a_check"), ("source", ""),
    ("status", "ok"), ("status", False), ("status", []),
    ("evidence_error", "unavailable"),
])
def test_empty_reading_and_corrupted_success_not_promoted(field, value):
    r = _report()
    r["rows"][0][field] = value
    summary = summarize_report(r)
    assert summary["state"] == "partial"
    assert summary["unknown"] == 1 and summary["passed"] == 2
    html = render_design_report(r, _DARK_COLORS, compact=True)
    assert t("design_covered") not in html and t("design_unknown") in html


@pytest.mark.parametrize("changes", [
    dict(coverage=""), dict(coverage={"complete": 1}), dict(coverage={"complete": True, "reasons": None}),
    dict(coverage={"complete": False}), dict(coverage={"complete": True, "reasons": ["turn_incomplete"]}),
    dict(gaps=42), dict(gaps={"unconfirmed": [50]}), dict(gaps={"reasons": ["pending_output"]}),
    dict(gaps={"outputs": ["export_step"]}), dict(gaps={"reasons": ["unknown"]}),
    dict(gaps={"repairable": True}), dict(restored="false"), dict(historical="true"),
    dict(target=" "), dict(target=False), dict(revision=0), dict(revision=True),
    dict(rows=[]), dict(rows=[None]),
])
def test_partial_malformed_or_unfinished_evidence(changes):
    r = {**_report(), **changes}
    assert summarize_report(r)["state"] == "partial"
    assert t("design_covered") not in render_design_report(r, _LIGHT_COLORS, compact=True)


def test_missing_text_count_is_not_merged_with_failed_or_pending_rows():
    r = _report()
    r["coverage"].update(complete=False, unconfirmed=[0, 1], uncovered=[dict(start=102, end=107)])
    r["gaps"].update(unconfirmed=[0, 1], uncovered=[dict(start=102, end=107),
                                                   dict(start=106, end=119), dict(start=True, end=2)])
    r["rows"][1]["status"] = "fail"
    before = deepcopy(r)
    summary = summarize_report(r)
    assert summary["state"] == "failed"
    assert [summary[k] for k in ("passed", "failed", "unknown", "total", "uncovered")] == [1, 1, 1, 3, 2]
    assert uncovered_spans(r) == {(102, 107), (106, 119)}
    html = render_design_report(r, _LIGHT_COLORS, compact=True)
    assert html.count(t("design_reading_gap")) == 1
    assert html.index("height") < html.index("width<br>") < html.index("bottom")
    assert "102" not in html + summary["detail"] and "119" not in html + summary["detail"]
    assert r == before


@pytest.mark.parametrize("changes, state", [
    ({"restored": True}, "restored"),
    ({"restored": True, "restore_failed": True}, "restore_failed"),
    ({"restored": True, "gaps": {"reasons": ["rollback_failed"]}}, "restore_failed"),
    ({"restored": True, "coverage": {"reasons": ["rollback_failed"]}}, "restore_failed"),
    ({"stale": True, "restore_failed": True}, "restore_failed"),
    ({"gaps": {"reasons": ["stale"]}}, "stale"),
    ({"stale": True}, "stale"),
    ({"coverage": {"complete": True, "reasons": ["request_changed"]}}, "stale"),
    ({"coverage": {"complete": True, "reasons": ["stale_review"]}}, "stale"),
    ({"historical": True}, "historical"),
    ({"historical": True, "restore_failed": True}, "historical"),
    ({"historical": True, "restored": True}, "historical"),
])
def test_past_and_rejected_candidates_are_never_verified(changes, state):
    r = {**_report(), **changes}
    result = summarize_report(r)
    assert result["state"] == state
    html = render_design_report(r, _LIGHT_COLORS, compact=True)
    assert t("design_covered") not in html
    if state in ("historical", "stale"):
        assert t("design_historical") in html and _LIGHT_COLORS.status_success not in html
    if state == "restore_failed" or r.get("restore_failed"):
        assert t("design_rollback_unknown") in html and t("design_rejected") not in html
    elif r.get("restored"):
        assert t("design_rejected") in html and t("design_candidate") in html


def test_expiry_is_independent_of_documented_row_history():
    report = _report()
    assert summarize_report(report, stale=True)["state"] == "stale"
    assert t("gap_stale") in render_design_report(report, _LIGHT_COLORS, compact=True, stale=True)
    assert summarize_report(report)["state"] == "verified"
    report["rows"][2]["evidence_error"] = "stale"
    assert summarize_report(report)["state"] == "stale"


def test_unknown_reason_falls_back_to_safe_partial_notice():
    report = _report()
    report["gaps"]["reasons"] = ["<a> arbitrary strings", {}, []]
    html = render_design_report(report, _DARK_COLORS, compact=True)
    assert "arbitrary strings" not in html and t("design_partial") in html


@pytest.mark.parametrize("target", [r"C:\working\directory\private.FCStd", "/tmp/private.FCStd",
                                    "file:///docs/private.FCStd", "Design" + "private" * 12 + ".Result"])
def test_compact_data_wraps_and_omits_paths(target):
    r = _report()
    r["target"] = target
    r["rows"][0]["source"] = "<b>" + "a" * 96 + "&"
    r["rows"][0]["measured"] = "<img src=bad>"
    html = render_design_report(r, _DARK_COLORS, compact=True)
    assert "private.FCStd" not in html and target not in html
    assert "a" * 25 not in html and "a" * 96 in html.replace("\u200b", "")
    assert "&lt;img src=bad&gt;" in html and "width=\"39%\"" not in html
    assert "<img" not in html and "&lt;b&gt;" in html
