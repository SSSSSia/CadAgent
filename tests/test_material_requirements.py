"""Local material grounding, stored data safety and host capabilities."""
from copy import deepcopy
import json

import pytest

from agent.controller import AgentController
from agent.design_state import previous_constraints
from agent.loop import AgentLoop
from core.design_requirements import ground_requirements, supported_requirement
from core.material_requirements import valid_material
from core.session import ChatSession
from scripts.benchmark_cad import HEADLESS_TOOLS


def _box():
    return dict(type="box", low=[-5, 0, 2], high=[15, 20, 12])


def _pocket():
    return dict(type="pocket", axis="Z", side="max", ranges={"X": [-4, 4], "Y": [4, 8]}, depth=3)


def _boss():
    return dict(type="boss", axis="Z", side="max", position={"X": 6, "Y": 7}, diameter=4, height=5)


def _prism():
    return dict(type="prism", axis="Y", distance=-10, vertices=[[1, 4, 0], [4, 4, 0], [3, 4, 2]])


@pytest.mark.parametrize("regions", [[_box()], [_box(), _pocket()], [_box(), _boss()], [_prism()]])
def test_saved_reference_regions_are_validated_but_never_supplied_by_the_model(regions):
    spec = dict(kind="material", regions=regions)
    assert valid_material(spec) and supported_requirement(spec)
    quote = "未知约束9"
    assert not supported_requirement(spec, quote)
    assert ground_requirements(quote, json.dumps([dict(spec, source=quote)])).incomplete
    assert previous_constraints(dict(constraints=[dict(spec, source=quote)]))[0]["regions"] == regions


@pytest.mark.parametrize("regions", [
    None, [], [_box()] * 17, [_boss()], [_prism(), _pocket()], [_pocket(), _box()],
    [None], [dict(type="execute_code")], [dict(_box(), code="arbitrary")],
    [dict(_box(), low=[True, 1, 2])], [dict(_box(), high=[50, float("nan"), 20])],
    [dict(_box(), low=[0, 1, 20])], [dict(_box(), low=[0, 1])],
    [dict(_prism(), axis="X")], [dict(_prism(), axis=["Z"])],
    [dict(_prism(), vertices=[[0, 0, 0]] * 4)], [dict(_prism(), distance=0)],
    [_box(), dict(_pocket(), side="upper")], [_box(), dict(_pocket(), depth=10)],
    [_box(), dict(_pocket(), ranges={"X": [1, 2], "Z": [3, 4]})],
    [_box(), dict(_pocket(), ranges={"X": [0, 2], "Y": [3, 2]})],
    [_box(), dict(_boss(), diameter=20)], [_box(), dict(_boss(), height=False)],
])
def test_malformed_persisted_geometry_cannot_become_a_kernel_request(regions):
    spec = dict(kind="material", regions=regions)
    assert not valid_material(spec)
    with pytest.raises(ValueError):
        previous_constraints(dict(constraints=[dict(spec, source="dimensions")]))


def test_only_fully_bound_quote_may_supersede_a_proposed_unknown():
    base = "长方体，最小角点 (-5,0,2)，沿 XYZ 正方向的尺寸为20×20×10"
    pocket = "顶面向下切一个深3的矩形盲槽，世界坐标 X 从 -4 到 4，Y 从 4 到 8"
    text = f"创建{base}。{pocket}。"
    reply = [dict(kind="unknown", source=q) for q in ("最小角点 (-5,0,2)", pocket)]
    result = ground_requirements(text, json.dumps(reply))
    assert not result.incomplete and result.rows[0]["regions"] == [_box(), _pocket()]
    # A wider quote may include an independent finish or tolerance.
    extra = "另有表面要求"
    assert ground_requirements(text + extra, json.dumps([dict(kind="unknown", source=pocket + "。" + extra)])).incomplete
    assert ground_requirements(text + "底部切去4毫米。").incomplete


