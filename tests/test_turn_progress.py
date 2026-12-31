"""The public trace depends on real events, not narration, tool stdout or phase timers."""
from __future__ import annotations

from copy import deepcopy
import json

import pytest

from agent.build_events import Build, notify, observed_miss, observing, proposing
from agent.feature_model import Rejection
from agent.verification import GeometryResult
from core.feature_plan import FeatureError
from ui.intent_report import concept_lines
from ui.theme import _LIGHT_COLORS
from ui.turn_progress import TurnProgress, document_lines, recap, recap_html


@pytest.fixture(autouse=True)
def locale(monkeypatch):
    monkeypatch.setenv("CADAGENT_LANG", "zh")


def plan(size=4):
    return [
        dict(id="s", op="box", size=[25, 9, 12]),
        dict(id="private_name", op="box", size=[12, 8, size]),
        dict(id="result", op="cut", left="s", right="private_name"),
    ]


def opening(amount, status="pass"):
    return dict(spec=dict(kind="opening", backed=True, axis="+Z"), status=status,
                measured=dict(back_axis="-Z", back_material=amount, missing_walls=["-Z"] if amount == 0 else []))


def test_listener_is_local_inert_outside_scope_and_safe_if_a_view_closes():
    seen = []
    notify("measure")
    with observing(lambda *e: seen.append(e)):
        proposing(plan(), dirty={"result"})
        with observing(None):
            notify("measure")
        with observing(lambda *_: 1/0):
            notify("build")
        notify("measure")
    notify("measure")
    assert [item[0] for item in seen] == ["proposal", "measure"]
    assert seen[0][1].operations == ("cut",)
    assert seen[0][1].cutters[-1][-1] == 4


def test_live_trace_separates_proposal_observation_and_a_successful_change():
    p = TurnProgress()
    p.request(design=True)
    assert "构思" in p.live()[0] and not p.snapshot()
    p.preparing("apply_features")
    assert "拟定" in p.live()[0] and not p.snapshot()
    with observing(p.event):
        p.start("apply_features")
        proposing(plan())
        assert "方案" in p.live()[0] and not p.snapshot()
        notify("build")
        assert "建模" in p.live()[0] and "切削" in p.live()[1]
        notify("measure")
        assert p.phase == "measure"
        observed_miss([opening(0, "fail")])
        p.finish("apply_features", "FAIL: <img src=bad>", "failed")
        assert p.snapshot() == {"finding": "no_floor"}
        p.request()
        assert "调整" in p.live()[0] and "0 mm" in p.live()[1]
        p.start("apply_features")
        proposing(plan(3))
        notify("build")
        assert "4 → 3 mm" in p.live()[1]
        notify("measure")
        assert p.phase == "recheck"
        assert p.snapshot() == {"finding": "no_floor"}
        p.finish("apply_features", GeometryResult("OK: narrative", edited=True), "ok")
    result = json.loads(json.dumps(p.snapshot()))
    assert result["change"] == ["Z", 4, 3]
    rows = recap(result, ["底部此处余料 1 mm"], published=True)
    assert [label for label, _ in rows] == ["建模", "发现", "调整", "复测"]
    html = recap_html(rows, _LIGHT_COLORS)
    for word in ["apply_features", "private_name", "narrative", "src", "已核验"]:
        assert word not in html and word not in str(result)
    assert len(recap(result)) == 1
    assert "1 mm" not in str(recap(result, ["1 mm"], published=True, past=True))


@pytest.mark.parametrize("code,conflict,expected", [
    ("target_mismatch", "passage", "孔深"),
    ("target_mismatch", "bounds", "尺寸"),
    ("target_mismatch", "gap", "空隙"),
    ("backing_removed", "", "可能切穿"),
    ("empty_cut", "", "够不到"),
])
def test_preflight_is_not_a_failed_measurement(code, conflict, expected):
    p = TurnProgress()
    with observing(p.event):
        p.start("apply_features")
        proposing(plan())
        exc = FeatureError(code, "Never display these raw error details")
        exc.diagnostic.update(stage="preflight", conflict=conflict)
        p.finish("apply_features", Rejection(exc), "failed")
        p.request()
        assert expected in p.live()[1] and "实测" not in p.live()[1]
        p.start("apply_features")
        proposing(plan(2))
        notify("build")
        notify("measure")
        assert p.phase == "measure"
        p.finish("apply_features", GeometryResult("OK", edited=True), "ok")
    rows = recap(p.snapshot(), ["2 mm"], published=True)
    assert rows[-1][0] == "实测" and "复测" not in str(rows)
    assert "4 → 2" in str(rows) and "Never" not in str(rows)


