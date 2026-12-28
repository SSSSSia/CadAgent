"""Stock, bore specifications and entry coordinates share one unit system."""

import json

import pytest

from core.design_requirements import ground_requirements
from core.explicit_dimensions import (
    bore_positions, extract_explicit, global_length_scale, length_mm, measurements,
)


def _plan(text, **bore):
    return ground_requirements(text, json.dumps([dict(kind="bore_group", **bore)]))


@pytest.mark.parametrize("text,scale", [
    ("直径 4cm", 1), ("默认单位毫米", 1), ("单位为厘米", 10), ("用厘米创建", 10),
    ("按公分绘制", 10), ("以厘米为单位", 10), ("单位：μm", 0.001), ("单位米", 1000),
    ("单位为英寸", 25.4), ("units: inches", 25.4), ("单位cm。单位公分", 10), ("单位厘米(cm)", 10),
    ("用M6螺纹", 1), ("体积30 mm³", 1),
])
def test_defaults_require_a_declaration_not_an_isolated_suffix(text, scale):
    assert global_length_scale(text) == scale


@pytest.mark.parametrize("declaration", [
    "单位厘米，单位毫米", "单位为未知", "单位英尺", "单位cm或mm", "单位立方毫米",
    "不要用厘米", "单位mm/s", "units: yards", "单位cm³", "单位厘米（mm）", "单位厘米或英尺",
])
def test_unresolved_default_cannot_authorize_unlabelled_geometry(declaration):
    text = declaration + "。长20宽10，孔轴 X=2,Y=3"
    assert global_length_scale(text) is None
    assert not extract_explicit(text) and not list(bore_positions(text))
    assert ground_requirements(text).incomplete


def test_inline_units_are_normalized_once_and_raw_count_tokens_are_not_scaled():
    tokens = measurements("单位厘米，2个直径0.4cm深5的盲孔")
    assert [v for _, _, v, _ in tokens] == [2, 4, 5]
    assert [length_mm(v, unit, 10) for _, _, v, unit in tokens[1:]] == [4, 50]
    plan = ground_requirements("单位厘米。长2宽30mm高4，体积24，3个实体")
    assert not plan.incomplete
    assert [s["value"] for s in plan.rows] == [20, 30, 40, 24000, 3]
    assert ground_requirements("单位厘米。体积123 mm³").rows[0]["value"] == 123
    assert [s["value"] for s in extract_explicit("单位厘米，1×2×3 mm")] == [1, 2, 3]


def test_explicit_world_coordinates_endpoints_and_bounds():
    plan = ground_requirements("单位厘米。X范围[-4,5]，中心在(1,2,3)")
    assert not plan.incomplete
    assert [row["value"] for row in plan.rows] == [-40, 50, 10, 20, 30]
    pair = ground_requirements("单位厘米。沿世界Y轴，两端中心分别位于 (1,-2,3)和(1,5,3)")
    assert not pair.incomplete
    assert pair.rows[0]["points"] == [[10, -20, 30], [10, 50, 30]]
    assert extract_explicit("单位厘米。底面中心在(1,2,3)")[0]["value"] == 30


@pytest.mark.parametrize("source,expected", [
    ("孔轴位于 X=4、Y=5mm", [{"X": 40, "Y": 5}]),
    ("孔轴位于 X=4mm、Y=5", [{"X": 4, "Y": 50}]),
    ("孔轴的世界坐标为 (X=4,Y=5) mm", [{"X": 4, "Y": 5}]),
    ("孔轴 YZ 坐标为(1,2)和(-3,4)", [{"Y": 10, "Z": 20}, {"Y": -30, "Z": 40}]),
    ("孔轴 ZX 坐标为(1,2)和(-3,4)mm", [{"Z": 1, "X": 2}, {"Z": -3, "X": 4}]),
])
def test_named_positions_from_full_text_and_short_excerpt_agree(source, expected):
    text = "单位为厘米。" + source
    assert list(bore_positions(text))[0][2] == expected
    assert list(bore_positions(source, default_scale=global_length_scale(text)))[0][2] == expected


def test_blind_bore_cannot_be_accepted_ten_times_too_small():
    source = "从顶面往下钻一个直径2深3的盲孔"
    text = "单位厘米。长方体范围 (0,0,0) 到 (10,10,10)。" + source + "，孔轴位于 X=4、Y=4。"
    plan = _plan(text, source=source, diameter=20, depth=30, through=False)
    assert not plan.incomplete
    material, bore = plan.rows
    assert material["regions"][0]["high"] == [100, 100, 100]
    assert (bore["diameter"], bore["depth"]) == (20, 30)
    assert bore["entry"] == {"side": "max", "value": 100}
    assert bore["positions"] == [{"X": 40, "Y": 40}]
    wrong = _plan(text, source=source, diameter=2, depth=3, through=False)
    assert wrong.incomplete or wrong.rows == plan.rows


def test_explicit_side_face_entry_and_bore_location_use_the_same_scale():
    source = "沿 X 轴负方向钻一个直径1深2的平底盲孔"
    text = "单位厘米。长方体范围(0,0,0)到(10,10,10)。从 X=10 的端面" + source + "，孔轴位于 Y=3、Z=4。"
    plan = _plan(text, source=source, diameter=10, depth=20, axis="X", through=False)
    assert not plan.incomplete
    assert plan.rows[-1]["entry"] == {"side": "max", "value": 100}
    assert plan.rows[-1]["positions"] == [{"Y": 30, "Z": 40}]


def test_bore_quantity_is_not_a_length_even_when_numeric_literals_repeat():
    source = "沿Z轴开2个直径2的通孔"
    text = "单位厘米。" + source + "，孔轴的世界 XY 坐标分别是(2,2)和(5,5)。"
    plan = _plan(text, source=source, count=2, diameter=20, through=True, axis="Z")
    assert not plan.incomplete and plan.rows[0]["count"] == 2
    assert plan.rows[0]["positions"] == [{"X": 20, "Y": 20}, {"X": 50, "Y": 50}]
    assert _plan(text, source=source, count=20, diameter=2, through=True, axis="Z").incomplete
    source = "孔径1，孔中心坐标(4,5,6)"
    centered = _plan("单位厘米。" + source, source=source, diameter=10, center=[40, 50, 60])
    assert not centered.incomplete and centered.rows[0]["center"] == [40, 50, 60]
