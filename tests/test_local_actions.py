"""Offline actions require a complete instruction and fresh, local evidence."""
from __future__ import annotations

from copy import deepcopy
import json
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from agent.local_actions import LocalAction, local_action
from agent.verification import GeometryResult
from ui.panel_params import _PanelParamsMixin
from ui.strings import t


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_tooltip_numeric_layers_sum_to_last_input_estimate(monkeypatch, lang):
    monkeypatch.setenv("CADAGENT_LANG", lang)
    layers = dict(tools=1024, system=700, history=200, current=300)
    tooltip = t("turn_layers", estimate=sum(layers.values()), **layers)
    assert all(f"{n:,}" in tooltip for n in [2224, *layers.values()])


@pytest.mark.parametrize("text,orientation", [
    ("切换到俯视图并适合窗口", "top"), ("只展示底视图，不要修改几何", "bottom"),
    ("请帮我显示当前模型的主视图。", "front"), ("左视图", "left"), ("切换到右视图", "right"),
    ("展示后视图", "back"), ("请切到等轴测图", "isometric"), ("适合视图", "current"),
    ("Show the part and don't change the geometry", "current"), ("Zoom to fit", "current"),
    ("Please switch to top view", "top"), ("show the rear view", "back"),
])
def test_explicit_camera_only(text, orientation):
    assert local_action(text) == LocalAction("set_view", {"orientation": orientation, "fit": True})


@pytest.mark.parametrize("text,expected", [
    ("测量当前模型的尺寸、体积和实体数量", {}), ("当前零件的包围盒中心是多少？", {}),
    ("请只测量外形尺寸和体积，不要修改几何。", {}), ("measure the current model's dimensions and volume", {}),
    ("核对当前模型的整体尺寸是否为 30×20×5 mm", {"size": [30, 20, 5]}),
    ("检查当前实体的包围盒尺寸是否是 3x2x.5 cm？", {"size": [30, 20, 5]}),
    ("核对当前模型的包围盒中心是否为（−5，0，4）毫米", {"center": [-5, 0, 4]}),
    ("检查当前模型的体积是否为 3000 mm³", {"volume": 3000}),
    ("核对当前零件的体积是否等于 3 立方厘米，不要改动模型", {"volume": 3000}),
    ("核对当前模型的实体数量是否为 1", {"solid_count": 1}),
])
def test_measure_or_compare_only_whole_explicit_targets(text, expected):
    assert local_action(text) == LocalAction("verify_geometry", expected)


@pytest.mark.parametrize("text", [
    "请不要切到俯视图", "后视图还是俯视图", "必要时显示当前模型", "切换到另一个文档的底视图",
    "只展示底视图并解释视角，不要修改几何", "显示模型并导出", "测量尺寸、截图", "展示并测量尺寸",
    "展示最后一张图", "展示模型，不要缩放", "上一版体积是多少", "给我上一轮的原始输出",
    "核对当前模型的整体尺寸是否为 30×20×5 mm，且只有一个孔", "测量外形尺寸并把高度改为 15",
    "核对当前模型的体积是否为-2 mm3", "仅核对尺寸是否是21×12×8。", "测量孔位", "这如何测量？",
    "核对当前模型的体积是否为 20 mm", "核对当前模型的整体尺寸是否为 4 × 5 × 1e999 mm",
    "检查当前模型的体积是否为 1200 mm³ 或 1000 mm³", "检查当前模型的包围盒中心是否为 (1,2) mm",
    "核对当前模型的实体数量是否为 1.2", "核对当前模型的整体尺寸是否为 30×20×5 mm，容差 0.1",
    "把宽度改为 20", "把参数 radius 改为 8 并添加圆角", "不要把参数 radius 改为 5",
    "设置参数 p=5 并打孔", "设置参数 p=5，q=8，再给出报告", "将参数p改为5并将参数q改为6",
    "设置参数 p=5 毫米并打孔", "set parameter p=5 and cut a hole",
    "如果把参数 radius 改为 5 会怎样？", "如何设置参数 x=5", "set radius to 2", "width=2",
])
def test_unsupported_or_ambiguous_does_not_execute_locally(text):
    assert local_action(text) is None


@pytest.mark.parametrize("text,values", [
    ("把参数 Radius 改为 5", {"Radius": 5}), ("请将当前模型的参数 半径 设为 -1e-2。", {"半径": -.01}),
    ("设置参数 x=8，y=.5", {"x": 8, "y": .5}), ("Please change the parameter Count to 10", {"Count": 10}),
    ("set parameter radius to 4", {"radius": 4}), ("/edit X=5, Y=3", {"X": 5, "Y": 3}),
])
def test_parameter_names_are_literal_and_case_sensitive(text, values):
    assert local_action(text) == LocalAction("apply_features", {"changes": values})


