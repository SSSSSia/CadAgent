"""Single-property requests, live scope and rejection metadata."""
import json

import pytest

from agent.design_review import DesignReview
from agent.design_state import merge_targets
from agent.verification import GeometryResult
from core.bore_edit import single_bore_edit
from core.design_requirements import classify_revision, ground_requirements
from scripts import benchmark_cad


@pytest.mark.parametrize("text, expected", [
    ("仅将孔径改为0.7cm，孔位和深度不变", {"diameter": 7}),
    ("请只把通孔直径调到 3.5 mm。", {"diameter": 3.5, "through": True}),
    ("盲孔深度调整为1.25厘米，其他尺寸保持不变", {"depth": 12.5, "through": False}),
    ("只把盲孔深度改为15毫米，孔径、孔位、圆柱及其他尺寸保持不变。", {"depth": 15, "through": False}),
    ("只将孔深设为4，位置保持不变", {"depth": 4}),
])
def test_complete_edit_requires_no_model_interpretation(text, expected):
    proposal = json.dumps([dict(kind="unknown", source=text), dict(kind="bore_group", depth=99, source=text)])
    request = ground_requirements(text)
    assert classify_revision(text) == "preserve"
    assert request == ground_requirements(text, proposal)
    row, = request.rows
    assert row.pop("source") in text
    assert row == {"kind": "bore_group", **expected}


@pytest.mark.parametrize("text", [
    "只把孔深改为3.5毫米，再平移一下", "不把孔径改为8，其他不变",
    "只把通孔深度改为5", "仅把孔径改为5±0.1", "只把盲孔深度改为0", "只把盲孔深度改为-5",
    "把深度改为2", "孔径改为6", "只把孔深改为4，孔深不变", "只把孔径改为8，直径保持不变",
    "只把盲孔深度改为4，原来3个孔不变", "只把孔径改为8，未识别约束不变",
    "只把右侧孔径改为8", "只把孔径改为8，中心通孔保持不变", "只把孔径改为8cm³",
    "只把第一个孔深改为6，其他不变", "只把孔径改为8，孔位改为9",
])
def test_local_edit_does_not_ignore_other_instructions_or_conflicts(text):
    assert single_bore_edit(text) is None


@pytest.mark.parametrize("holes", [[], [True], [False, False], [False, False, True]])
def test_missing_or_ambiguous_original_bore_stays_unresolved(holes):
    live = dict(identity="doc:1", target="Doc.Body",
                snapshot={"holes": [{"through": value} for value in holes]})
    review = DesignReview("只把盲孔直径改为8，其他不变", None, capture=lambda *_: live)
    assert review.guarded and review.requirements.incomplete and review.bore_resize is None


def test_an_unrelated_saved_group_cannot_supply_the_diameter_of_a_different_bore():
    text = "只把盲孔深度改为8，其他不变"
    old = [dict(kind="bore_group", through=True, diameter=6, source="直径6通孔")]
    rows = merge_targets(old, ground_requirements(text).rows, text).rows
    assert rows[0] == old[0]
    assert not rows[1]["through"] and "diameter" not in rows[1] and rows[1]["depth"] == 8


@pytest.mark.parametrize("kind, status, restore_failed, expected", [
    ("preserve", "fail", False, "protected_change"),
    ("bore_group", "fail", False, "protected_target_mismatch"),
    ("unknown", "unknown", False, "unresolved_requirement"),
    ("bore_group", "unknown", False, "measurement_unavailable"),
    ("preserve", "unknown", False, "preservation_unknown"),
    ("preserve", "fail", True, "rollback_failed"),
])
def test_rejection_category_is_bounded_and_does_not_depend_on_display_text(kind, status, restore_failed, expected):
    result = GeometryResult.protected_rejection(
        [dict(kind=kind, status=status, measured="untrusted [other] details")], restore_failed)
    assert result.startswith("FAIL: Protected") and not result.edited
    assert benchmark_cad._diagnostic(result) == {"code": expected, "operation": ""}
    assert benchmark_cad._rejection(result) == expected
