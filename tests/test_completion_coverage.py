"""Automatic completion requires independent coverage of the current request."""
from copy import deepcopy
import json
import math
from types import SimpleNamespace

import pytest

from agent.completion import completion_coverage, fully_scoped
from core.design_preservation import compare_preserved
from core.design_requirements import DesignRequirements, ground_requirements

_TARGET = "Doc.Body"
_BOX = "创建长方体，最小角点 (-8,2,4)，尺寸为38×12×9。"
_DIMS = "创建长36、宽14、高6的实体"


def _snapshot(width=14, radius=0, count=1):
    holes = [{"axis": "Z", "radius": radius, "center": [i * 10, 0, 0], "through": True, "depth": 6,
              "steps": [[radius, 6]]} for i in range(count)] if radius else []
    return {"bounds": {"X": [-18, 18], "Y": [-width/2, width/2], "Z": [-3, 3]},
            "solid_count": 1, "volume": 36*width*6 - len(holes)*math.pi*radius**2*6,
            "holes": holes, "hole_count": len(holes), "outer": [], "unsupported": []}


def _state(snapshot):
    return dict(target=_TARGET, identity="DocID:1", snapshot=snapshot)


def _review(text, *proposal, snapshot=None):
    targets = ground_requirements(text, json.dumps(proposal))
    rows = [dict(r, status="pass", measured="independently checked") for r in targets.rows]
    return SimpleNamespace(text=text, requirements=targets, target=_TARGET, revision=3, collecting=False,
                           inspection=False, rejected=None, conflict=False, restoration_failed=False,
                           live=_state(snapshot or _snapshot()), baseline=None, preserve=False,
                           report=dict(revision=3, target=_TARGET, rows=rows))


def _edit(text, before, after, *proposal, resize=None):
    review = _review(text, *proposal, snapshot=after)
    review.baseline, review.preserve, review.operation = _state(before), True, "modify"
    review.changes = [{k: v for k, v in r.items() if k != "source"} for r in review.requirements.rows]
    review.bore_resize = resize
    review.report["rows"].extend(compare_preserved(before, after, review.changes, bore_resize=resize))
    return review


def _uncovered(text, result):
    return [text[g["start"]:g["end"]] for g in result["uncovered"]]


@pytest.mark.parametrize("text", [_BOX, _DIMS, "新建单个实体。在 XY 平面依次连接 (1,1)、(5,1)、(1,4)，并闭合，向 +Z 拉伸3。"])
def test_independent_closed_geometry_can_finish(text):
    review = _review(text)
    assert completion_coverage(review, text) == {
        "complete": True, "reasons": [], "uncovered": [], "unconfirmed": [],
    }


@pytest.mark.parametrize("extra", [
    "另做一个实体", "加一个把手", "再加个导流肋", "列出参数", "保存文件", "给我一张效果图",
    "放在蓝色底座上", "用铝制成", "加上签名", "Also make it reflective",
])
def test_extra_deliverable_has_exact_offsets_and_no_raw_content_in_telemetry(extra):
    text = _BOX + extra + "。"
    result = completion_coverage(_review(text), text)
    assert not result["complete"] and "uncovered_text" in result["reasons"]
    gap, = _uncovered(text, result)
    assert extra.startswith(gap)  # A final "一个实体" may have its own solid-count row.
    assert extra not in json.dumps(result, ensure_ascii=False)


@pytest.mark.parametrize("extra", ["，加个把手", "，再做一个实体", "，两面抛光", "，安装定位销"])
def test_wide_proposal_quote_does_not_swallow_the_extra_instruction(extra):
    clause = "中心通孔直径6" + extra
    text = _DIMS + "，" + clause
    review = _review(text, dict(kind="bore_group", centered=True, through=True, diameter=6, source=clause))
    assert not review.requirements.incomplete
    result = completion_coverage(review, text)
    at = text.index(extra) + 1
    assert not result["complete"] and any(g["start"] <= at < g["end"] for g in result["uncovered"])
    assert [review.requirements.rows[i]["source"] for i in result["unconfirmed"]] == [clause]


def test_named_component_relationship_is_not_a_generic_passage_check():
    feature = "做一个与凸台同轴的直径4的通孔，贯穿凸台和底板"
    text = ("底板从 (-20,-15,0) 到 (20,15,6)。"
            "顶面有一个直径12的圆柱凸台，沿 Z 向上突出5，轴线在 X=3、Y=5。" + feature)
    review = _review(text, dict(kind="bore_group", source=feature, diameter=4, through=True))
    assert not review.requirements.incomplete
    result = completion_coverage(review, text)
    assert not result["complete"] and feature in _uncovered(text, result)