@pytest.mark.parametrize("axis", ("X", "Y", "Z"))
def test_plan_rejections_explain_each_attempt_without_promoting_predictions(axis, monkeypatch):
    from ui.tool_feedback import tool_feedback
    from ui.turn_progress import step_rows

    progress = TurnProgress()
    for span in (None, 72, 36):
        progress.start("apply_features")
        error = FeatureError("missing_parameter" if span is None else "invalid_value",
                             "Untrusted 900 mm <img>", "component.span", node="component")
        if span is not None:
            error.diagnostic.update(conflict="span_bounds", axis=axis, requested=span, limit=36,
                                    private_text="Do not display")
        result = Rejection(error)
        feedback = tool_feedback("apply_features", result, True)
        progress.finish("apply_features", result, feedback["status"])
        progress.request()
        assert progress.phase == "adapt"
        text = progress.live()[1]
        assert text in feedback["detail"] and "Untrusted" not in str(feedback)
        if span:
            assert f"{axis} 向跨度 {span} mm" in text and "小于 36 mm" in text
            assert "尚未测量" in feedback["advice"] and "重试" in feedback["advice"]
            assert "mm" not in tool_feedback("apply_features", str(result), True)["detail"]
        else:
            assert "未定义的参数" in text
    saved = json.loads(json.dumps(progress.report_progress()))
    rows = step_rows(saved["steps"])
    assert len(rows) == len(set(rows)) == 3 and all(label == "预检" for label, _ in rows)
    assert "mm" not in rows[0][1] and recap(saved, past=True) == rows
    for raw in ("component", "900", "img", "Do not display", "实测", "复测"):
        assert raw not in str(saved) + str(rows)
    monkeypatch.setenv("CADAGENT_LANG", "en")
    restored = step_rows(saved["steps"])
    assert all(label == "Preflight" for label, _ in restored)
    assert "undefined parameter" in restored[0][1] and "less than 36 mm" in restored[-1][1]
    assert progress.live()[1] == restored[-1][1]
    progress.start("apply_features")
    progress.event("build", None)
    progress.event("measure", None)
    assert progress.phase == "measure" and not progress.rechecked


@pytest.mark.parametrize("axis,requested,limit", [
    ("+Z", 60, 30), ("<b>bad", 60, 30), (["X"], 60, 30), ("Y", True, 1), ("Z", 60, True),
    ("Z", float("nan"), 1), ("X", 60, float("inf")), ("Y", 60, 0), ("Z", 4, 5),
    ("Z", 10**24, 1), ("Y", "60", 30),
])
def test_invalid_span_metadata_never_appears_in_live_or_restored_steps(axis, requested, limit):
    from ui.tool_feedback import tool_feedback
    from ui.turn_progress import step_rows

    error = FeatureError("invalid_value", "60 mm")
    fields = dict(axis=axis, requested=requested, limit=limit)
    error.diagnostic.update(conflict="span_bounds", **fields)
    result = Rejection(error)
    p = TurnProgress()
    p.start("apply_features")
    p.finish("apply_features", result, "failed")
    assert not p.steps[0].keys() & fields.keys()
    restored = step_rows([dict(p.steps[0], **fields)])
    for text in (p.live()[1], str(restored), tool_feedback("apply_features", result, True)["detail"]):
        assert "mm" not in text and "<b>" not in text


