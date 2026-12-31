"""Drive the real planning loop and preflight checks with scripted provider replies."""
import json

import pytest

from agent.controller import AgentController
from agent.feature_drafts import Evaluation
from agent.feature_model import Rejection
from agent.loop import AgentLoop, LoopActionKind, ToolExecution
from agent.verification import GeometryResult
from core.feature_plan import FeatureError, compile_plan
from core.feature_request import decode_request
from core.session import ChatSession


def _start(mode="auto", text="设计一个几何造型", tools=None):
    loop = AgentLoop(AgentController(ChatSession()), "", mode, available_tools=tools)
    first = loop.start(text)
    assert first.kind == LoopActionKind.CALL_LLM and not first.extracting
    return loop


def _provider_calls(loop, *calls):
    requests = [(name, json.dumps(args, ensure_ascii=False)) for name, args in calls]
    if loop.mode == "react":
        message = {"content": "\n".join(f'<tool name="{name}">{raw}</tool>' for name, raw in requests)}
        finish = "stop"
    else:
        message = {"tool_calls": [{"id": f"call_{loop.iteration}_{i}", "type": "function",
                                   "function": {"name": name, "arguments": raw}}
                                  for i, (name, raw) in enumerate(requests)]}
        finish = "tool_calls"
    reply = {"choices": [{"message": message, "finish_reason": finish}]}
    return loop.handle_stream_done(reply, False)


def _call(loop, name, args):
    dispatch = _provider_calls(loop, (name, args))
    assert dispatch.kind == LoopActionKind.EXECUTE_TOOLS
    call, = dispatch.tool_calls
    assert call["function"]["name"] == name
    assert not loop.tool_restriction(name, call["function"]["arguments"])
    return call["id"], call["function"]["arguments"]


def _graph(x):
    return {"output": "result", "nodes": [
        {"id": "block", "op": "box", "size": [12, 10, 8]},
        {"id": "cutter", "op": "box", "size": [4, 4, 8], "origin": [x, 2, 2]},
        {"id": "result", "op": "cut", "left": "block", "right": "cutter"},
    ]}


def _reject_graph(loop, x, *, full=False):
    intent = {"solids": 1, "assumptions": ["保留底部"]}
    if not loop.intent.concept:
        intent["checks"] = [{"kind": "opening", "axis": "+Z"}]
    body = {"plan": _graph(x)}
    if loop.drafts.base and not full:
        body = {"repair": {"base": loop.drafts.base,
                           "edits": [{"node": "cutter", "path": "origin[0]", "value": x}]}}
    call_id, raw = _call(loop, "apply_features", dict(body, intent=intent))
    args, form = decode_request(raw)
    if form == "repair":
        args["plan"], _ = loop.drafts.resume(args.pop("repair"), None)
    with pytest.raises(FeatureError) as caught:
        loop.intent.bind(args, loop.review)
    assert caught.value.diagnostic["code"] == "empty_cut"
    loop.drafts.reject(args["plan"], None, Evaluation(), caught.value.diagnostic)
    result = Rejection(caught.value, plan=args["plan"], drafts=loop.drafts)
    assert result.diagnostic["code"] == "empty_cut" and loop.drafts.base
    return loop.handle_tool_results([ToolExecution("apply_features", raw, call_id, "", result, True)])


def _three_misses(loop):
    for x in (20, 18):
        retry = _reject_graph(loop, x)
        assert retry.kind == LoopActionKind.CALL_LLM and loop.drafts.base
        assert not loop.tool_restriction("apply_features", "{}")
    action = _reject_graph(loop, 16)
    assert loop.intent.preflight_failures == 3 and not loop.intent.brief
    return action


