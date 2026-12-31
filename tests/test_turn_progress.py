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
