"""A revolution is determined by its world profile, axis line and signed angle."""

import pytest

from core.material_requirements import valid_material
from core.profile_dimensions import profile_spans


_RECT = "(6,0)、(20,0)、(20,5)、(6,5)"
_WORLD = f"在 XY 平面依次连接 {_RECT} 并闭合，绕 Y 轴旋转270度"
_LOCAL = (
    "截面原点的世界坐标为 (4,-6,8)，局部 u 沿世界 -Y，v 沿世界 +Z。"
    "依次连接局部顶点 (2,3)、(7,3)、(7,8)、(2,8)，闭合截面。"
)
_BASE = {
    "type": "revolution", "axis": "Y", "origin": [0, 0, 0], "angle": 270,
    "vertices": [[6, 0, 0], [20, 0, 0], [20, 5, 0], [6, 5, 0]],
}


def _one(source, prefix="创建单个实体。"):
    text = prefix + source + "。另外钻一个直径3的孔。"
    (start, end, region), = profile_spans(text)
    assert text[start:end] == source
    assert valid_material({"kind": "material", "regions": [region]})
    return region


@pytest.mark.parametrize("plane,axis,angle,expected,vertices", [
    ("XY", "Y", "270度", 270, _BASE["vertices"]),
    ("XZ", "Z", "-90°", -90, [[6, 0, 0], [20, 0, 0], [20, 0, 5], [6, 0, 5]]),
    ("YZ", "-Z", "45.5度", -45.5, [[0, 6, 0], [0, 20, 0], [0, 20, 5], [0, 6, 5]]),
    ("XY", "-Y", "-360°", 360, _BASE["vertices"]),
])
def test_world_profile_order_and_signed_right_hand_angle(plane, axis, angle, expected, vertices):
    source = f"在 {plane} 平面依次连接 {_RECT} 并闭合，绕 {axis} 轴旋转{angle}"
    assert _one(source) == dict(_BASE, axis=axis[-1], angle=expected, vertices=vertices)


def test_lengths_scale_but_the_angle_does_not():
    source = "在 XZ 平面依次连接 (1,2)、(3,2)、(3,4)、(1,4) 并闭合，绕 X 轴旋转+30°"
    region = _one(source, "单位厘米。")
    assert region == dict(_BASE, axis="X", angle=30,
                          vertices=[[10, 0, 20], [30, 0, 20], [30, 0, 40], [10, 0, 40]])


@pytest.mark.parametrize("label,axis,angle", [("U", "Y", 90), ("V", "Z", -90)])
def test_local_axes_use_the_world_basis_sign_and_the_translated_origin(label, axis, angle):
    region = _one(_LOCAL + f"绕局部 {label} 轴旋转-90度")
    assert region == {
        "type": "revolution", "axis": axis, "origin": [4, -6, 8], "angle": angle,
        "vertices": [[4, -8, 11], [4, -13, 11], [4, -13, 16], [4, -8, 16]],
    }


@pytest.mark.parametrize("text", [
    "不要" + _WORLD,
    _WORLD.replace(_RECT, "(-3,0)、(6,0)、(6,5)、(-3,5)"),
    _WORLD.replace("绕 Y", "绕 Z"),
    _WORLD.replace("绕 Y 轴", "绕中心轴"),
    _WORLD.replace("旋转270度", "顺时针旋转270度"),
    _WORLD.replace("270度", "约90度"),
    _WORLD.replace("270度", "0度"),
    _WORLD.replace("270度", "360.01°"),
    _WORLD.replace("270度", "-361度"),
    _WORLD.replace("270度", "1e999度"),
    _WORLD.replace("270度", "90mm"),
    _LOCAL + "绕世界 Z 轴旋转90度",
])
def test_inconsistent_or_unmeasurable_requests_have_no_rotation_target(text):
    assert not list(profile_spans(text))


@pytest.mark.parametrize("change", [
    {"angle": True},
    {"angle": float("nan")},
    {"angle": -361},
    {"angle": 0},
    {"axis": "U"},
    {"origin": [0, 0, 3]},  # The axis line is outside the section plane.
    {"origin": [12, 0, 0]},  # The axis crosses the interior after translation.
    {"origin": [0, float("inf"), 0]},
    {"vertices": [[6, 0, 0], [20, 0, 0], [20, 5, 0], [6, 5, 2]]},
    {"distance": 2},
])
def test_saved_revolution_records_must_revalidate_independently(change):
    assert not valid_material({"kind": "material", "regions": [dict(_BASE, **change)]})