def test_explicit_bounds_preserved_and_bad_commands_remain_offline():
    suffix = "；修改范围 (-5,-5,-6) 到 (5,5,6)"
    action = local_action("把参数 radius 改为 5" + suffix)
    assert action == local_action("/edit radius=5" + suffix)
    assert action.regions == [{"min": [-5, -5, -6], "max": [5, 5, 6]}]
    for bad in ("/edit", "/edit x=3+4", "/edit R=2,R=4", "设置参数 x=3, x=4",
                "设置参数 x=1e500", "把参数 R 改为 5；修改范围 错误"):
        assert local_action(bad) == LocalAction("apply_features", {})


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("CADAGENT_LANG", "en")
    doc = SimpleNamespace(Name="Current", Uid="uid")
    app = SimpleNamespace(ActiveDocument=doc)
    gui = SimpleNamespace(Document=doc)
    state = dict(target="Current.Shape", identity="uid:5", plan={"params": {"R": 3, "w": 5}})
    tools = SimpleNamespace(dispatch_tool=Mock(return_value="OK: camera"), get_feature_editor_state=Mock(return_value=state))
    monkeypatch.setitem(sys.modules, "FreeCAD", app)
    monkeypatch.setitem(sys.modules, "FreeCADGui", SimpleNamespace(activeDocument=lambda: gui))
    monkeypatch.setitem(sys.modules, "agent.tools", tools)
    panel = _PanelParamsMixin()
    panel._turn_active = False
    panel._live_threads = Mock(return_value=[])
    panel._session = SimpleNamespace(messages=["previous"], design_state={"target": "Other.Body"})
    panel._loop = Mock()
    for name in ("_append_system_msg", "_append_tool_msg", "_append_user_msg", "text_input", "token_label",
                 "_get_colors", "_insert_html", "_scroll_bottom", "_reset_turn_state", "_status_reset",
                 "_status_set", "_apply_manual_edit", "_store"):
        setattr(panel, name, Mock())
    return SimpleNamespace(panel=panel, run=panel._local_command, tools=tools, app=app, gui=gui, state=state)


def test_local_view_and_new_measurement_never_touch_prior_session_or_send(env):
    before = deepcopy(env.panel._session)
    assert env.run("俯视图")
    call = env.tools.dispatch_tool.call_args.args
    assert call[0] == "set_view" and json.loads(call[1]) == {"orientation": "top", "fit": True}
    expected = {"size": [30, 20, 5]}
    env.tools.dispatch_tool.return_value = GeometryResult(
        "OK: fresh <img src=x>", target="Current.Shape", checked=[expected])
    assert env.run("核对当前模型的整体尺寸是否为30×20×5 mm")
    call = env.tools.dispatch_tool.call_args.args
    assert call[0] == "verify_geometry" and json.loads(call[1]) == dict(expected, document="Current")
    assert "&lt;img src=x&gt;" in env.panel._insert_html.call_args.args[0]
    env.panel.token_label.setToolTip.assert_called_with(t("local_measure"))
    assert env.panel._session == before and env.tools.dispatch_tool.call_count == 2
    env.tools.get_feature_editor_state.assert_not_called()
    env.panel._loop.queue_steering.assert_not_called()
    assert not env.panel._store.mock_calls


@pytest.mark.parametrize("result", [
    "OK: Unsupported text", GeometryResult("OK: stale", target="Other.Shape", checked=[{"volume": 4}]),
    GeometryResult("OK: only measured", target="Current.Shape"),
    GeometryResult("OK: wrong check", target="Current.Shape", checked=[{"volume": 5}]),
    GeometryResult("OK: edited", edited=True, target="Current.Shape", checked=[{"volume": 4}]),
])
def test_no_success_without_current_complete_evidence(env, result):
    env.tools.dispatch_tool.return_value = result
    assert env.run("核对当前模型的体积是否为 4 mm³")
    env.panel._insert_html.assert_not_called()
    env.panel._append_system_msg.assert_called_with(t("verification_incomplete"))


def test_read_failure_is_visible_and_never_retried_through_a_model(env):
    env.tools.dispatch_tool.return_value = GeometryResult("ERROR: measured 7", failed=True)
    assert env.run("核对当前模型的体积是否为 4 mm³")
    assert "measured 7" in env.panel._append_system_msg.call_args.args[0]
    assert env.tools.dispatch_tool.call_count == 1
    env.panel._insert_html.assert_not_called()
    env.panel._status_reset.assert_called_once()