@pytest.mark.parametrize("code,expected", [
    ("invalid_value", "取值"), ("unknown_field", "无法识别"), ("missing_node", "不存在"),
    ("unsupported_operation", "不支持"), ("repair_scope", "范围"), ("cycle", "相互依赖"),
])
def test_other_plan_errors_keep_a_specific_cause_without_exposing_tool_arguments(code, expected):
    p = TurnProgress()
    p.start("apply_features")
    p.finish("apply_features", Rejection(FeatureError(code, "raw 100 mm", "private.arg")), "failed")
    row, = recap(p.report_progress())
    assert row[0] == "预检" and expected in row[1]
    assert all(value not in str(row) for value in ("private", "raw", "100", code))


def test_later_preflight_failure_replaces_an_earlier_miss_without_claiming_remeasurement():
    p = TurnProgress()
    with observing(p.event):
        p.start("apply_features")
        proposing(plan(6))
        observed_miss([opening(0, "fail")])
        p.finish("apply_features", Rejection(FeatureError("invalid_intent", "")), "failed")
        assert p.snapshot()["finding"] == "no_floor"
        p.start("apply_features")
        proposing(plan(5))
        exc = FeatureError("target_mismatch", "")
        exc.diagnostic.update(stage="preflight", conflict="bounds")
        p.finish("apply_features", Rejection(exc), "failed")
        p.start("apply_features")
        proposing(plan(2))
        notify("measure")
        assert p.phase == "measure"
        p.finish("apply_features", GeometryResult("OK", edited=True), "ok")
    assert p.snapshot()["finding"] == "bounds"
    assert p.snapshot()["change"] == ["Z", 5, 2]
    assert "复测" not in str(recap(p.snapshot(), ["2 mm"], published=True))


def test_inconclusive_measurement_and_an_unsuccessful_retry_do_not_claim_a_change():
    p = TurnProgress()
    with observing(p.event):
        proposing(plan())
        observed_miss([opening(0, "unknown")])
        assert "0 mm" not in str(p.live())
        p.start("apply_features")
        proposing(plan(2))
        notify("build")
        p.finish("apply_features", Rejection(FeatureError("kernel_error", "")), "failed")
    assert p.snapshot() == {"finding": "uncertain"}
    assert "调整" not in str(recap(p.snapshot(), published=True))


@pytest.mark.parametrize("kind", ["renamed", "ambiguous", "unrelated"])
def test_only_identifiable_single_differences_can_supply_numeric_changes(kind):
    p = TurnProgress()
    nodes = plan(3)
    if kind == "renamed":
        nodes[1]["id"] = nodes[2]["right"] = "other"
    elif kind == "ambiguous":
        nodes[1]["size"][0] += 4
    else:
        nodes.append(dict(id="a", op="translate"))
    with observing(p.event):
        proposing(plan())
        observed_miss([opening(0, "fail")])
        proposing(nodes)
        notify("build")
        notify("measure")
        p.finish("apply_features", GeometryResult("OK", edited=True), "ok")
    assert p.snapshot()["retried"] and "change" not in p.snapshot()
    assert "重建" in str(recap(p.snapshot(), ["实测材料"], published=True))


def test_untrusted_text_history_and_camera_cannot_manufacture_a_build_or_success(monkeypatch):
    p = TurnProgress()
    for name in ("apply_features", "execute_code", "capture_view", "verify_geometry", "<img src=bad>"):
        p.start(name)
        p.finish(name, "OK: Created. All checks passed. 50 mm", "ok")
        assert not p.snapshot() and "50" not in str(p.live())
    forged = dict(actions=["<img src=bad>", {}, None], edited=True, finding=["no_floor"], retried=True,
                  change=["Z", True, 4])
    assert not recap(forged, published=True)
    assert "&lt;img" in recap_html([("X", "<img>")], _LIGHT_COLORS)
    p.start("capture_view")
    p.finish("capture_view", "ERROR: raw", "failed")
    p.request()
    assert "视图" in p.live()[1]
    monkeypatch.setenv("CADAGENT_LANG", "en")
    assert "view" in p.live()[1] and "raw" not in p.live()[1]


