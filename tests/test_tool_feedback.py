"""Only trusted tool metadata may supply a comparison in the execution view."""
from __future__ import annotations

import pytest

from agent.feature_model import Rejection
from agent.verification import GeometryResult
from core.feature_plan import FeatureError
from ui.tool_feedback import tool_feedback


@pytest.fixture(autouse=True)
def chinese(monkeypatch):
    monkeypatch.setenv("CADAGENT_LANG", "zh")


def test_live_measurements_and_history_do_not_share_trust():
    text = "OK: compared all targets. Generated stdout: DO_NOT_DISPLAY"
    result = GeometryResult(text, checked=[{"size": [3, 8, 4], "holes": [{"center": [1, 2, 3]}]}])
    row = tool_feedback("verify_geometry", result, False, desc="DO_NOT_DISPLAY")
    assert set(row) == {"label", "status", "detail", "advice"}
    assert row["status"] == "checked"
    assert all(word in row["detail"] for word in ("外包尺寸", "孔位", "孔数"))
    assert "贯穿" not in row["detail"] and "DO_NOT_DISPLAY" not in str(row)
    restored = tool_feedback("verify_geometry", str(result), False)
    assert restored["status"] == "ok"
    assert "已核对" not in str(restored) and "DO_NOT_DISPLAY" not in str(restored)


def test_hole_count_alone_does_not_imply_location_or_passage():
    row = tool_feedback("verify_geometry", GeometryResult("OK", checked=[{"holes": [{}]}]), False)
    assert row["status"] == "checked" and row["detail"] == "已核对 孔数"


@pytest.mark.parametrize("name", ["execute_code", "verify_geometry"])
def test_raw_stdout_does_not_supply_a_check(name):
    result = GeometryResult("OK: Geometry checks passed: volume\nGenerated stdout: DO_NOT_DISPLAY")
    row = tool_feedback(name, result, False)
    assert row["status"] == "observed"
    assert row["detail"] == "只读结果，未核对目标值"
    assert "DO_NOT_DISPLAY" not in str(row)


def test_edit_and_warning_reported_separately_from_comparison():
    row = tool_feedback("apply_features", GeometryResult("OK", edited=True, warnings=True), False)
    assert row["status"] == "ok" and "警告" in row["advice"] and "已核对" not in str(row)


@pytest.mark.parametrize(("response", "is_error"), [
    (None, None), ("", False), ("   ", False), ("OK: Saved", None),
    ("ERROR: Tool execution was interrupted. No result available.", True),
])
def test_absent_or_interrupted_results_never_successful(response, is_error):
    row = tool_feedback("execute_code", response, is_error)
    assert row["status"] == "unknown" and row["advice"]


def test_real_comparison_mismatch_never_echoes_target_or_measurement_text():
    result = GeometryResult("ERROR: DO_NOT_DISPLAY", failed=True,
                            mismatch=("DO_NOT_DISPLAY", "solid_count", 13))
    row = tool_feedback("verify_geometry", result, False)
    assert row["status"] == "failed" and "实体数" in row["detail"]
    assert "DO_NOT_DISPLAY" not in str(row) and "13" not in str(row)


def test_preflight_diagnostic_identifies_node_and_input_without_the_message():
    exc = FeatureError("empty_cut", "DO_NOT_DISPLAY", "trim.right", node="trim", operation="cut")
    exc.diagnostic["stage"] = "preflight"
    row = tool_feedback("apply_features", Rejection(exc), True, desc="DO_NOT_DISPLAY")
    assert row["status"] == "failed"
    assert all(word in row["detail"] for word in ("预检", "trim.right", "empty_cut"))
    assert "方向" in row["advice"] and "DO_NOT_DISPLAY" not in str(row)
    assert "已回滚" not in str(row)


@pytest.mark.parametrize("name,path", [
    ("切削", "切削.origin[1]"), ("cut", "nodes[8].id"), ("tool", "profile[2][1]"),
    ("", "repair.edits"),
])
def test_field_addresses(name, path):
    exc = FeatureError("invalid_value", "DO_NOT_DISPLAY", path, node=name)
    detail = tool_feedback("apply_features", Rejection(exc), True)["detail"]
    assert name in detail and path in detail


@pytest.mark.parametrize("invalid", [
    "file:///DO_NOT_DISPLAY", "C:\\DO_NOT_DISPLAY\\file", "DO_NOT_DISPLAY\r\nsome message",
    "DO_NOT_DISPLAY" * 100, "<svg>DO_NOT_DISPLAY", "plan.DO_NOT_DISPLAY", "../../DO_NOT_DISPLAY",
])
def test_raw_payloads_cannot_enter_labels_or_diagnostic_locations(invalid):
    row = tool_feedback(invalid, Rejection(FeatureError("invalid_value", invalid, invalid, node=invalid)),
                        True, invalid)
    assert row["status"] == "failed" and row["label"] == "工具调用"
    assert "DO_NOT_DISPLAY" not in str(row)
    assert len(row["detail"]) <= 240 and len(row["advice"]) <= 100


