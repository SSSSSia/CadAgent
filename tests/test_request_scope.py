"""A view or an omitted finishing detail must not generate a surprise edit."""
import json

import pytest

from agent.controller import AgentController
from agent.loop import AgentLoop, LoopActionKind, ToolExecution
from agent.request_context import requested_capability, requested_outputs
from agent.request_scope import inspection_request, unrequested_finish, view_only
from agent.verification import GeometryResult
from core.session import ChatSession


def _loop(context="", mode="auto"):
    return AgentLoop(AgentController(ChatSession()), context, mode)


def _result(name, text):
    return ToolExecution(name, "{}", "id", "", text, text.startswith("ERROR"))


def _finish(loop):
    data = {"choices": [{"message": {"content": "Done."}, "finish_reason": "stop"}]}
    return loop.handle_stream_done(data, False)


@pytest.mark.parametrize("request_text", [
    "只展示模型，不要改动几何", "切换到底视图", "适合视图", "显示现有零件",
    "Show the current object", "Fit all", "zoom to fit", "Please switch to top view",
    "请帮我展示底视图，不要修改模型", "Show the part and don't change the geometry",
])
def test_view_commands_only_offer_the_camera(request_text):
    loop = _loop("existing part")
    action = loop.start(request_text)
    assert [t["function"]["name"] for t in action.tools] == ["set_view"]
    assert loop.tool_restriction("apply_features", "{}")
    assert loop.tool_restriction("execute_code", "{}")
    assert loop.tool_restriction("undo_last", "{}")
    assert not loop.tool_restriction("set_view", "{}")
    loop.handle_tool_results([_result("set_view", "OK: View adjusted.")])
    assert _finish(loop).success


def test_react_cannot_bypass_view_restriction_or_force_rebuild():
    loop = _loop("existing part", "react")
    loop.start("仅展示现有模型")
    assert loop.tool_restriction("apply_features", "{}")
    assert loop.tool_restriction("execute_code", "{}")
    loop.handle_tool_results([_result("set_view", "ERROR: No 3D view.")])
    action = _finish(loop)
    assert action.kind == LoopActionKind.CALL_LLM
    assert "set_view" in action.messages[-1]["content"]
    assert "execute_code" not in action.messages[-1]["content"]


@pytest.mark.parametrize("text", ["新建一个圆柱并展示", "显示模型并添加两个孔",
                                  "Display the result and export", "测量外形尺寸"])
def test_not_a_camera_only_request(text):
    assert not view_only(text)


@pytest.mark.parametrize("call", ["p.fillet(1)", "p.chamfer(1)", "s.makeChamfer(1, edges)",
                                  "s.makeFillet(1, edges)"])
def test_decoration_cannot_be_authorized_by_model_description_or_comment(call):
    loop = _loop()
    loop.start("构建一个 20 × 30 × 5 的底板")
    args = json.dumps({"code": f"# fillet for appearance\np={call}", "description": "增加倒角和圆角"})
    assert loop.tool_restriction("execute_code", args).startswith("ERROR: Unrequested")
    assert not loop.tool_restriction("execute_code", json.dumps({"code": "print('p.fillet(1)')"}))


def test_explicit_finish_and_later_correction():
    loop = _loop()
    loop.start("添加圆角")
    args = json.dumps({"code": "p=p.fillet(1)"})
    assert not loop.tool_restriction("execute_code", args)
    loop.queue_steering("不要圆角")
    loop.prepare_llm_call()
    assert loop.tool_restriction("execute_code", args)
    assert unrequested_finish("倒角", "p.fillet(1)") == "fillet"
    assert not unrequested_finish("倒角", "p.chamfer(1)")
    assert unrequested_finish("no chamfers", "s.makeChamfer(2, e)") == "chamfer"


def test_vision_outage_and_blocked_decoration_preserve_the_valid_edit(monkeypatch):
    loop = _loop("old state")
    loop.start("draw a part and visually inspect it")
    monkeypatch.setattr(loop.intent, "fresh", lambda: True)  # spatial review is simulated here
    assert not loop.tool_restriction("capture_view", "{}")
    loop.update_document_context("measured new state")
    action = loop.handle_tool_results([
        _result("execute_code", "OK: Code executed."),
        _result("capture_view", "ERROR: Vision API HTTP 403: Model disabled."),
        _result("execute_code", "ERROR: Unrequested fillet blocked before execution."),
    ])
    assert "measured new state" in action.messages[0]["content"]
    assert "old state" not in action.messages[0]["content"]
    assert not any(t["function"]["name"] == "capture_view" for t in action.tools)
    assert loop.tool_restriction("capture_view", "{}")
    assert _finish(loop).success


def test_context_alone_does_not_request_an_edit():
    loop = _loop("existing part")
    loop.start("现在的厚度是多少？")
    assert _finish(loop).success
    loop = _loop()
    loop.start("创建一个尺寸为20的零件")
    assert _finish(loop).kind == LoopActionKind.CALL_LLM