def test_real_mismatch_is_distinct_from_an_unavailable_measurement(env):
    env.tools.dispatch_tool.return_value = GeometryResult(
        "ERROR: Geometry unverified. Expected 4, measured 7 <mm3>", failed=True,
        mismatch=("Current.Shape", "volume", 4))
    assert env.run("核对当前模型的体积是否为 4 mm³")
    shown = env.panel._insert_html.call_args.args[0]
    assert t("design_discrepancy") in shown and "measured 7 &lt;mm3&gt;" in shown
    assert "unverified" not in shown and "Local action failed" not in shown
    assert env.tools.dispatch_tool.call_count == 1


@pytest.mark.parametrize("blocked", ["no_doc", "wrong_tab", "wrong_uid", "wrong_case", "no_plan", "malformed"])
def test_no_edit_when_active_target_or_exact_name_is_unclear(env, blocked):
    if blocked == "no_doc":
        env.app.ActiveDocument = None
    elif blocked == "wrong_tab":
        env.gui.Document = SimpleNamespace(Name="Other", Uid="uid")
    elif blocked == "wrong_uid":
        env.state["identity"] = "other:5"
    elif blocked == "no_plan":
        env.tools.get_feature_editor_state.return_value = None
    text = {"wrong_case": "设置参数 R=5, W=3", "malformed": "/edit R=3+2"}.get(blocked, "把参数 R 改为 5")
    assert env.run(text)
    env.panel._apply_manual_edit.assert_not_called()
    env.tools.dispatch_tool.assert_not_called()


def test_edit_shares_existing_transaction_path(env):
    assert env.run("将参数 R 设为 4；修改范围 (-5,-5,-6) 到 (5,5,6)")
    env.panel._apply_manual_edit.assert_called_once_with(
        env.state, {"R": 4}, [{"min": [-5, -5, -6], "max": [5, 5, 6]}])
    env.panel.token_label.setToolTip.assert_called_with(t("local_command"))


@pytest.mark.parametrize("text", [
    "把参数 R 改为 5 mm", "将参数 R 改为5厘米", "设置参数 R=5，w=3 mm",
    "set parameter R to 45°", "set parameters R=3 inches", "/edit R=5mm",
])
def test_unknown_parameter_units_get_local_help_without_network_or_commit(env, text):
    assert env.run(text)
    env.panel._append_system_msg.assert_called_with(t("local_syntax"))
    env.tools.get_feature_editor_state.assert_not_called()
    env.tools.dispatch_tool.assert_not_called()
    env.panel._apply_manual_edit.assert_not_called()


@pytest.mark.parametrize("text", ["/edit R=5", "/feature drill.radius=4", "请将参数 R 改为 5", "测量尺寸", "切换到俯视图"])
@pytest.mark.parametrize("active", [True, False])
def test_busy_local_input_remains_unsent_and_ordinary_steering_is_untouched(env, text, active):
    env.panel._turn_active = active
    env.panel._live_threads.return_value = [] if active else [object()]
    assert env.run(text) and not env.run("请加两个孔")
    env.panel._append_system_msg.assert_called_with(t("local_busy"))
    env.panel.text_input.clear.assert_not_called()
    env.panel._loop.queue_steering.assert_not_called()
    env.panel._reset_turn_state.assert_not_called()
    env.tools.dispatch_tool.assert_not_called()
    env.panel._apply_manual_edit.assert_not_called()


@pytest.fixture
def fields(env):
    env.state["plan"] = {
        "params": {"p": 6, "位置": 1, "w": 40, "a": 8, "b": 2},
        "nodes": [
            dict(id="底板", op="box", size=["$w", 18, "$a"],
                 origin=["$位置", 0, {"terms": {"w": -0.5, "b": 1, "p": 0}}]),
            dict(id="drill", op="cylinder", radius={"terms": {"p": 0.5}}, height="$a"),
            dict(id="body", op="cut", left="底板", right="drill"),
        ], "output": "body",
    }
    return env


def test_feature_command_solves_one_literal_and_preserves_explicit_bounds(fields):
    text = "/feature drill.radius=4；修改范围 (-5,-5,-6) 到 (5,5,6)"
    original = deepcopy(fields.panel._session)
    assert fields.run(text)
    fields.panel._apply_manual_edit.assert_called_once_with(
        fields.state, {"p": 8}, [{"min": [-5, -5, -6], "max": [5, 5, 6]}])
    assert fields.panel._session == original  # no synthetic acceptance or history
    fields.tools.dispatch_tool.assert_not_called()
    fields.panel.token_label.setText.assert_called_with(t("local_usage"))


