"""Local shape descriptions never need FreeCAD, user settings or a provider."""
from __future__ import annotations

import pytest

from core.region_dimensions import region_spans


def _quoted(text):
    spans = list(region_spans(text))
    last = 0
    for start, end, _ in spans:
        assert last <= start < end <= len(text)
        last = end
    return [(text[a:b], region) for a, b, region in spans]


def _regions(text):
    return [region for _, region in _quoted(text)]


def _box(low, high):
    return dict(type="box", low=low, high=high)


def test_offset_block_and_recess_do_not_claim_following_instructions():
    body = "长方体，最小角点 (-32,11,-17)，沿 XYZ 正方向的尺寸为54×40×18"
    recess = "顶面向下切一个深7的矩形盲槽，世界坐标 X 从 -27 到 -9，Y 从 23 到 37"
    text = f"按毫米创建一个{body}。{recess}，另开直径4的孔。"
    assert _quoted(text) == [
        (body, _box([-32, 11, -17], [22, 51, 1])),
        (recess, dict(type="pocket", axis="Z", side="max", ranges={"X": [-27, -9], "Y": [23, 37]}, depth=7)),
    ]


def test_each_pair_of_corners_is_separate_from_neighboring_hole_and_solid_count():
    first = "水平板从 (4,-17,6) 到 (45,3,11)"
    second = "立板，范围为 (4,-17,11) 到 (11,3,36)"
    text = f"做一个单个实体，单位毫米。{first}。在左端加{second}。沿 Y 轴钻直径4的通孔，孔轴位于 X=7.5、Z=29。"
    assert _quoted(text) == [
        (first, _box([4, -17, 6], [45, 3, 11])),
        (second, _box([4, -17, 11], [11, 3, 36])),
    ]


def test_end_face_cylinder_keeps_its_own_diameter_and_coordinates():
    first = "底板沿 X、Y、Z 分别为 72、46、8，底面中心在原点"
    second = "顶面上有一个直径 22 的圆柱凸台，沿 Z 向上突出 14，轴线在 X=14、Y=3"
    text = f"单位为毫米。{first}。{second}。做一个与凸台同轴的直径 8 的通孔，贯穿凸台和底板，整体为单个实体。"
    assert _quoted(text) == [
        (first, _box([-36, -23, 0], [36, 23, 8])),
        (second, dict(type="boss", axis="Z", side="max", position={"X": 14, "Y": 3}, diameter=22, height=14)),
    ]


@pytest.mark.parametrize("text,low,high", [
    ("矩形板的两个对角点分别为（+1,−2,3）与（-1,2,-3）cm", [-10, -20, -30], [10, 20, 30]),
    ("长方体最小角点为(-2.5,-3,0)cm，最大角点为(10,20,30)mm", [-25, -30, 0], [10, 20, 30]),
    ("长方体从[-.1m,-2cm,-3mm]到[1,2,3]cm", [-100, -20, -3], [10, 20, 30]),
    ("矩形块，最小角点坐标为(-4,0,1)，尺寸为8x4x1cm", [-4, 0, 1], [76, 40, 11]),
    ("单位为厘米。底板沿 Z、Y、X 的尺寸依次为 1、3、5，底面中心在原点", [-25, -15, 0], [25, 15, 10]),
    ("矩形板沿 YZX 正方向尺寸为 3、4、5cm，X 负端面中心在(0,0,0)", [0, -15, -20], [50, 15, 20]),
    ("用毫米建一个长方体，顶面中心位于(0,-2,3)，尺寸 6*8*12", [-3, -6, -9], [3, 2, 3]),
    ("方块尺寸为 6×8×10，+Y面中心在世界原点", [-3, -8, -5], [3, 0, 5]),
    ("长方体的最小角点在全局原点，沿 y/x/z 的尺寸为 8、6、10", [0, 0, 0], [6, 8, 10]),
    ("单位：微米。长方体从(0,0,0)到(3000,5mm,2e4)", [0, 0, 0], [3, 5, 20]),
])
def test_world_axes_and_units(text, low, high):
    assert _regions(text) == [_box(low, high)]


def test_long_whitespace_and_newlines_preserve_exact_offsets():
    gap = " \t　" * 100
    first = f"长方体最小角点(0,0,0){gap}尺寸为10×20×30"
    second = "底面向上切深2的矩形槽，X从1至2，Y从3至4"
    text = f"{gap}创建一个{first}\n{gap}{second}。"
    assert [source for source, _ in _quoted(text)] == [first, second]
    assert _regions(f"底板尺寸{gap}未知") == []


_BASE = "长方体从(-20,-30,-40)到(20,30,40)。"


@pytest.mark.parametrize("face,axis,side,ranges", [
    ("X 正端面沿 -X 开一个深2的矩形凹槽，Z从-4至9，Y范围[-10,1]", "X", "max", {"Z": [-4, 9], "Y": [-10, 1]}),
    ("-Y面向内挖矩形槽，深度为 .2 cm，X=[-10,10]，Z 从 -5 到 6", "Y", "min", {"X": [-10, 10], "Z": [-5, 6]}),
    ("底面向上切深2的矩形盲槽，X从-1到1cm，Y从-2至2cm", "Z", "min", {"X": [-10, 10], "Y": [-20, 20]}),
])
def test_signed_face_and_intervals(face, axis, side, ranges):
    _, region = _regions(_BASE + face)
    assert region == dict(type="pocket", axis=axis, side=side, ranges=ranges, depth=2)


