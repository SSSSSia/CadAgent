"""Hole-axis positions derived solely from explicit user dimensions."""
import json
import math

import pytest

from core.design_requirements import ground_requirements
from core.pattern_dimensions import pattern_positions


ARC = (
    "环形阵列排布，首孔的世界 XY 坐标为 (34,12)，绕经过世界坐标 (10,12,-3) "
    "的 +Z 轴按右手定则转过总角度 -180°，等角度排列，首末孔均计入总数"
)
ROW = "直线阵列，第一孔世界坐标 ZY 为 (4,-3)，步进向量为 [0,5,-1]"


def _ground(layout, axis="Z", extra="", unknown=None):
    quote = f"沿 {axis} 方向钻 4 个直径 6 的通孔"
    reply = [dict(kind="bore_group", count=4, diameter=6, through=True, axis=axis, source=quote)]
    if unknown:
        reply.append(dict(kind="unknown", source=unknown))
    return ground_requirements(quote + "。" + extra + layout + "。", json.dumps(reply))


def test_layout_is_only_bound_to_a_single_adjacent_group_with_explicit_count_and_axis():
    row, = _ground(ROW, "X").rows
    assert row["positions"] == [dict(Y=-3 + 5*i, Z=4-i) for i in range(4)]
    assert _ground(ROW, "Z").incomplete
    assert _ground(ROW, "X", "另一组孔。").incomplete
    assert _ground(ARC, "Z", "不要使用").incomplete
    assert _ground(ARC.replace(" +Z", " +X")).incomplete
    assert _ground(ARC.replace("首末孔均计入总数", "起点不包含")).incomplete
    assert _ground(ARC.replace(" -180°", " -180°，深度4")).incomplete
    assert _ground("做成线性阵列").incomplete
    assert _ground("环形阵列，间距待定").incomplete
    assert _ground(ARC, "Z", unknown="首孔的世界 XY 坐标为 (34,12)").rows[0]["positions"][-1] == {"X": -14, "Y": 12}
    assert not _ground(ARC, "Z", unknown="首孔的世界 XY 坐标为 (34,12)").incomplete
    assert _ground(ARC + "。公差1", "Z", unknown="公差1").incomplete


def test_model_cannot_invent_station_positions_or_override_the_signed_sweep():
    first = "沿 Z 方向钻 4 个直径 6 的通孔"
    proposal = dict(kind="bore_group", source=first, axis="Z", count=4, diameter=6, through=True)
    forged = dict(proposal, positions=[dict(X=i, Y=i) for i in range(4)])
    text = first + "。用" + ARC
    assert ground_requirements(text, json.dumps([forged])).incomplete
    group, = ground_requirements(text, json.dumps([forged, proposal])).rows
    assert group["positions"][1]["Y"] < 12


def test_negative_half_arc_source_and_positions():
    prefix = (
        "单位为毫米。创建一块长方体板，整体尺寸按 X、Y、Z 为 84×76×12，"
        "整体中心为 (14,9,-3)。沿 Z 方向钻 4 个直径 8 的通孔。用"
    )
    text = prefix + ARC + "。"
    start, end, points = pattern_positions(text, "Z", 4)
    assert start == len(prefix) and text[start:end] == ARC
    low_y = 12 - 12 * math.sqrt(3)
    for point, pair in zip(points, [(34, 12), (22, low_y), (-2, low_y), (-14, 12)]):
        assert point == pytest.approx(dict(zip("XY", pair)))
    assert len(points) == 4


@pytest.mark.parametrize("direction,angle,z", [("+", "+90", 8), ("−", "+90", -4), ("负", "−90", 8)])
def test_signed_x_rotation_world_units(direction, angle, z):
    text = (
        "单位为厘米。使用圆周阵列，第一实例的全局坐标为 (4,1,2mm)，"
        f"绕过世界点 (6,4,2)mm 的 {direction}X 轴，按右手法则旋转总角度 {angle} 度，"
        "均匀分布，包含两端。"
    )
    assert pattern_positions(text, "x", 2)[2] == [{"Y": 10, "Z": 2}, {"Y": 4, "Z": z}]


