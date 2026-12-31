"""Short creation turns in the workbench. No network, CAD kernel or UI needed."""
import json
from types import SimpleNamespace

import pytest

from agent.controller import AgentController
from agent.intent_review import _draft_snapshot
from agent.loop import AgentLoop, LoopActionKind, ToolExecution
from agent.verification import GeometryResult
from core.feature_plan import FeatureError
from core.session import ChatSession


def start(text="帮我设计一个小物件", *, mode="auto", direct=True, tools=None):
    loop = AgentLoop(AgentController(ChatSession()), "", mode, direct=direct, available_tools=tools)
    return loop, loop.start(text)


def respond(loop, content="", names=()):
    calls = [{"id": str(i), "type": "function", "function": {
        "name": n, "arguments": json.dumps({"code": "pass"})}} for i, n in enumerate(names)]
    message = dict(content=content, tool_calls=calls)
    return loop.handle_stream_done({"choices": [dict(message=message,
                                                   finish_reason="tool_calls" if calls else "stop")]}, False)


@pytest.mark.parametrize("text", ["画一个几何造型", "我想要一个小摆件", "Could you draw a shape?"])
@pytest.mark.parametrize("mode", ["auto", "react"])
def test_workbench_creation_offers_one_immediate_action(text, mode):
    loop, first = start(text, mode=mode)
    assert loop.intent.direct and not first.extracting
    prompt = first.messages[0]["content"]
    assert "Part" in prompt and "cq_show" in prompt
    assert all(term not in prompt for term in ("apply_features", "intent.", "repair.base", "Graph preflight"))
    assert loop.tool_restriction("undo_last", "{}") and loop.tool_restriction("apply_features", "{}")
    assert not loop.tool_restriction("execute_code", "{}")
    if mode == "react":
        assert first.tools is None and '<tool name="execute_code">' in prompt
    else:
        tool, = first.tools
        params = tool["function"]["parameters"]
        assert set(params["properties"]) == {"code", "description"} and params["required"] == ["code"]


@pytest.mark.parametrize("text", [
    "创建沿+Z开口的实体", "创建一个长30宽20高10的实体", "设计一个参数化的造型",
    "Create a single solid", "创建一个造型并解释设计依据", "设计一个造型并导出 STEP",
    "修改当前模型，保持其余不变", "只显示底视图", "怎样画一个几何体？",
])
def test_explicit_design_or_delivery_needs_keep_the_original_flow(text):
    loop, _ = start(text)
    assert not (loop.intent and loop.intent.direct)


def test_precise_mode_and_tool_permissions_are_independent_of_transport():
    for options in (dict(direct=False), dict(tools={"apply_features"})):
        loop, first = start(**options)
        assert loop.intent.concept and not loop.intent.direct
        assert any(t["function"]["name"] == "apply_features" for t in first.tools)
        assert "intent.openings" in first.messages[0]["content"]
    loop, _ = start()
    for bad in (dict(code="pass", document="Other"), dict(code="pass", intent={}), dict(plan={})):
        with pytest.raises(FeatureError):
            loop.intent.bind(bad, None)
    assert loop.tool_restriction("execute_code", json.dumps({"code": "obj.fillet(1)"}))


def test_duplicate_actions_are_rejected_before_dispatch_and_retry_is_bounded():
    loop, _ = start()
    first = respond(loop, names=("execute_code", "undo_last"))
    assert first.kind == LoopActionKind.CALL_LLM and not loop.intent.live
    assert [msg["role"] for msg in first.messages].count("tool") == 2
    tag = '<tool name="execute_code">{"code":"pass"}</tool>'
    assert respond(loop, tag + "\n" + tag).kind == LoopActionKind.CALL_LLM
    last = respond(loop, "Finished.")
    assert last.kind == LoopActionKind.FINISH and not last.success and last.summary == "draft_failed"
    assert loop.budget.calls == 3


def test_direct_retry_uses_errors_and_ignores_unpublished_outputs():
    loop, _ = start()
    for result in ("ERROR: No solid", GeometryResult("OK: Only printed", edited=False),
                   GeometryResult("OK: no host observation", edited=True)):
        calls = respond(loop, names=("execute_code",))
        action = loop.handle_tool_results([ToolExecution(
            "execute_code", "{}", calls.tool_calls[0]["id"], "", result, result.startswith("ERROR:"))])
        if action.kind == LoopActionKind.CALL_LLM:
            assert str(result) in action.messages[-1]["content"]
    assert not action.success and action.summary == "draft_failed" and not action.draft_size
    assert loop.budget.calls == 3


@pytest.mark.parametrize("stale,warning", [(False, False), (False, True), (True, False)])
def test_only_a_fresh_visible_output_finishes_locally(monkeypatch, stale, warning):
    loop, _ = start()
    tag = '<tool name="execute_code">{"code":"pass"}</tool>'
    calls = respond(loop, tag)
    assert loop.mode == "react" and calls.kind == LoopActionKind.EXECUTE_TOOLS
    shape = SimpleNamespace(Volume=60, hashCode=lambda: 177,
                            optimalBoundingBox=lambda *_: SimpleNamespace(XLength=3, YLength=4, ZLength=5))
    obj = SimpleNamespace(ID=15, Shape=shape, ViewObject=SimpleNamespace(Visibility=True))
    doc = SimpleNamespace(Uid="doc", getObject=lambda _: obj)
    monkeypatch.setattr("agent.intent_review.current_shape", lambda label: (doc, label, shape))
    loop.intent.committed(_draft_snapshot(doc, "Part.Result", shape))
    obj.ViewObject.Visibility = not stale
    result = GeometryResult("OK: Size 9999", edited=True, warnings=warning, target="Part.Result")
    done = loop.handle_tool_results([ToolExecution("execute_code", "{}", "id", "", result, False)])
    assert done.kind == LoopActionKind.FINISH and loop.budget.calls == 1
    assert done.success is not stale and done.draft_size == (() if stale else (3, 4, 5))
    assert not done.planned_count and not done.verified_count and not loop.design_report
    assert not stale or done.summary == "design_unknown"
    assert stale or done.draft_warning == warning


def test_revision_before_dispatch_cannot_execute_an_old_draft():
    loop, _ = start()
    assert loop.queue_steering("只看底视图，不要修改几何")
    action = respond(loop, names=("execute_code",))
    assert action.kind != LoopActionKind.EXECUTE_TOOLS
    assert loop.tool_restriction("execute_code", "{}")
