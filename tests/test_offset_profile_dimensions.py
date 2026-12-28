"""A translated sketch plane is not the world principal plane at zero."""
import pytest

from core.design_requirements import ground_requirements
from core.profile_dimensions import profile_spans


_SOURCE = (
    "以世界坐标 (5,-8,2) 为原点，在 YZ 平面创建闭合轮廓，"
    "局部顶点依次为 (1,2)、(17,2)、(17,7)、(9,7)、(9,15)、(1,15)。沿世界 X 负方向拉伸 12"
)


def test_one_complete_material_constraint_includes_world_origin_and_ordered_local_vertices():
    text = "单位毫米。" + _SOURCE + "。"
    expected = dict(type="prism", axis="X", distance=-12, vertices=[
        [5, -7, 4], [5, 9, 4], [5, 9, 9], [5, 1, 9], [5, 1, 17], [5, -7, 17],
    ])
    assert ground_requirements(text).rows == [dict(kind="material", source=_SOURCE, regions=[expected])]
    (start, end, body), = profile_spans(text + "另开直径 3 的通孔。")
    assert text[start:end] == _SOURCE and body == expected


@pytest.mark.parametrize("plane, axis, vertices", [
    ("XY", "Z", [[10, -20, 30], [14, -20, 30], [10, -17, 30]]),
    ("ZX", "Y", [[10, -20, 30], [10, -20, 34], [13, -20, 30]]),
    ("ZY", "X", [[10, -20, 30], [10, -20, 34], [10, -17, 30]]),
])
def test_order_and_units_are_independent_of_positive_normal(plane, axis, vertices):
    source = (f"取全局坐标(1,-2,3)作为草图原点。在平行于世界{plane}平面上绘制封闭多边形。"
              f"局部顶点按顺序为(0,0)、(4,0)、(0,3)mm，向+{axis}挤出0.5")
    text = "单位厘米。" + source
    (start, end, body), = profile_spans(text)
    assert text[start:end] == source
    assert body == dict(type="prism", axis=axis, distance=5, vertices=vertices)


def test_explicit_end_closure_and_signed_normal_preserve_frame_direction():
    text = ("将世界坐标(-4,8,9)设为原点，在XZ平面上依次连接局部顶点(0,0)、(5,0)、(0,6)并闭合，"
            "以-Y为正法向，按有符号距离-7拉伸")
    (_, _, region), = profile_spans(text)
    assert region == dict(type="prism", axis="Y", distance=7,
                          vertices=[[-4, 8, 9], [1, 8, 9], [-4, 8, 15]])
    assert not list(profile_spans(text.replace("-Y", "+Y")))


@pytest.mark.parametrize("old,new", [
    ("以世界坐标", "以局部坐标"), ("以世界坐标", "不要以世界坐标"),
    ("以世界坐标", "以世界坐标(0,0,0)为原点，以世界坐标"),
    ("(5,-8,2)", "(5,-8)"), ("(5,-8,2)", "(5,-8,2]"),
    ("YZ", "ZZ"), ("YZ", "世界 YZ"), ("YZ", "XY"),
    ("局部顶点", "世界顶点"), ("局部顶点", "顶点"),
    ("闭合轮廓", "开口轮廓"), ("闭合轮廓", "闭合样条曲线"),
    ("顶点依次为", "顶点大概为"), ("(17,7)", "(17,7,4)"),
    ("X 负方向", "X 方向"), ("X 负方向", "+X 负方向"),
    ("拉伸 12", "拉伸 -12"), ("拉伸 12", "拉伸 12，方向改为 +X"),
    ("拉伸 12", "拉伸 12。沿世界 +X 拉伸 4"),
    ("拉伸 12", "拉伸 12，即向世界 +X 延伸"),
])
def test_invalid_or_conflicting_origin_plane_order_or_direction_stays_unknown(old, new):
    text = _SOURCE.replace(old, new)
    assert not list(profile_spans(text))
    assert any(r["kind"] == "unknown" for r in ground_requirements(text).rows)


def test_an_inconsistent_local_header_cannot_fall_back_to_an_absolute_world_profile():
    text = ("以世界坐标(6,8,10)为原点。在XY平面依次连接世界顶点(0,0)、(3,0)、(0,5)并闭合，"
            "向+Z拉伸7")
    assert not list(profile_spans(text))