def test_live_snapshot_cannot_be_replaced_by_a_specification_or_reused_after_rollback():
    report = dict(target="D.O", rows=[dict(kind="bore_group", source="A", measured="2", status="pass")],
                  coverage=dict(complete=True))
    live = dict(target="D.O", identity="uid", snapshot=dict(bounds={"X": [-2, 12], "Y": [0, 10], "Z": [-6, 6]},
                hole_count=2, holes=[{"through": True}]*2, unsupported=[]))
    assert document_lines(live, report) == ["外形 14 × 10 × 12 mm", "检测到 2 个通孔"]
    assert not document_lines(dict(live, identity=""), report)
    assert not document_lines(dict(live, target="D.B"), report)
    for flag in ("restored", "stale", "historical", "restore_failed"):
        assert not document_lines(live, dict(report, **{flag: True}))
    assert not document_lines(live, dict(report, coverage={"complete": False}))
    live["snapshot"]["unsupported"] = ["Cannot establish through status"]
    assert len(document_lines(live, report)) == 1


def test_summary_requires_both_directions_to_claim_a_clear_path():
    row = dict(spec=dict(kind="sections", clear=["-Y", "+Y"]), status="pass",
               measured=dict(material_lengths={"-Y": 0, "+Y": 0}, conflicts=[]))
    report = dict(stage="document", readings=[opening(1.5), row], assumptions=["Untrusted text"])
    original = deepcopy(report)
    lines = concept_lines(report)
    assert "贯通" in str(lines) and "1.5 mm" in str(lines)
    assert "Untrusted" not in str(lines) and report == original
    row["measured"]["material_lengths"].pop("-Y")
    assert "贯通" not in str(concept_lines(report))
    row["status"] = "unknown"
    assert not concept_lines(report)


def test_measured_success_with_an_internal_repair_has_the_same_public_trace():
    p = TurnProgress()
    p.start("apply_features")
    with observing(p.event):
        for size in [8, 4]:
            proposing(plan(size))
            notify("build")
            notify("measure")
            if size == 8:
                observed_miss([opening(0, "fail")])
        p.finish("apply_features", GeometryResult("done", edited=True), "checked")
    assert p.snapshot()["measured_miss"] is True
    assert p.snapshot()["change"] == ["Z", 8, 4]
    assert isinstance(p.committed, Build)


@pytest.mark.parametrize("kind,status,message", [
    ("preserve", "fail", "试改影响了要求保留的部分"), ("extent", "fail", "实测结果与要求不符"),
    ("preserve", "unknown", "无法确认其余部分保持不变"), ("extent", "unknown", "还无法核实"),
])
def test_rollback_summary_applies_only_to_rejected_candidate(kind, status, message):
    from ui.turn_progress import rollback_reason
    report = dict(restored=True, rows=[dict(kind=kind, status=status, measured="Untrusted display")])
    brief = str(rollback_reason(report))
    assert message in brief and "Untrusted" not in brief and "复测" not in brief
    for flag in ("restore_failed", "historical", "stale"):
        assert not rollback_reason({**report, flag: True})
    assert not rollback_reason(dict(report, rows=[]))
    assert not rollback_reason(dict(report, restored=False))


def test_unknown_event_shapes_cannot_break_the_transaction_or_publish_a_false_observation():
    seen = []
    with observing(lambda *args: seen.append(args)):
        proposing([{"id": "n", "op": "cut", "right": "missing"}])
        observed_miss([{"status": "fail", "measured": None}])
        observed_miss([dict(opening(0, "fail"), spec=dict(kind="opening", backed="false"))])
        notify("build")
    assert seen == [("miss", "mismatch"), ("build", None)]


def test_verified_local_section_change_uses_previous_and_live_measurements():
    data = dict(actions=["box", "cut"], edited=True, section_delta=["Y", 2, [-1, 5], [2, 8]])
    rows = recap(data, ["Y 范围 2–8 mm"], published=True)
    assert rows == [("调整", "第 2 处 Y 中心 2 → 5 mm"), ("复测", "Y 范围 2–8 mm")]
    assert "2 → 5" not in str(recap(data, ["Y 范围 2–8 mm"], published=True, past=True))
    assert "2 → 5" not in str(recap(data, published=True))
    assert not recap(data, ["Y 范围 2–8 mm"])
    data["section_delta"] = ["Z", 3, [7.5, 12.5], [7.9, 12.1]]
    assert recap(data, ["ok"], published=True)[0] == ("调整", "第 3 处 Z 向宽度 5 → 4.2 mm")