def test_measured_centered_hole_and_shape_differ_from_a_bare_scalar_or_inherited_goals():
    text = _DIMS + "，中心通孔直径6"
    review = _review(text, dict(kind="bore_group", centered=True, through=True, diameter=6, source="中心通孔直径6"),
                     snapshot=_snapshot(radius=3))
    assert fully_scoped(review, text)
    assert not fully_scoped(_review("创建长36的实体"), "创建长36的实体")
    rows = [dict(r, inherited=True) for r in review.requirements.rows]
    review.requirements = DesignRequirements(json.dumps(rows))
    review.report["rows"] = [dict(r, status="pass", measured="checked") for r in rows]
    assert "insufficient_scope" in completion_coverage(review, text)["reasons"]


def test_fewer_measurements_or_a_substituted_field_cannot_confirm_the_shared_phrase():
    text = "创建尺寸 36×14×6 的实体"
    review = _review(text)
    assert fully_scoped(review, text)
    review.report["rows"][0]["value"] = 9
    review.report["rows"].pop()
    assert completion_coverage(review, text)["unconfirmed"] == [0, 2]


def test_mismatched_geometry_does_not_hide_an_uncovered_instruction():
    extra = "请附上使用说明"
    review = _review(_DIMS + "。" + extra)
    review.report["rows"][0]["status"] = "fail"
    result = completion_coverage(review, review.text)
    assert not result["complete"] and 0 in result["unconfirmed"]
    assert extra in _uncovered(review.text, result)


def test_bounding_lengths_cannot_clear_unrequested_cuts_or_missing_material():
    for snapshot in (_snapshot(radius=2), dict(_snapshot(), volume=100), dict(_snapshot(), solid_count=2)):
        coverage = completion_coverage(_review(_DIMS, snapshot=snapshot), _DIMS)
        assert not coverage["complete"] and "insufficient_scope" in coverage["reasons"]


def test_wrong_identity_revision_or_status_is_not_fresh_evidence():
    review = _review(_BOX)
    assert not fully_scoped(review, _BOX + "同时展示")
    assert not fully_scoped(None, _BOX)
    for key, value in (("collecting", True), ("inspection", True), ("conflict", True),
                       ("restoration_failed", True), ("rejected", {"restored": True}),
                       ("report", None), ("live", None)):
        changed = deepcopy(review)
        setattr(changed, key, value)
        assert not fully_scoped(changed, _BOX)
    for key, value in (("target", "Doc.Other"), ("revision", 2)):
        changed = deepcopy(review)
        changed.report[key] = value
        assert not fully_scoped(changed, _BOX)
    review.report["rows"][0]["status"] = "unknown"
    assert completion_coverage(review, _BOX)["unconfirmed"] == [0]


def test_preserved_width_edit_needs_baseline_and_a_complete_measured_envelope():
    text = "只把宽改为18，其他保持不变"
    review = _edit(text, _snapshot(), _snapshot(width=18))
    assert fully_scoped(review, text)
    for mutation in ("missing", "identity", "region", "prior_pending", "proof"):
        bad = deepcopy(review)
        if mutation == "missing":
            bad.baseline = None
        elif mutation == "identity":
            bad.baseline["identity"] = "Another:7"
        elif mutation == "region":
            bad.baseline["snapshot"]["volume"] -= 2
        elif mutation == "prior_pending":
            prior = dict(kind="unknown", source="以前未确认", inherited=True)
            bad.requirements = DesignRequirements(json.dumps([prior, *bad.requirements.rows]))
            bad.report["rows"].insert(0, dict(prior, status="unknown"))
        else:
            bad.report["rows"].pop()
        assert not fully_scoped(bad, text)


@pytest.mark.parametrize("count", [1, 2])
def test_bore_edit_requires_full_material_comparison_and_unique_old_group(count):
    if count == 1:
        text = "只把通孔直径改为8毫米，孔位及其他尺寸保持不变。"
        proposal, resize = [], (0, "diameter")
    else:
        text = "只把两个通孔的直径改为8毫米，其余保持不变。"
        proposal = [dict(kind="bore_group", count=2, diameter=8, through=True, source="两个通孔的直径改为8毫米")]
        resize = None
    review = _edit(text, _snapshot(radius=3, count=count), _snapshot(radius=4, count=count),
                   *proposal, resize=resize)
    assert not fully_scoped(review, text)
    review.report["rows"].append(dict(kind="preserve", status="pass", source="孔以外的材料保持不变",
                                      measured="independently checked"))
    assert fully_scoped(review, text)
    if count == 1:
        review.bore_resize = None
    else:
        review.baseline["snapshot"] = _snapshot(radius=3, count=3)
    assert not fully_scoped(review, text)
