"""Ground straight prism regions without consulting a generated plan or shape."""

import pytest

from core.profile_dimensions import profile_spans


def _one(text, quote=None):
    (start, end, region), = profile_spans(text)
    assert text[start:end] == (quote or text)
    return region


def test_world_prism_quote_stops_before_the_next_feature():
    source = (
        "在世界 X=-4 的平面上，按世界 (Y,Z) 坐标依次连接 "
        "(2,-5)、(8,-5)、(8,3)、(6,9)、(2,9) 并闭合，向 +X 拉伸19"
    )
    body = _one("单位毫米。" + source + "。从 X=15 的端面沿 X 负方向钻孔深5。", source)
    assert body == {
        "type": "prism", "axis": "X", "distance": 19,
        "vertices": [[-4, 2, -5], [-4, 8, -5], [-4, 8, 3], [-4, 6, 9], [-4, 2, 9]],
    }


def test_offset_local_frame_and_signed_normal_include_the_whole_definition():
    source = (
        "截面原点的世界坐标为 (3,-7,5)，局部 u 沿世界 +X，v 沿世界 +Z。"
        "依次连接局部顶点 (0,0)、(12,0)、(12,4)、(8,4)、(8,7)、(0,7)，闭合截面。"
        "以世界 -Y 为正法向，按有符号距离 -11 拉伸，即向世界 +Y 延伸"
    )
    body = _one("用毫米创建单个实体。" + source + "。", source)
    assert body == {
        "type": "prism", "axis": "Y", "distance": 11,
        "vertices": [[3, -7, 5], [15, -7, 5], [15, -7, 9], [11, -7, 9], [11, -7, 12], [3, -7, 12]],
    }


@pytest.mark.parametrize("axis,labels,expected", [
    ("X", "ZY", [[-2, 1, 4], [-2, 5, 4], [-2, 1, 6]]),
    ("Y", "(X,Z)", [[4, -2, 1], [4, -2, 5], [6, -2, 1]]),
    ("Z", "（Y，X）", [[1, 4, -2], [5, 4, -2], [1, 6, -2]]),
])
@pytest.mark.parametrize("sign,signed", [("+", 25), ("负", -25)])
def test_world_axis_permutations_keep_input_winding_and_remove_repeated_start(axis, labels, expected, sign, signed):
    source = (f"在全局 {axis}=-0.2cm 平面上，按{labels}坐标，按顺序连接顶点"
              f"[4,1] → [4,5] → [6,1] → [4,1]，沿{sign}{axis}轴方向挤出2.5厘米")
    body = _one(source)
    assert body == dict(type="prism", vertices=expected, axis=axis, distance=signed)


@pytest.mark.parametrize("u,v,extrusion,axis,distance,last", [
    ("+Y", "−Z", "向 X 正方向拉伸7", "X", 7, [7, 1, -1]),
    ("+Z", "-X", "向 -Y 挤出7", "Y", -7, [4, 1, 2]),
    ("-X", "-Y", "以 +Z 为正法向，按有符号距离 -7 拉伸", "Z", -7, [7, -2, 2]),
    ("-Z", "+Y", "以 +X 为正法向，按带符号长度 7 挤出", "X", 7, [7, 4, 2]),
])
def test_uv_mapping_uses_labels_instead_of_declaration_order(u, v, extrusion, axis, distance, last):
    source = (f"局部原点为(7,1,2)，v轴沿世界{v}，u轴沿世界{u}。"
              f"依次连接局部顶点(0,0)、(4,0)、(0,3)并闭合。{extrusion}")
    body = _one(source)
    assert body["axis"] == axis and body["distance"] == distance
    assert body["vertices"][0] == [7, 1, 2] and body["vertices"][-1] == last