@pytest.mark.parametrize("value", [
    ["X", True, [1, 3], [1, 4]], ["X", 2, [1, 3], [1, float("nan")]],
    ["<div>", 2, [4, 7], [3, 7]], ["Y", 1, [2, 4], "7"], ["Z", 2, [1, 3], [1, 3]],
])
def test_bad_or_unchanged_sections_cannot_supply_a_change(value):
    assert recap(dict(edited=True, section_delta=value), ["ok"], published=True) == [("实测", "ok")]


def test_trail_includes_every_failed_measurement_and_keeps_the_discarded_trial_separate():
    from ui.turn_progress import step_rows

    p = TurnProgress()
    with observing(p.event):
        for i, size in enumerate([4, 5, 6]):
            p.start("apply_features")
            notify("criteria", ("opening", "private", "connected"))
            proposing(plan(size))
            notify("build")
            notify("measure")
            observed_miss([dict(status="fail", spec=dict(kind="opening", axis="+Z"), measured=dict(
                path_clearance=0, material_span=[[0, 0, size], [0, 0, 10]]))])
            if i == 0:
                proposing(plan(10))
                notify("build")
                notify("trial_discarded")
            p.finish("apply_features", Rejection(FeatureError("spatial_mismatch", "untrusted")), "failed")
            p.request()
    result = json.loads(json.dumps(p.report_progress()))
    assert not any(k in str(result) for k in ("untrusted", "private", "apply_features"))
    rows = step_rows(result["steps"])
    assert [label for label, _ in rows] == ["计划", "建模", "发现", "试改", "调整", "复测", "调整", "复测"]
    assert all(value in rows[i][1] for i, value in (
        (2, "+Z 方向有 6 mm"), (3, "4 → 10 mm，未采用"), (4, "4 → 5 mm"),
        (5, "5 mm 材料"), (6, "5 → 6 mm"), (7, "4 mm 材料")))
    assert not result.get("edited") and not result.get("retried")
    assert recap(result, steps_shown=True) == []
    assert recap(result, past=True, published=False) == rows


def test_plan_change_and_preflight_have_no_measurements_until_there_is_a_checked_document():
    p = TurnProgress()
    p.start("apply_features")
    error = FeatureError("opening_conflict", "private details")
    error.diagnostic.update(stage="preflight", conflict="blocked_reverse")
    p.finish("apply_features", Rejection(error), "failed")
    p.start("apply_features")
    p.event("opening", "recess")
    p.event("criteria", ("backed",))
    p.event("build", None)
    p.event("measure", None)
    p.finish("apply_features", GeometryResult("OK: unsupported claim", edited=True), "ok")
    result = p.report_progress()
    plain = str(recap(result))
    assert "双向贯通" in plain and "沿用原造型" in plain
    assert "实测" not in plain and "复测" not in plain and "unsupported" not in plain
    assert recap(result, ["余料 2 mm"], published=True, steps_shown=True) == [("实测", "余料 2 mm")]
    assert "余料 2 mm" not in str(recap(result, ["余料 2 mm"], published=True, past=True))


def test_trace_is_bounded_and_history_values_cannot_supply_markup_or_a_verdict():
    from ui.turn_progress import step_rows

    raw = "<a href='revise:0'>claim</a>"
    forged = [None, True, dict(kind="plan", checks=[raw, {}, None]), dict(kind=raw),
              dict(kind="miss", issue="checked"), dict(kind="reject", issue="built"),
              dict(kind="miss", issue="observed"), dict(kind="resize", change=["Z", True, 10])]
    assert not step_rows(forged)
    for span in [[raw, 99], ["-Z", True], ["+X", float("inf")], None, {}, [], ["X", 9], 8]:
        rows = step_rows([dict(kind="miss", issue="blocked", barrier=span)])
        assert "mm" not in str(rows) and raw not in str(rows)
    p = TurnProgress()
    for i in range(80):
        p.start("apply_features")
        p.finish("apply_features", "ERROR: " + raw, "failed")
    assert len(p.report_progress()["steps"]) == 25
    assert str(recap(p.report_progress())).count("执行记录") == 1
    assert raw not in str(p.report_progress())


