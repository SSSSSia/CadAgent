"""Coverage is a statement about available checks, separate from pass or fail."""
import pytest

from ui.design_report import render_design_report
from ui.strings import t
from ui.theme import _LIGHT_COLORS


@pytest.mark.parametrize("lang", ["zh", "en"])
@pytest.mark.parametrize("complete", [False, True])
def test_coverage_notice_is_prominent_and_never_quotes_unchecked_fragments(monkeypatch, lang, complete):
    monkeypatch.setenv("CADAGENT_LANG", lang)
    report = dict(rows=[dict(status="pass", source="Width", measured="20 mm")],
                  coverage=dict(complete=complete, reasons=[] if complete else ["private phrase <a>"],
                                uncovered=[] if complete else [{"start": 312, "end": 445}], unconfirmed=[]))
    html = render_design_report(report, _LIGHT_COLORS)
    key = "design_covered" if complete else "design_partial"
    assert html.index(t(key)) < html.index(t("design_source"))
    assert "private phrase" not in html and "312" not in html and "445" not in html
    if not complete:
        assert _LIGHT_COLORS.status_error in html
    del report["coverage"]
    assert t(key) not in render_design_report(report, _LIGHT_COLORS)


def test_empty_and_inconsistent_checks_are_never_presented_as_complete(monkeypatch):
    monkeypatch.setenv("CADAGENT_LANG", "zh")
    for rows in ([], [dict(status="unknown")], [dict(status="pass")]):
        html = render_design_report(dict(rows=rows, coverage=dict(complete=True, unconfirmed=[0])), _LIGHT_COLORS)
        assert t("design_partial") in html and t("design_covered") not in html
    assert render_design_report(dict(rows=[]), _LIGHT_COLORS) == ""


@pytest.mark.parametrize("status, reasons, rejected", [
    ("fail", [], False), ("unknown", [], False), ("pass", ["uncovered_text"], False), ("pass", [], True),
])
def test_stale_complete_flag_never_overrules_live_failure_or_restoration(status, reasons, rejected):
    report = dict(rows=[dict(status=status)], coverage=dict(complete=True, reasons=reasons), restored=rejected)
    html = render_design_report(report, _LIGHT_COLORS)
    assert t("design_partial") in html and t("design_covered") not in html