def test_units_apply_to_origin_vertices_and_extrusion_with_explicit_overrides():
    source = ("工作平面原点在世界坐标(1,2,-5mm)，u沿+X，v沿+Y。"
              "依次连接顶点(0,0)、(4,0)、(0,3)mm 并闭合，沿-Z拉伸2")
    body = _one("单位为厘米。" + source, source)
    assert body == dict(type="prism", vertices=[[10, 20, -5], [14, 20, -5], [10, 23, -5]],
                        axis="Z", distance=-20)
    assert not list(profile_spans("单位为厘米，单位为英寸。" + source))


_WORLD = "在世界 Z=5 的平面上，按世界 (X,Y) 坐标依次连接 (0,0)、(6,0)、(0,5) 并闭合，向 +Z 拉伸4"
_LOCAL = "截面原点为(1,2,3)，局部 u 沿 +Y，v 沿 +Z。依次连接局部顶点(0,0)、(3,0)、(0,1)并闭合。"


def test_independent_profiles_are_returned_in_source_order_without_other_operations():
    second = _LOCAL + "沿世界 -X 挤出8"
    text = "第一个轮廓。" + _WORLD + "，再开孔。第二个轮廓。" + second + "。"
    spans = list(profile_spans(text))
    assert [text[start:end] for start, end, _ in spans] == [_WORLD, second]
    assert [(region["axis"], region["distance"]) for _, _, region in spans] == [("Z", 4), ("X", -8)]


@pytest.mark.parametrize("old,new", [
    ("(X,Y)", "(X,X)"), ("(X,Y)", "(Z,Y)"), ("(X,Y)", "(X,Y]"),
    ("Z=5", "Z≈5"), ("按世界", "按局部"), ("依次连接", "样条连接"),
    ("并闭合", ""), ("并闭合", "但不闭合"), ("并闭合", "用圆弧闭合"),
    ("+Z", "+Y"), ("+Z", "Z"), ("+Z", "-Z正方向"),
    ("拉伸4", "拉伸0"), ("拉伸4", "拉伸-4"), ("拉伸4", "拉伸4至7"),
    ("拉伸4", "拉伸4 mm³"), ("拉伸4", "拉伸4±0.1"), ("拉伸4", "挖槽4"),
    ("拉伸4", "拉伸4，沿-X延伸5"), ("拉伸4", "拉伸4，拔模3度"),
    ("(0,5)", "(0,0)"), ("(0,5)", "(2,0)"), ("(0,5)", "(0,5)、(6,5)"),
    ("(0,5)", "(0,5,2)"), ("(0,5)", "(0,5]"), ("(0,5)", "(0,1e999)"),
])
def test_invalid_or_unverifiable_request_is_not_a_prism(old, new):
    assert not list(profile_spans(_WORLD.replace(old, new)))


@pytest.mark.parametrize("prefix", [
    "不要", "约", "别", "取消", "孔的", "在局部坐标系中，", "切除", "以样条曲线", "用圆弧连接，",
])
def test_scope_and_negation_cannot_be_clipped(prefix):
    assert not list(profile_spans(prefix + _WORLD))


@pytest.mark.parametrize("text", [
    _LOCAL.replace("u 沿 +Y", "u 沿 -Z") + "向+X拉伸1",
    _LOCAL.replace("u 沿 +Y", "v 沿 -Y") + "向+X拉伸1",
    _LOCAL.replace("u 沿 +Y，", "") + "向+X拉伸1",
    _LOCAL.replace("局部顶点", "世界顶点") + "向+X拉伸1",
    _LOCAL + "以-X为正法向，按有符号距离2拉伸",
    _LOCAL + "以+X为正法向，按有符号距离-2拉伸，即向+X延伸",
    _LOCAL + "以+X为正法向，按有符号距离-2拉伸，即向-X延伸3",
    _LOCAL + "以+Y为正法向，按有符号距离2拉伸",
    _LOCAL + "向+X拉伸3，即向+Y延伸",
])
def test_local_axes_and_explicit_direction_must_agree(text):
    assert not list(profile_spans(text))