def test_script_steps_use_only_typed_checks_coalesce_edits_and_distinguish_a_blocked_call():
    from ui.turn_progress import step_rows

    p = TurnProgress()
    for _ in range(2):
        p.start("execute_code")
        p.finish("execute_code", GeometryResult("measured volume 9999", edited=True), "ok")
    p.start("execute_code")
    p.finish("execute_code", GeometryResult("done", edited=True, checked=[dict(
        holes=[dict(center=[1, 2, 3], diameter=17)])]), "checked")
    p.start("execute_code")
    p.event("restricted", None)
    p.finish("execute_code", "ERROR: unsafe raw text", "failed")
    trail = p.report_progress()["steps"]
    assert len(trail) == 3 and trail[-1] == dict(kind="reject", issue="restricted")
    text = str(step_rows(trail))
    assert text.count("已更新") == 1 and "孔参数" in text and "已跳过" in text
    assert all(x not in text for x in ("9999", "17", "unsafe", "已核验"))
    p.start("execute_code")
    p.finish("execute_code", "ERROR: something else", "failed")
    assert p.report_progress()["steps"][-1] == dict(kind="reject", issue="failed")


@pytest.mark.parametrize("locale,step_count", [("zh", "2 步"), ("en", "2 steps")])
def test_disclosure_only_hides_public_steps_and_escapes_values(monkeypatch, locale, step_count):
    from ui.strings import t
    from ui.turn_progress import trail_html
    monkeypatch.setenv("CADAGENT_LANG", locale)
    rows = [("Plan", "Read <probe>"), ("Check", "Line 1\nLine 2")]
    open_html = trail_html(rows, _LIGHT_COLORS, 7, False)
    closed = trail_html(rows, _LIGHT_COLORS, 7, True)
    for html in (open_html, closed):
        assert 'href="trail:7"' in html and t("chat_trail") in html and step_count in html
        assert "<probe>" not in html
    assert "&lt;probe&gt;" in open_html and "Line 1<br>Line 2" in open_html and t("chat_fold") in open_html
    assert "probe" not in closed and "Line 1" not in closed and t("chat_unfold") in closed
    assert "trail:" not in recap_html([("Measured", "8 mm\n10 mm")], _LIGHT_COLORS)


def test_checks_surface_mismatches_before_assumptions_about_probes():
    from ui.intent_report import render_intent
    from ui.strings import t
    data = dict(stage="candidate", graph_checks=True, readings=[
        dict(spec={"kind": "solids", "count": 1}, status="pass", measured={"count": 1}),
        dict(spec={"kind": "solids", "count": 1}, status="pass", measured={}),
        dict(spec={"kind": "solids", "count": 1}, status="fail", measured={"count": 2}),
    ])
    old = deepcopy(data)
    html = render_intent(data, _LIGHT_COLORS)
    labels = ["intent_candidate", "design_fail", "design_unknown", "design_pass", "intent_technical",
              "intent_graph_checks"]
    positions = [html.index(t(label)) for label in labels]
    assert positions == sorted(positions)
    assert t("intent_live") not in html and data == old


def test_repeat_preflights_group_only_matching_bounds_and_keep_each_host_event():
    from ui.turn_progress import step_rows

    p = TurnProgress()
    for value in (34, 34, 22):
        exc = FeatureError("invalid_value", "private", "b.span")
        exc.diagnostic.update(stage="preflight", conflict="span_bounds", axis="Y", requested=value, limit=20,
                              trims=[dict(source="private", node="b", before=70, after=20)])
        p.start("apply_features")
        p.finish("apply_features", Rejection(exc), "failed")
    p.request(replan=True)
    assert p.phase == "replan" and not p.updated
    saved = p.report_progress()
    assert len(saved["steps"]) == 4 and "private" not in str(saved)
    from ui.turn_progress import group_preflights
    a, b, c = group_preflights(step_rows(saved["steps"]))
    assert "求交" in a[1] and "34 mm" in a[1] and "（2 次）" in a[1]
    assert "22 mm" in b[1] and "（2 次）" not in b[1]
    assert c[0] == "换方案" and "实测" not in str([a, b, c])