@pytest.mark.parametrize("face,axis,side,position", [
    ("-Y侧面加圆柱凸台，直径6，沿 Y 负方向伸出5，轴心位于Z=0、X=-3", "Y", "min", {"Z": 0, "X": -3}),
    ("+X面向外有直径.6cm的圆柱形凸台，高度为5，轴线在Y=-.3，Z=1cm", "X", "max", {"Y": -3, "Z": 10}),
    ("底面向下添加直径6的圆柱凸台，高0.5cm，圆心X=+1、Y=-.4", "Z", "min", {"X": 1, "Y": -0.4}),
])
def test_signed_boss_and_transverse_axes(face, axis, side, position):
    _, region = _regions(_BASE + face)
    assert region == dict(type="boss", axis=axis, side=side, position=position, diameter=6, height=5)


@pytest.mark.parametrize("axis", list("XYZ"))
@pytest.mark.parametrize("normal,side,inward", [("+", "max", "-"), ("-", "min", "+")])
def test_inward_cuts_and_outward_bosses_on_all_six_faces(axis, normal, side, inward):
    a, b = "XYZ".replace(axis, "")
    face = f"{normal}{axis}面"
    cut = f"{face}沿{inward}{axis}切深1的矩形凹槽，{a}从-3到4，{b}从2到6"
    boss = f"{face}添加直径2的圆柱凸台，沿{normal}{axis}突出3，轴线在{a}=5、{b}=2"
    assert _regions(_BASE + cut)[1] == dict(
        type="pocket", axis=axis, side=side, ranges={a: [-3, 4], b: [2, 6]}, depth=1,
    )
    assert _regions(_BASE + boss)[1] == dict(
        type="boss", axis=axis, side=side, position={a: 5, b: 2}, diameter=2, height=3,
    )


@pytest.mark.parametrize("text", [
    "不要长方体从(0,0,0)到(1,2,3)", "局部坐标，长方体从(0,0,0)到(1,2,3)",
    "圆板尺寸为10×20×30，底面中心在原点", "孔轴从(0,0,0)到(1,2,3)",
    "切除长方体从(0,0,0)到(1,2,3)", "最小角点(-1,2,3)，直径10，深12",
    "底板尺寸为10×20×30", "底板尺寸为10×20×30，底面在原点",
    "底板沿 X、X、Z 分别为 10、20、30，底面中心在原点",
    "长方体最小角点(0,0,0)，尺寸为0×1×2", "长方体最小角点(0,0,0)，尺寸为-3×1×2",
    "底板最小角点(0,0,0)，尺寸为 2×3×1e500", "底板最小角点(0,0,0)，尺寸为 2×3×4 cm³",
    "长方体从(1,2,3)到(2,1,4)", "长方体从(1,2,3)到(2,2,4)", "长方体从(1,2,3)到(2,3,4] cm",
    "长方体从(0,0,0)到(1,2,3)或(1,3,5)", "长方体从(0,0,0)到(1,2,3) ±0.2",
    "单位为英尺。长方体从(0,0,0)到(1,2,3)", "单位cm。单位mm。长方体从(0,0,0)到(1,2,3)",
])
def test_no_implicit_or_ambiguous_stock(text):
    assert not _regions(text)


@pytest.mark.parametrize("face", [
    "顶面向上切深2的矩形盲槽，X从-10至10，Y从0到4",
    "+X面向下切深2的矩形盲槽，Z从-10至10，Y从0到4",
    "底面切深80的矩形盲槽，X从-10至10，Y从0到4",
    "顶面切深2的矩形盲槽，X从-10至10，Y从0到34",
    "顶面切深2的矩形盲槽，X从-10至10，X从0到4",
    "顶面切深2的矩形盲槽，X从-10至10，Z从0到4",
    "顶面切深2的矩形盲槽，X从-10至10，Y从0到4，Z从1到8",
    "顶面切深2的矩形盲槽，X从10至-10，Y从0到4",
    "顶面切深2的槽，X从-10至10，Y从0到4",
    "顶面切深2的矩形盲槽，局部坐标X从-10至10，Y从0到4",
    "顶面有直径6的圆柱凸台，沿Z向下突出5，轴线在X=2、Y=4",
    "顶面有直径6的圆柱凸台，沿X正向突出5，轴线在X=2、Y=4",
    "顶面有直径6的圆柱凸台，突出5，轴线在X=19、Y=4",
    "顶面有直径6的圆柱凸台，突出5，轴线在X=1、Y=4，Z=3",
    "顶面有直径6的圆柱凸台，突出5，轴线在X=1、X=4",
    "顶面有两个直径6的圆柱凸台，高度5，轴线在X=1、Y=4",
    "顶面有直径6的圆柱凸台，高度5", "顶面有直径6的圆柱凸台，轴线在X=1、Y=4",
])
def test_face_operations_must_fit_and_have_no_conflicting_or_inferred_dimensions(face):
    assert _regions(_BASE + face) == _regions(_BASE)


@pytest.mark.parametrize("feature", [
    "顶面有直径6的圆柱凸台，高度5，轴线在X=1、Y=4。",
    "顶面切深2的矩形盲槽，X从-10到10，Y从0到4。",
])
def test_attachment_requires_one_preceding_unambiguous_body(feature):
    assert not _regions(feature)
    assert _regions(feature + _BASE) == _regions(_BASE)
    assert _regions(_BASE + _BASE + feature) == _regions(_BASE + _BASE)
    assert _regions(_BASE + "底板尺寸为10×20×30。" + feature) == _regions(_BASE)