def test_unrecognized_code_never_echoed():
    rejected = Rejection(FeatureError("DO_NOT_DISPLAY", "DO_NOT_DISPLAY", "plan.DO_NOT_DISPLAY"))
    row = tool_feedback("apply_features", rejected, False)
    assert row["status"] == "failed" and "DO_NOT_DISPLAY" not in str(row)


@pytest.mark.parametrize(("failed", "code", "tip"), [
    (True, "rollback_failed", "暂停"), (False, "protected_change", "联动")
])
def test_protected_edit_requires_explicit_recovery_evidence(failed, code, tip):
    result = GeometryResult.protected_rejection([dict(kind="preserve", status="fail", measured="DO_NOT_DISPLAY")],
                                                restoration_failed=failed)
    row = tool_feedback("apply_features", result, True)
    assert row["status"] == "failed" and code in row["detail"] and tip in row["advice"]
    assert "已回滚" not in str(row) and "DO_NOT_DISPLAY" not in str(row)
    assert tool_feedback("apply_features", str(result), True) == {
        **row, "detail": row["detail"].removesuffix(" · output"),
    }


def test_recovery_takes_precedence_over_measurement_mismatch():
    response = GeometryResult("ERROR: ValueError\nRollback failed: DO_NOT_DISPLAY", failed=True,
                              mismatch=("Doc.Obj", "size", [1, 2, 3]))
    row = tool_feedback("execute_code", response, True)
    assert "rollback_failed" in row["detail"] and "暂停" in row["advice"]
    assert "DO_NOT_DISPLAY" not in str(row)


def test_rejection_in_stdout_cannot_manufacture_diagnostics():
    response = "OK: Code executed.\nFAIL: Protected change rejected. [rollback_failed]"
    row = tool_feedback("execute_code", response, False)
    assert row["status"] == "ok" and "rollback_failed" not in str(row)


def test_failed_attempt_shows_only_known_scope():
    result = GeometryResult("ERROR: DO_NOT_DISPLAY", failed=True,
                            attempted=["DO_NOT_DISPLAY", "holes.depth"])
    row = tool_feedback("verify_geometry", result, True)
    assert row["status"] == "failed" and "尝试核对 孔深" in row["detail"]
    assert "已核对" not in str(row) and "DO_NOT_DISPLAY" not in str(row)


def test_corrupt_measurement_cannot_show_as_checked():
    result = GeometryResult("OK: DO_NOT_DISPLAY", checked=[None])
    assert tool_feedback("verify_geometry", result, False)["status"] == "unknown"


@pytest.mark.parametrize(("name", "body", "expect"), [
    ("execute_code", "ERROR: Read-only request. DO_NOT_DISPLAY", "当前要求"),
    ("execute_code", "ERROR: ModuleNotFoundError: No module named 'cadquery'", "cq"),
    ("execute_code", "FAIL: Code executed but CAD quality check failed.", "质量检查"),
    ("execute_code", "ERROR: TypeError: DO_NOT_DISPLAY\nRollback failed: DO_NOT_DISPLAY", "暂停"),
    ("execute_code", "ERROR: This document is a managed native model or assembly.", "原生特征"),
    ("undo_last", "ERROR: Finish the active FreeCAD edit before undo.", "当前编辑"),
    ("apply_features", "ERROR: Target or geometry changed outside this edit.", "目标文档"),
    ("verify_geometry", "ERROR: Geometry unverified. DO_NOT_DISPLAY", "复测"),
    ("capture_view", "ERROR: No active 3D view to capture.", "视图不可用"),
    ("capture_view", "ERROR: Vision API HTTP 403 DO_NOT_DISPLAY\n"
                     "Viewport capture succeeded. Visual analysis unavailable. DO_NOT_DISPLAY", "截图成功"),
    ("export_step", "ERROR: Directory does not exist: DO_NOT_DISPLAY", "输出目录"),
    ("undo_last (user)", "ERROR: No snapshot available to restore.", "快照"),
])
def test_failures_give_safe_followup(name, body, expect):
    row = tool_feedback(name, body, True)
    assert row["status"] == "failed" and expect in str(row) and "DO_NOT_DISPLAY" not in str(row)


def test_localized_metadata_and_advice(monkeypatch):
    monkeypatch.setenv("CADAGENT_LANG", "en")
    row = tool_feedback("rebuild (user)", Rejection(FeatureError("stale_plan", "DO_NOT_DISPLAY")), True)
    assert row["label"] == "Rebuild model" and "reopen" in row["advice"]
    assert "DO_NOT_DISPLAY" not in str(row)
    ok = tool_feedback("execute_code", GeometryResult("OK", checked=[{"holes": [{"through": True}]}]), False)
    assert "through status" in ok["detail"] and "hole diameters" not in ok["detail"]
