"""Requirement feedback is readable and safe in a narrow chat panel."""
from __future__ import annotations

import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tests.helpers import load_module
from ui.design_report import render_design_report
from ui.theme import _DARK_COLORS, _LIGHT_COLORS


@pytest.mark.parametrize("lang", ["en", "zh"])
def test_gap_list_overrides_stale_pass_and_displays_only_known_labels(monkeypatch, lang):
    from ui.strings import t
    monkeypatch.setenv("CADAGENT_LANG", lang)
    report = dict(rows=[dict(source="A", measured="1 mm", status="pass")], coverage={"complete": True},
                  gaps={"reasons": ["unrecognized", "unavailable", "unavailable", "<img>", None, {}]})
    html = render_design_report(report, _LIGHT_COLORS)
    assert t("design_partial") in html and t("design_covered") not in html
    assert t("gap_unrecognized") in html and html.count(t("gap_unavailable")) == 1
    assert "img" not in html and "unavailable" not in html


@pytest.mark.parametrize(("lang", "labels"), [
    ("zh", ["逐项核对", "要求原文", "实测结果", "状态", "偏差", "未确认", "已核对"]),
    ("en", ["Requirement checks", "Requested", "Measured", "Status",
            "Mismatch", "Unverified", "Checked"]),
])
def test_report_languages_and_priorities(monkeypatch, lang, labels):
    monkeypatch.setenv("CADAGENT_LANG", lang)
    report = {"target": "Doc.Part", "rows": [
        {"source": "width", "status": "pass", "measured": "40 mm"},
        {"source": "finish", "status": "unknown", "measured": ""},
        {"source": "height", "status": "fail", "measured": "19 mm"},
    ]}
    html = render_design_report(report, _DARK_COLORS)
    assert "Doc.Part" in html and "19 mm" in html and "40 mm" in html
    assert html.index("height") < html.index("finish") < html.index(">width<")
    assert [html.index(label) for label in labels] == sorted(html.index(label) for label in labels)
    assert report["rows"][0]["source"] == "width"  # Display sort leaves persisted order intact.
    assert _DARK_COLORS.status_error in html


def test_report_escapes_untrusted_text_and_never_promotes_unknown_status(monkeypatch):
    monkeypatch.setenv("CADAGENT_LANG", "en")
    html = render_design_report({
        "target": "Doc.<b>Part</b>",
        "rows": [{"source": '<a href="bad">A&B</a>', "measured": "<img src=x>",
                  "kind": "<bad>", "axis": "<bad>", "status": "<script>"}],
    }, _LIGHT_COLORS)
    assert "Doc.&lt;b&gt;Part&lt;/b&gt;" in html
    assert "&lt;a href=&quot;bad&quot;&gt;A&amp;B&lt;/a&gt;" in html
    assert "&lt;img src=x&gt;" in html
    assert "Unverified" in html and "Checked" not in html
    assert all(tag not in html for tag in ("<a ", "<img", "<bad>", "<script>"))


def test_distinct_checks_on_the_same_request_remain_visible(monkeypatch):
    monkeypatch.setenv("CADAGENT_LANG", "zh")
    report = {"target": "", "rows": [
        {"source": "Z=0 至 10 mm", "status": "pass", "kind": "min", "axis": "Z", "measured": 0},
        {"source": "Z=0 至 10 mm", "status": "fail", "kind": "max", "axis": "Z", "measured": "9 mm"},
        {"source": "100 × 50 mm", "status": "pass", "kind": "extent", "axis": "X", "measured": "100 mm"},
        {"source": "100 × 50 mm", "status": "pass", "kind": "extent", "axis": "Y", "measured": "50 mm"},
    ]}
    html = render_design_report(report, _LIGHT_COLORS)
    assert html.count("Z=0 至 10 mm") == html.count("100 × 50 mm") == 2
    assert "Z 最小坐标" in html and "Z 最大坐标" in html
    assert "X 尺寸" in html and "Y 尺寸" in html
    assert ">0<" in html and "9 mm" in html
    assert "通过" not in html


