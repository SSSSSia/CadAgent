"""Compositional input and non-authorizing branches, independent of benchmark fixtures."""
from copy import deepcopy
import itertools
import math

import pytest

from agent.contract_plan import feature_plan
from core.design_requirements import supported_requirement
from core.feature_plan import compile_plan
from core.operation_contract import construction
from core.requirement_coverage import creation_coverage


STOCK = "新建长方体，最小角点 (11, 5, -24)，尺寸 34×23×43。"


def test_ordered_material_and_roles_do_not_trust_a_rewritten_target():
    text = STOCK + "扣除长方体，最小角点(12,9,-5)，尺寸6×9×8，形成密闭内腔。"
    contract = construction(text)
    rows = contract.rows
    assert [r["kind"] for r in rows] == ["material", "relation"]
    assert rows[1]["relation"] == "sealed_void" and rows[1]["source"] in text
    assert rows[0]["regions"][1]["operation"] == "cut"
    assert creation_coverage(text, rows, {}) == ([], [], True)
    assert all(supported_requirement({k: v for k, v in r.items() if k != "source"}) for r in rows)
    assert not supported_requirement({"kind": "relation", "relation": "connected"}, "连成一体")
    rows[0]["regions"][0]["low"][0] += .002
    assert rows != contract.rows
    assert compile_plan(feature_plan(contract))[-1]["op"] == "cut"


@pytest.mark.parametrize("order", ["".join(p) for p in itertools.permutations("XYZ")])
def test_xyz_order_changes_lengths_only_not_the_anchor(order):
    text = f"单位厘米。建立方块，最小角点[-1，2，5]，按{order}尺寸为6×7×8。"
    geo = construction(text).rows[0]["regions"][0]
    assert geo["low"] == [-10, 20, 50]
    dims = dict(zip(order, (60, 70, 80)))
    assert geo["high"] == [a + dims[k] for k, a in zip("XYZ", geo["low"])]


@pytest.mark.parametrize("axis,sign", itertools.product("XYZ", (-1, 1)))
def test_end_frame_permutation_drilling_and_mates(axis, sign):
    line = ("+" if sign > 0 else "-") + axis
    other = [k for k in "ZYX" if k != axis]
    text = (STOCK + f"在{line}端面中心添加矩形凸台，沿{other[0]}长6、"
            f"沿{line}伸出4、沿{other[1]}宽9，两者连成一体。")
    contract = construction(text)
    assert contract.attachment == (1, axis, sign)
    assert contract.rows[1]["relation"] == "connected"
    shape = feature_plan(contract)
    stock, seed, mate, out = compile_plan(shape)
    assert mate["align"] == "mate"
    assert seed["size"]["XYZ".index(axis)] == 4
    assert out["op"] == "union" and mate["reference"]["node"] == stock["id"]
    xyz = [20, 14, -1]
    i = "XYZ".index(axis)
    xyz[i] = ([11, 5, -24] if sign > 0 else [45, 28, 19])[i]
    request = STOCK + f"从{tuple(xyz)}沿{line}方向钻半径1.25，深度8的盲孔。"
    cut = construction(request)
    hole = cut.rows[-1]
    assert hole["positions"] == [{k: xyz["XYZ".index(k)] for k in other}]
    assert hole["entry"] == dict(side="min" if sign > 0 else "max", value=xyz[i])
    node = compile_plan(feature_plan(cut))[1]
    assert node["origin"] == xyz and node["axis"] == line.lstrip("+")
    assert node["radius"] == 1.25 and node["height"] == 8
    xyz[i] -= sign
    assert not construction(STOCK + f"从{tuple(xyz)}沿{line}钻直径3，深4的盲孔")


@pytest.mark.parametrize("start, expected", [
    ("(1,2,3)", [10, 20, 30]), ("[1,2,3]mm", [1, 2, 3]),
    ("(1mm, 2, 3)", [1, 20, 30]), ("（1,2,3）微米", [.001, .002, .003]),
])
def test_trailing_unit_applies_to_point_pair_without_overriding_local_units(start, expected):
    for lead in ("新建方块，从", "新建方块，对角点为", "建立半径5mm圆柱，轴线从"):
        c = construction(lead + start + "到(5,6,7)厘米。")
        region, = c.rows[0]["regions"]
        assert region.get("start", region.get("low")) == pytest.approx(expected)
        assert region.get("end", region.get("high")) == [50, 60, 70]


def test_frame_declaration_and_multiple_operations_require_all_coordinates():
    header = "各区域按最小角点与ZYX正向尺寸给出，单位毫米。"
    body = "取(2,3,4)、10×20×30的实体，减去(4,6,7)、3×6×11的长方体。"
    extra = "再添加直径2的圆柱，轴线从(3,6,14)至(6,6,18)。"
    contract = construction(header + body + extra)
    assert not construction(body + extra)
    assert not construction(header + body.replace("3×6×11", "3×6"))
    assert contract.rows[0]["regions"][0]["high"] == [32, 23, 14]
    nodes = compile_plan(feature_plan(contract))
    by_id = {n["id"]: n for n in nodes}
    assert math.isclose(by_id[nodes[-1]["right"]]["height"], 5)
    assert nodes[-1]["op"] == "union" and by_id[nodes[-1]["left"]]["op"] == "cut"


@pytest.mark.parametrize("extra", [
    "不要生成。", "解释一下。", "做倒角。", "给出截图。", "另外增加一个孔。", "底壁约3毫米。",
    "或者加长3。", "最小角点为(1,3,4)", "增加一个长方体。", "把长改为9。",
    "从(20,5,0)沿+Y钻直径2、深23的盲孔。", "从(11,5,0)沿+X钻直径3、深8的盲孔。",
    "在+Z端面中心增加矩形凸台，沿-Z伸出4，沿X长9，沿Y宽3",
    "在-X端面中心添加矩形凸台，沿-X伸出4，沿Z高9，沿Z宽3",
    "合并为一个实体。切除最小角点(1,2,3)、尺寸4×5×6的方块。",
    "添加半径3的圆柱，轴线从(1,1,1)至(1,1,1)。", "形成封闭空腔。", "两者连成一体。",
])
def test_partial_or_ambiguous_text_never_authorizes_local_creation(extra):
    assert construction(STOCK + extra) is None


@pytest.mark.parametrize("text", [
    "按世界坐标做一件模型", "不要" + STOCK, "修改" + STOCK, "单位英尺。" + STOCK,
    STOCK.replace("34×23", "3 4×23"), STOCK.replace("34×", "1e900×"), STOCK.replace("34×", "-1×"),
    STOCK.replace("尺寸", "XYZ负方向尺寸"), STOCK.replace("尺寸", "XXY尺寸"),
    STOCK + " " * 2048, "新建直径3圆柱，中心轴线由(1,0,0)至(1,0,0)", "创建长方体，尺寸1×2×3",
])
def test_invalid_or_implicit_data_does_not_create_material(text):
    assert not construction(text)


def test_cylinder_targets_are_closed_typed_data():
    material = construction("创建实心圆柱，半径3，轴线由(3,0,-5)到(3,0,8)").rows[0]
    del material["source"]
    assert supported_requirement(material)
    for key, value in (("radius", True), ("start", [0, 0]), ("end", [3, 0, -5]),
                       ("axis", "Y"), ("operation", "cut"), ("operation", "replace")):
        bad = deepcopy(material)
        bad["regions"][0][key] = value
        assert not supported_requirement(bad)