@pytest.mark.parametrize("mode", ["auto", "react"])
def test_only_one_fresh_construction_is_offered_after_three_unbuilt_graphs(mode):
    loop = _start(mode)
    assert loop.intent.concept
    retry = _three_misses(loop)
    assert retry.kind == LoopActionKind.CALL_LLM and loop.budget.calls == 4
    assert not loop.drafts.base and not loop.intent.readings
    for tool in ("apply_features", "undo_last", "verify_geometry", "set_view"):
        assert loop.tool_restriction(tool, "{}")
    assert not loop.tool_restriction("execute_code", "{}")
    prompt = retry.messages[0]["content"]
    assert "intent.checks" in prompt and "execute_code" in prompt
    if mode == "react":
        assert not retry.tools and '<tool name="execute_code">' in prompt
        assert '<tool name="apply_features">' not in prompt
    else:
        tool, = retry.tools
        assert tool["function"]["name"] == "execute_code"
        schema = tool["function"]["parameters"]
        assert {"code", "intent"} <= set(schema["required"])
        assert "checks" in schema["properties"]["intent"]["required"]

    # An unchecked request may not execute or trigger a further retry.
    invalid = {"code": "pass", "intent": {"assumptions": [], "solids": 1}}
    call_id, raw = _call(loop, "execute_code", invalid)
    with pytest.raises(FeatureError) as caught:
        loop.intent.bind(json.loads(raw), loop.review)
    result = Rejection(caught.value, drafts=loop.drafts)
    assert result.diagnostic["code"] == "invalid_intent"
    end = loop.handle_tool_results([ToolExecution("execute_code", raw, call_id, "", result, True)])
    assert end.kind == LoopActionKind.FINISH and not end.success and end.summary == "preflight_limit"
    assert loop.budget.calls == 4 and not loop.intent.brief


def test_prose_cannot_turn_a_failed_preflight_into_success_or_another_call():
    loop = _start()
    assert _three_misses(loop).kind == LoopActionKind.CALL_LLM
    end = loop.handle_stream_done({"choices": [{"message": {"content": "完成"}, "finish_reason": "stop"}]}, False)
    assert not end.success and end.summary == "preflight_limit" and loop.budget.calls == 4


@pytest.mark.parametrize("mode", ["auto", "react"])
@pytest.mark.parametrize("extra", ["undo_last", "execute_code"])
def test_replan_refuses_a_whole_batch_before_the_first_call_can_change_the_document(mode, extra):
    loop = _start(mode)
    assert _three_misses(loop).kind == LoopActionKind.CALL_LLM
    intent = {"assumptions": [], "solids": 1, "checks": [{"kind": "filled", "at": [1, 1, 1]}]}
    args = {"code": "pass", "intent": intent}
    end = _provider_calls(loop, ("execute_code", args), (extra, args if extra == "execute_code" else {}))
    assert end.kind == LoopActionKind.FINISH and not end.success and end.summary == "preflight_limit"
    assert loop.budget.calls == 4 and not loop.intent.brief


def _bind_checked_replan():
    loop = _start()
    assert _three_misses(loop).kind == LoopActionKind.CALL_LLM
    checks = [{"kind": "filled", "at": [2, 2, 1], "radius": 0.5}]
    intent = {"assumptions": [], "solids": 1, "checks": checks}
    call_id, raw = _call(loop, "execute_code", {"code": "pass", "intent": intent})
    loop.intent.bind(json.loads(raw), loop.review)
    frozen = loop.intent.brief
    assert frozen.data["checks"] == checks
    return loop, call_id, raw, intent


def test_a_bound_python_brief_survives_a_failed_build_and_cannot_be_weakened():
    loop, call_id, raw, intent = _bind_checked_replan()
    frozen = loop.intent.brief
    retry = loop.handle_tool_results([ToolExecution("execute_code", raw, call_id, "", "FAIL: rolled back", True)])
    assert retry.kind == LoopActionKind.CALL_LLM and not loop.intent.live
    with pytest.raises(FeatureError) as caught:
        weaker = dict(intent, checks=[{"kind": "filled", "at": [2, 2, 1]}])
        loop.intent.bind({"intent": weaker, "code": "pass"}, loop.review)
    assert caught.value.diagnostic["code"] == "frozen_intent"
    assert loop.intent.brief is frozen and frozen.data["checks"] == intent["checks"]