def test_all_rows_remain_readable_with_mismatches_and_unknowns_first(monkeypatch):
    monkeypatch.setenv("CADAGENT_LANG", "zh")
    rows = [{"source": f"条件{i}", "status": "pass"} for i in range(64)]
    rows.extend([{"source": "缺少测量", "status": "unknown"}, {"source": "数值不符", "status": "fail"}])
    html = render_design_report({"rows": rows}, _LIGHT_COLORS)
    assert html.index("数值不符") < html.index("缺少测量") < html.index("条件0")
    assert all(f">条件{i}<" in html for i in range(64))
    assert "未显示" not in html


@pytest.mark.parametrize(("lang", "labels"), [
    ("zh", ["版本 3", "候选修改已拒绝", "已恢复上次有效版本", "候选实测", "沿用上版", "保护项"]),
    ("en", ["Revision 3", "Candidate rejected", "Previous revision restored",
            "Candidate values", "Inherited", "Protected"]),
])
def test_rejected_versions_identify_inherited_and_protected_checks(monkeypatch, lang, labels):
    monkeypatch.setenv("CADAGENT_LANG", lang)
    html = render_design_report({
        "target": "Doc.Box", "revision": 3, "restored": True,
        "rows": [
            {"source": "Width", "status": "pass", "kind": "extent", "inherited": True},
            {"source": "Keep hole <A>", "status": "fail", "kind": "preserve"},
        ],
    }, _LIGHT_COLORS)
    assert all(label in html for label in labels)
    assert "Keep hole &lt;A&gt;" in html
    assert html.index(labels[1]) < html.index("Keep hole")
    assert html.index(labels[5]) < html.index("Keep hole") < html.index(labels[4]) < html.index("Width")


def test_uncertain_rollback_wins_and_legacy_data_is_safe(monkeypatch):
    monkeypatch.setenv("CADAGENT_LANG", "en")
    report = {
        "historical": True, "revision": True, "restored": True, "restore_failed": True,
        "rows": [False, {"source": [], "status": {}, "kind": [], "inherited": "false"}],
    }
    html = render_design_report(report, _DARK_COLORS)
    assert "Historical measurements" in html and "Rollback unconfirmed" in html
    assert "Unverified" in html and "Candidate values" in html
    assert "Revision True" not in html and "restored" not in html and "Inherited" not in html
    assert not render_design_report({"rows": 7}, _LIGHT_COLORS)


def test_no_placeholder_needed_for_turn_messages(monkeypatch):
    from ui.strings import t
    monkeypatch.setenv("CADAGENT_LANG", "zh")
    assert t("design_restored") == "本次候选修改已回滚，表中为被拒结果。"
    assert "未进行修改" in t("design_conflict")
    assert "请检查" in t("design_restore_failed")
    assert "已失效" in t("design_superseded")


def test_panel_skips_empty_reports_and_publishes_once(monkeypatch):
    monkeypatch.setenv("CADAGENT_LANG", "en")
    monkeypatch.setitem(sys.modules, "PySide6", SimpleNamespace(QtCore=None))
    monkeypatch.setitem(sys.modules, "PySide6.QtGui", SimpleNamespace(QTextCursor=None))
    stream = load_module("report_panel_stream", "ui", "panel_stream.py")
    panel = Mock()
    append = stream._PanelStreamMixin._append_design_report
    append(panel, {})
    append(panel, {"rows": []})
    panel._publish_report.assert_not_called()
    report = {"rows": [{"source": "OD", "status": "pass", "measured": "Ø100 mm"}]}
    append(panel, report)
    panel._publish_report.assert_called_once_with(report)
    panel._insert_html.assert_not_called()
    assert "Ø100 mm" in render_design_report(report, _LIGHT_COLORS, compact=True)