def test_feature_command_keeps_case_and_uv_indices_literal(fields):
    assert fields.run("/FEATURE 底板.origin[0] = -1.25e1")
    fields.panel._apply_manual_edit.assert_called_once_with(fields.state, {"位置": -12.5}, None)
    action = local_action("/feature Sketch.profile[2][1]=.25")
    assert action.args == {"feature": {"node": "Sketch", "path": "profile[2][1]", "value": 0.25}}
    assert local_action("如何使用 /feature Sketch.profile[2][1]=.25") is None


@pytest.mark.parametrize("assignment,reason", [
    ("drill.height=4", "shared"), ("底板.size[0]=24", "shared"),
    ("底板.origin[2]=7", "unbound"), ("底板.size[1]=4", "unbound"),
    ("Drill.radius=4", "syntax"), ("底板.size[9]=4", "syntax"), ("drill.radius=0", "invalid"),
])
def test_unavailable_and_shared_drivers_are_rejected_without_fallback(fields, assignment, reason):
    assert fields.run("/feature " + assignment)
    fields.panel._append_system_msg.assert_called_with(t("local_feature_" + reason))
    assert "/edit" in fields.panel._append_system_msg.call_args.args[0]
    fields.panel._apply_manual_edit.assert_not_called()
    fields.tools.dispatch_tool.assert_not_called()


@pytest.mark.parametrize("text", [
    "/feature", "/feature a.radius=3mm", "/feature a.radius=2+3", "/feature a.radius=inf",
    "/feature a.radius=1e999", "/feature a.radius=NaN", "/feature a.size[-1]=5",
    "/feature a.size[0]=4,a.size[1]=9", "/feature a.radius=3；修改范围 (0,0,0) 到 (0,1,1)",
    "/feature a.radius=4 and save", "/feature a.__class__=3", "/feature a.radius=4\n/edit R=5",
])
def test_malformed_feature_assignment_remains_local_and_never_touches_the_editor(env, text):
    assert env.run(text)
    env.panel._append_system_msg.assert_called_with(t("local_feature_syntax"))
    env.tools.get_feature_editor_state.assert_not_called()
    env.tools.dispatch_tool.assert_not_called()
    env.panel._apply_manual_edit.assert_not_called()


def test_feature_binding_requires_the_live_identity(fields):
    fields.state["identity"] = "another:5"
    assert fields.run("/feature drill.radius=4")
    fields.panel._append_system_msg.assert_called_with(t("local_target_changed"))
    fields.panel._apply_manual_edit.assert_not_called()


@pytest.mark.parametrize("text, tool, mode", [
    ("/native", "native", "create"), ("转换为原生特征", "native", "create"),
    ("/graph", "native", "graph"), ("请转换为特征图。", "native", "graph"),
    ("/NATIVE  verify", "native", "verify"), ("校验原生特征", "native", "verify"),
    ("/assembly", "assembly", "dialog"), ("/assembly verify", "assembly", "verify"),
    ("校验装配", "assembly", "verify"), ("更新装配约束", "assembly", "update"),
    ("/ASSEMBLY update", "assembly", "update"), ("/assembly {}", "assembly", "create"),
    ("/assembly {", "assembly", "create"), ("/assemblyXYZ", "assembly", "invalid"),
    ("/native and overwrite", "native", "invalid"), ("/graph remove", "native", "invalid"),
])
def test_model_commands_and_malformed_local_requests_cannot_enter_chat(env, monkeypatch, text, tool, mode):
    from ui import panel_models

    local = Mock()
    monkeypatch.setattr(panel_models, "run_model_command", local)
    assert env.run(text, keep_input=True)
    action = local.call_args.args[1]
    assert action.tool == tool and action.args["mode"] == mode
    env.panel.text_input.clear.assert_not_called()
    env.tools.dispatch_tool.assert_not_called()
    env.panel._loop.queue_steering.assert_not_called()
    env.panel._store.save.assert_not_called()


def test_oversized_local_assembly_payload_never_sent_even_in_a_running_turn(env):
    env.panel._turn_active = True
    assert env.run("/assembly " + "{"*300000)
    env.panel._append_system_msg.assert_called_once_with(t("local_busy"))
    env.panel._loop.queue_steering.assert_not_called()
    env.panel._append_user_msg.assert_not_called()