@pytest.mark.parametrize("fresh", [True, False])
def test_replanned_result_still_needs_a_fresh_document_measurement(monkeypatch, fresh):
    loop, call_id, raw, intent = _bind_checked_replan()
    live = {"target": "Doc.Body", "identity": "body", "snapshot": {}}
    rows = [{"spec": {"kind": "solids"}, "status": "pass"},
            {"spec": intent["checks"][0], "status": "pass"}]
    loop.intent.readings = rows
    loop.intent.committed(live)
    monkeypatch.setattr("agent.intent_review.capture_design", lambda _: live)
    monkeypatch.setattr("agent.intent_review.current_shape", lambda _: (None, None, object()))
    monkeypatch.setattr("agent.intent_review.measure_spatial",
                        lambda *_: rows if fresh else [dict(rows[1], status="unknown")])
    result = GeometryResult("OK: built", edited=True, target=live["target"])
    end = loop.handle_tool_results([ToolExecution("execute_code", raw, call_id, "", result, False)])
    assert end.kind == LoopActionKind.FINISH and end.success is fresh
    assert end.planned_count == (2 if fresh else 0)
    assert end.verified_count == 0 and loop.budget.calls == 4


@pytest.mark.parametrize("reason", ["no_python", "protected", "protected_cut", "explicit", "solid_count"])
def test_unavailable_or_protected_alternatives_keep_the_original_limit(reason):
    if reason == "no_python":
        loop = _start(tools={"apply_features"})
        assert loop.tool_restriction("execute_code", "{}")
    elif reason == "explicit":
        loop = _start(text="创建沿+Z开口的实体")
        assert not loop.intent.concept
    elif reason == "solid_count":
        loop = _start(text="Create a single solid")
    else:
        loop = _start()
        if reason == "protected_cut":
            plan = _graph(2)
            plan["nodes"][-1]["keep_clear"] = True
            loop.drafts.reject(plan, None, Evaluation(nodes=compile_plan(plan)), {"code": "clearance_refilled"})
        else:
            loop.drafts.reject(_graph(2), None, Evaluation(), {"passed_checks": [1]})
        assert loop.drafts.protects(None)
    end = _three_misses(loop)
    assert end.kind == LoopActionKind.FINISH and not end.success and end.summary == "preflight_limit"
    assert loop.budget.calls == 3


def test_read_only_steering_cancels_a_pending_replan_before_tool_dispatch():
    loop = _start()
    assert _three_misses(loop).kind == LoopActionKind.CALL_LLM
    assert loop.queue_steering("只看底视图，不要修改几何")
    reply = {"message": {"tool_calls": [{"id": "stale", "function": {
        "name": "execute_code", "arguments": "{}"}}]}, "finish_reason": "tool_calls"}
    action = loop.handle_stream_done({"choices": [reply]}, False)
    assert action.kind != LoopActionKind.EXECUTE_TOOLS
    assert not loop.intent and loop.tool_restriction("execute_code", "{}")


def test_repeated_identical_graph_can_switch_method_but_cannot_send_a_fourth_graph():
    loop = _start()
    for _ in range(3):
        action = _reject_graph(loop, 20, full=True)
    assert action.kind == LoopActionKind.CALL_LLM and loop.intent.replanning
    assert loop.tool_restriction("apply_features", "{}")
    assert len(action.tools) == 1 and action.tools[0]["function"]["name"] == "execute_code"
    stopped = _provider_calls(loop, ("apply_features", {"plan": _graph(1)}))
    assert stopped.kind == LoopActionKind.FINISH and not stopped.success
    assert not loop.intent.readings and not loop.intent.brief


@pytest.mark.parametrize("request_text", ["设计一个造型，不使用 Python", "Create a parametric model"])
def test_replan_does_not_force_an_alternative_method_against_the_request(request_text):
    loop = _start(text=request_text)
    action = _three_misses(loop)
    assert action.kind == LoopActionKind.FINISH and action.summary == "preflight_limit"
    assert not loop.intent.replanning