@pytest.mark.parametrize("mode", ["auto", "react"])
def test_feature_edits_share_geometry_gate_and_allow_parameter_changes(mode):
    loop = _loop("existing part", mode)
    action = loop.start("modify the part")
    if mode == "auto":
        assert {"apply_features", "execute_code"} <= {t["function"]["name"] for t in action.tools}
    assert not loop.tool_restriction("apply_features", '{"changes":{"width":32}}')
    loop.handle_tool_results([
        _result("apply_features", GeometryResult("ERROR: unknown parameter")),
        _result("verify_geometry", GeometryResult("OK: measured", target="Doc.Body")),
    ])
    assert loop._last_quality_passed is False
    retry = _finish(loop)
    assert retry.kind == LoopActionKind.CALL_LLM
    assert "apply_features" in retry.messages[-1]["content"]
    loop.handle_tool_results([
        _result("apply_features", GeometryResult("OK: resized", edited=True, target="Doc.Body"))
    ])
    assert loop._last_quality_passed is True
    assert _finish(loop).success


def test_noop_feature_observation_cannot_replace_a_requested_edit():
    loop = _loop("existing part")
    loop.start("modify the part")
    loop.handle_tool_results([_result("apply_features", GeometryResult("OK: unchanged"))])
    assert _finish(loop).kind == LoopActionKind.CALL_LLM
    loop.queue_steering("只读检查当前模型")
    assert loop.tool_restriction("apply_features", "{}").startswith("ERROR: Request revised")
    loop.prepare_llm_call()
    assert loop.tool_restriction("apply_features", "{}").startswith("ERROR: Read-only")


@pytest.mark.parametrize("request_text", [
    "检查尺寸，不要修改模型", "请只读分析当前几何", "检查孔是否贯穿，禁止改动文档。",
    "Inspect the existing part. Do not modify the model.", "Read-only inspection",
    "。只报告上次检查的结果。", "请仅核对当前尺寸", "Only report the measured volume.",
])
def test_explicit_inspection_preserves_document_and_undo_stack(request_text):
    loop = _loop("measured state")
    action = loop.start(request_text)
    tools = {t["function"]["name"] for t in action.tools}
    assert not tools.intersection({"apply_features", "execute_code", "undo_last"})
    assert "set_view" in tools and "capture_view" not in tools
    assert loop.tool_restriction("capture_view", "{}")
    assert "measured state" in action.messages[0]["content"]
    assert "FIRST EXECUTION CHECKLIST" not in action.messages[0]["content"]
    loop.queue_steering("请用毫米报告")
    loop.prepare_llm_call()
    for name in ("apply_features", "execute_code", "undo_last"):
        refusal = loop.tool_restriction(name, "{}")
        assert refusal.startswith("ERROR: Read-only")
        loop.handle_tool_results([_result(name, refusal)])
    if inspection_request(request_text):
        retry = _finish(loop)
        assert retry.kind == LoopActionKind.CALL_LLM
        assert "verify_geometry" in retry.messages[-1]["content"]
        loop.handle_tool_results([_result("verify_geometry", GeometryResult("OK: measured", target="Doc.Body"))])
    assert _finish(loop).success


@pytest.mark.parametrize("mode", ["auto", "react"])
def test_visual_access_follows_explicit_steering_in_prompt_tools_and_dispatch(mode):
    loop = _loop("existing part", mode)

    def assert_access(action, enabled):
        assert ("capture_view" in action.messages[0]["content"]) is enabled
        assert bool(loop.tool_restriction("capture_view", "{}")) is not enabled
        if mode == "auto":
            assert ("capture_view" in {t["function"]["name"] for t in action.tools}) is enabled

    assert_access(loop.start("画一个零件"), False)
    loop.queue_steering("请做视觉检查")
    assert_access(loop.prepare_llm_call(), True)
    assert not loop._missing_outputs()
    loop.queue_steering("不要再做视觉检查")
    assert_access(loop.prepare_llm_call(), False)
    loop.queue_steering("请给我一张截图")
    assert_access(loop.prepare_llm_call(), True)
    assert loop._missing_outputs() == {"capture_view"}
    loop.queue_steering("取消截图")
    assert_access(loop.prepare_llm_call(), False)
    assert not loop._missing_outputs()


@pytest.mark.parametrize("text", [
    "根据截图建模", "参考图纸画一个零件", "如何截图", "不需要自动截图", "检查外形尺寸",
    "请截图，取消截图", "请做视觉检查，不要截图", "不要做视觉检查或截图", "不要再进行外观检查",
    "画一个零件，不做视觉检查",
    "Use the attached screenshot as a reference", "How do I take a screenshot?",
    "Please do not take a screenshot", "Generate a part without taking screenshots",
    "Don't visually inspect it", "Take a screenshot. No screenshots please.",
])
def test_no_viewport_capture_for_references_questions_or_refusals(text):
    assert not requested_capability("capture_view", text)
    assert "capture_view" not in requested_outputs(text)


@pytest.mark.parametrize("text,required", [
    ("画一个零件，请做视觉检查", False), ("检查模型的外观", False), ("请做外观检查", False),
    ("Do a visual inspection", False), ("Please visually check this", False),
    ("截图", True), ("生成实体并截图", True), ("先不要截图，然后请截屏", True),
    ("Take a screenshot", True), ("Send me a screenshot", True),
])
def test_explicit_visual_review_does_not_require_screenshot_delivery(text, required):
    assert requested_capability("capture_view", text)
    assert ("capture_view" in requested_outputs(text)) is required


@pytest.mark.parametrize("text", [
    "不要额外加圆角或倒角", "不要做任何倒角和圆角", "Do not add any fillets or chamfers",
])
def test_negated_list_does_not_authorize_either_operation(text):
    for op in ("fillet", "chamfer"):
        assert unrequested_finish(text, f"part.{op}(1)") == op
