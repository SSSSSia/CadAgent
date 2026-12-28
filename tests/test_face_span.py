"""Directed face spans use world coordinates and explicit signed directions."""

import pytest

from core.face_span import face_spans


@pytest.mark.parametrize("source,axis,point,distance,circular", [
    ("起始端面圆心为 (-5,16,7)，沿世界 X 负方向延伸32", "X", [-5, 16, 7], -32, True),
    ("底面中心在 (-20,-6,2)，向 Z 正方向延伸28", "Z", [-20, -6, 2], 28, False),
    ("顶面中心点为（1，2，3）cm，向负 Z 方向挤出2.5厘米", "Z", [10, 20, 30], -25, False),
    ("起始面的中心为 [4mm, -2cm, 0]，沿全局 +Y 轴拉伸 0.02 m", "Y", [4, -20, 0], 20, False),
    ("端面圆心的世界坐标是(1,2,3)，沿 −Y 轴方向延伸 1 inch", "Y", [1, 2, 3], -25.4, True),
    ("起始端面中心为 (0,0,0) 沿 X 轴正向拉伸长度为 7 mm", "X", [0, 0, 0], 7, False),
    ("起始端面中心位于世界坐标(1,2,3)，沿全局坐标系 Z 负向拉伸 6", "Z", [1, 2, 3], -6, False),
    ("start face center at (2, 5, -4), extend along positive X by 3 cm", "X", [2, 5, -4], 30, False),
    ("top face centre at [1,0,9], extend along the negative Z axis by 2 mm", "Z", [1, 0, 9], -2, False),
])
def test_directed_span_preserves_exact_source_and_units(source, axis, point, distance, circular):
    text = "单位为毫米。创建零件，" + source + "。"
    (start, end, spec), = face_spans(text)
    assert text[start:end] == source
    assert spec == dict(kind="face_span", axis=axis, point=point, distance=distance, circular=circular)


def test_global_length_unit_and_explicit_overrides():
    text = "单位为厘米。起始端面中心在(1,-3,4mm)，沿 -X 轴延伸 2"
    (_, _, spec), = face_spans(text)
    assert spec["point"] == [10, -30, 4] and spec["distance"] == -20
    assert not list(face_spans(text + "，单位米"))
    assert not list(face_spans(text.replace("厘米", "未知")))


@pytest.mark.parametrize("text", [
    "底面中心在 (1,2,3)，向 X 正方向延伸 4",
    "底面中心在 (1,2,3)，向 Z 负方向延伸 4",
    "顶面中心在 (1,2,3)，向 Z 正方向延伸 4",
    "顶面中心在 (1,2,3)，向 Y 负方向延伸 4",
    "起始端面中心(1,2,3)，沿 Y 轴延伸 4",
    "起始端面中心(1,2,3)，沿 -Y 正方向延伸 4",
    "起始端面中心(1,2,3)，沿 +Y 轴延伸 -4",
    "起始端面中心(1,2,3)，沿 -Y 轴延伸 0",
    "起始端面中心(1,2,3)，沿 -Y 轴旋转 4",
    "起始端面中心(1,2,3)，沿 +Y 轴移动 4",
    "起始端面中心(1,2,3)，沿 +Y 轴延伸 4±0.5",
    "起始端面中心(1,2,3)，沿 +Y 轴延伸 4 到 8",
    "起始端面中心(1,2,3)，沿 +Y 轴延伸 4，或沿 +X 轴延伸 4",
    "起始端面中心(1,2,3)，沿 +Y 轴延伸 4，起始端面中心(4,5,6)，沿 +X 轴延伸 6",
    "起始端面中心(1,2,3)，沿 +Y 轴延伸 4，再平移 3",
    "别把底面中心设在原点，底面中心在 (1,2,3)，向 Z 正方向延伸 4",
    "起始端面中心(1,2,3)，沿 +Y 轴延伸 4 mm²",
    "起始端面中心(1,2,3)，沿 +Y 轴延伸 4 cm³",
    "起始端面中心(1,2,3)，沿 +Y 轴延伸 1e999",
    "起始端面中心(1,2,3]，沿 +Y 轴延伸 4",
    "起始端面中心(1,2)，沿 +Y 轴延伸 4",
    "整体中心(1,2,3)，沿 +Y 轴延伸 4",
    "末端面中心(1,2,3)，沿 +Y 轴延伸 4",
    "局部起始端面中心在 (1,2,3)，向 Z 正方向延伸 4",
    "凸台的底面中心在 (1,2,3)，向 Z 正方向延伸 4",
    "孔的起始端面中心在 (1,2,3)，向 Z 正方向延伸 4",
    "不要起始端面中心在 (1,2,3)，向 Z 正方向延伸 4",
    "约起始端面中心在 (1,2,3)，向 Z 正方向延伸 4",
])
def test_ambiguous_local_or_conflicting_phrases_are_not_measured(text):
    assert list(face_spans(text)) == []