def test_full_circle_about_y_no_duplicate_end():
    text = (
        "极轴阵列，首个孔世界XZ坐标（1，0）cm，绕世界原点的+Y轴依右手规则"
        "总转角为360°，均布，不重复首孔"
    )
    assert pattern_positions(text, "Y", 4)[2] == [
        {"X": 10, "Z": 0}, {"X": 0, "Z": -10}, {"X": -10, "Z": 0}, {"X": 0, "Z": 10},
    ]
    assert pattern_positions(text.replace("不重复首孔", "包含两端"), "Y", 4) is None
    assert pattern_positions(text.replace("，不重复首孔", ""), "Y", 4) is not None


def test_linear_with_reordered_coordinates_and_signed_step():
    start, end, points = pattern_positions(ROW, "X", 3)
    assert ROW[start:end] == ROW
    assert points == [{"Y": -3, "Z": 4}, {"Y": 2, "Z": 3}, {"Y": 7, "Z": 2}]


def test_explicit_pair_step_per_component_units():
    text = "单位为毫米。采用线性阵列：首孔的世界坐标为 X=-2cm、Z=500μm，步长矢量ZX=(3,-1.5)mm。"
    assert pattern_positions(text, "Y", 2)[2] == [{"X": -20, "Z": .5}, {"X": -21.5, "Z": 3.5}]


@pytest.mark.parametrize("old,new", [
    ("世界 XY", "XY"), ("世界 XY", "局部 XY"), ("XY", "XX"), ("XY", "ZX"),
    ("XY", ""), ("(34,12)", "(10,12)"), ("(34,12)", "(34,12]"),
    ("(34,12)", "(1e999,12)"), ("-3)", "-1e400)"), ("绕经过世界坐标", "绕经过坐标"),
    ("+Z", "Z"), ("+Z", "-Y"), ("右手", "左手"), ("按右手定则", ""),
    ("总角度", "每步角度"), ("-180°", "0°"), ("-180°", "-180"),
    ("-180°", "约180°"), ("-180°", "361°"), ("-180°", "1e999°"),
    ("，等角度排列", ""), ("，首末孔均计入总数", ""), ("均计入总数", "不计入总数"),
])
def test_reject_unbound_or_invalid_rotation(old, new):
    assert pattern_positions(ARC.replace(old, new), "Z", 4) is None


@pytest.mark.parametrize("text", [
    "请不要用" + ROW, "非线性阵列，第一孔世界坐标 ZY 为 (4,-3)，步进向量为 [0,5,-1]",
    ROW + "。" + ROW, ROW + "，另一个方向也排布", "单位是毫米。单位是英寸。" + ROW,
    ROW + "。步进向量为(0,5,1)。", "首孔世界坐标为(2,3,4)。" + ROW,
    ROW.replace("步进向量", "位移向量"),
    ROW.replace("步进向量", "终点坐标"), ROW.replace("[0,5,-1]", "5毫米"),
    ROW.replace("[0,5,-1]", "[0,0,0]"), ROW.replace("[0,5,-1]", "[1,5,-1]"),
    ROW.replace("[0,5,-1]", "(5,-1)"), ROW.replace("[0,5,-1]", "ZY(0,1e999)"),
    ROW.replace("ZY", "XYZ"), ROW.replace("ZY", "YY"), ROW.replace("ZY", "ZY或YZ"),
    "线性阵列从首孔开始向 X 递减、Y 递增的方向等步长排布，孔径设为可修改的参数。",
])
def test_reject_ambiguous_pattern_or_invalid_pitch(text):
    assert pattern_positions(text, "X", 3) is None


@pytest.mark.parametrize("axis,count", [
    ("X", True), ("X", 2.0), ("X", 1), ("X", 65), ("Z", 3), ("XY", 3), (None, 3),
])
def test_invalid_binding(axis, count):
    assert pattern_positions(ROW, axis, count) is None