@pytest.mark.parametrize("face, side, value", [("顶面往下", "max", 12), ("底面向上", "min", 2)])
def test_named_opening_is_bound_to_an_explicit_host_and_validated_on_reload(face, side, value):
    quote = f"从{face}钻一个直径4深3的盲孔"
    text = f"创建长方体，最小角点 (-5,0,2)，尺寸为20×20×10。{quote}，孔轴位于 X=3、Y=4。"
    reply = dict(kind="bore_group", source=quote, through=False, depth=3, diameter=4)
    rows = ground_requirements(text, json.dumps([reply])).rows
    assert rows[1]["entry"] == {"side": side, "value": value}
    assert previous_constraints(dict(constraints=rows))[1]["entry"] == rows[1]["entry"]
    for bad in (None, {}, dict(side="top", value=12), dict(side="min", value=True)):
        changed = deepcopy(rows)
        changed[1]["entry"] = bad
        with pytest.raises(ValueError):
            previous_constraints(dict(constraints=changed))
    reply["entry"] = dict(side="max", value=100)
    assert ground_requirements(text, json.dumps([reply])).rows == rows


@pytest.mark.parametrize("clause", ["将后者从前者中切除", "只保留两个长方体的交集", "分别生成独立实体", ""])
def test_boxes_do_not_imply_an_unrequested_union(clause):
    solids = "长方体范围 (0,0,0) 到 (10,10,10)。长方体范围 (2,2,2) 到 (8,8,12)。"
    req = ground_requirements(solids + clause)
    assert req.incomplete and not any(r["kind"] == "material" for r in req.rows)


def test_a_located_blind_cut_is_required_even_if_a_model_reports_only_the_stock():
    text = ("创建外径42的圆柱，底面中心在 (17,9,4)，向 Z 正方向延伸21。"
            "顶面钻一个直径8深6的盲孔，孔轴位于 X=22、Y=7。")
    initial = ground_requirements(text)
    incomplete_response = [dict(kind="outer_diameter", value=42, source="外径42")]
    assert not initial.incomplete and initial.rows == ground_requirements(text, json.dumps(incomplete_response)).rows
    hole, = [r for r in initial.rows if r["kind"] == "bore_group"]
    assert hole["diameter"] == 8 and hole["depth"] == 6 and hole["through"] is False
    assert hole["positions"] == [dict(X=22, Y=7)]
    assert hole["entry"] == dict(side="max", value=25)
    assert ground_requirements(text.replace("顶面钻", "不要钻")).incomplete
    assert ground_requirements(text.replace("顶面钻", "顶面向上钻")).incomplete
    assert ground_requirements(text.replace("X=22", "Z=22")).incomplete


@pytest.mark.parametrize("face,value,side", [("顶面", 40, "max"), ("底面", -170, "min")])
def test_negative_span_binds_the_named_opening_in_global_units(face, value, side):
    text = ("用厘米创建外径42的圆柱，顶面中心在 (17,9,4)，向 Z 负方向延伸21。"
            f"{face}钻一个直径8深6的盲孔，孔轴位于 X=22、Y=7。")
    hole, = [r for r in ground_requirements(text).rows if r["kind"] == "bore_group"]
    assert hole["entry"] == dict(side=side, value=value)
    assert hole["depth"] == 60 and hole["positions"] == [{"X": 220, "Y": 70}]


def test_restricted_hosts_filter_advertising_and_dispatch_even_with_react():
    for mode in ("auto", "react"):
        loop = AgentLoop(AgentController(ChatSession()), "", mode, available_tools=HEADLESS_TOOLS)
        action = loop.start("创建长20宽30高40的实体，请做视觉检查")
        if mode == "auto":
            assert {tool["function"]["name"] for tool in action.tools} == HEADLESS_TOOLS
        else:
            assert action.tools is None
        assert "This host provides only" in action.messages[0]["content"]
        for hidden in ("capture_view", "set_view", "analyze_image", "undo_last", "export_step"):
            assert hidden not in action.messages[0]["content"]
        assert loop.tool_restriction("capture_view", "{}")
        assert not loop.tool_restriction("verify_geometry", "{}")
    workbench = AgentLoop(AgentController(ChatSession()), "")
    tools = workbench.start("创建长20宽30高40的实体，请做视觉检查").tools
    assert "capture_view" in {tool["function"]["name"] for tool in tools}
