"""Wire-level regression tests. No provider, GUI, or persisted configuration needed."""
import json

import pytest

from agent.controller import AgentController
from agent.loop import AgentLoop, LoopActionKind as Kind, ToolExecution
from agent.prompts import system_prompt
from agent.request_context import compact_tool_results, wire_tools
from agent.tool_defs import TOOL_DEFINITIONS
from agent.verification import GeometryResult
from core.session import ChatSession
from core.token_budget import estimate_tokens


def start(text, mode="auto", session=None, host=None):
    loop = AgentLoop(AgentController(session or ChatSession()), "live document", mode, available_tools=host)
    return loop, loop.start(text)


def names(action):
    return {tool["function"]["name"] for tool in action.tools or []}


def finish(loop):
    return loop.handle_stream_done({"choices": [{"message": {"content": "Finished."}, "finish_reason": "stop"}]}, False)


def evidence(tool, message):
    return ToolExecution(tool, "{}", tool, "", message, message.startswith(("FAIL", "ERROR")))


def edit():
    return evidence("execute_code", GeometryResult("OK: Host edit", edited=True, target="Doc.Body"))


@pytest.mark.parametrize("mode", ["auto", "react"])
def test_steering_recomputes_capabilities_in_both_transports(mode):
    loop, first = start("创建长20宽30高40的实体", mode)
    hidden = {"analyze_image", "export_step", "undo_last"}
    prompt = first.messages[0]["content"]
    assert all(name not in prompt and loop.tool_restriction(name, "{}") for name in hidden)
    assert "apply_features" in prompt and "execute_code" in prompt
    assert "cq API Quick Reference" not in prompt and "import cadquery" in prompt
    if mode == "auto":
        assert not names(first) & hidden
    else:
        assert not first.tools and '<tool name="apply_features">' in prompt
    loop.queue_steering("参考这张图片 [image: test.png]，导出 STEP")
    second = loop.prepare_llm_call()
    for tool in ("analyze_image", "export_step"):
        assert tool in second.messages[0]["content"] and not loop.tool_restriction(tool, "{}")
        assert mode == "react" or tool in names(second)
    loop.queue_steering("不要再导出 STEP")
    third = loop.prepare_llm_call()
    assert "export_step" not in third.messages[0]["content"] and loop.tool_restriction("export_step", "{}")
    assert [m["content"] for m in third.messages if m["role"] == "user"][-1] == "不要再导出 STEP"


@pytest.mark.parametrize("text", ["不要导出 STEP", "不用再导出这个模型", "如何导出 STEP", "Do not export the result"])
def test_negated_or_informational_export(text):
    loop, action = start(text)
    assert "export_step" not in names(action) and loop.tool_restriction("export_step", "{}")


def test_repair_details_load_only_for_the_failing_interface():
    loop, first = start("做一个实体")
    full = wire_tools(names(first), detailed=True, creating=True, intent=True, automatic=True, concept=True)
    for surface in (first.tools, full):
        contracts = {t["function"]["name"]: t["function"]["parameters"]["properties"]["intent"]
                     for t in surface if t["function"]["name"] in ("execute_code", "apply_features")}
        assert "checks" not in contracts["apply_features"]["properties"]
        assert "openings" in contracts["apply_features"]["properties"]
        assert "openings" not in contracts["execute_code"]["properties"]
        assert "checks" in contracts["execute_code"]["required"]
    original = json.dumps(TOOL_DEFINITIONS)
    assert estimate_tokens(json.dumps(first.tools)) < estimate_tokens(json.dumps(full))
    assert first.token_used < estimate_tokens(system_prompt()) + estimate_tokens(original)
    repaired = loop.handle_tool_results([evidence("apply_features", "ERROR: invalid graph")])
    assert repaired.tools == full
    python = loop.handle_tool_results([evidence("execute_code", "ERROR: invalid method")])
    assert python.tools == first.tools
    assert ".workplane(offset=N)" in python.messages[0]["content"]
    assert ".workplane(offset=N)" not in first.messages[0]["content"]
    assert json.dumps(TOOL_DEFINITIONS) == original


def test_wire_plan_has_all_operations_and_field_names_even_before_a_repair():
    def node(brief):
        fn = wire_tools({"apply_features"}, detailed=not brief)[0]["function"]
        return fn["parameters"]["properties"]["plan"]["properties"]["nodes"]["items"]
    variants = node(False)["anyOf"]
    props = node(True)["properties"]
    assert set(props) == set().union(*(v["properties"] for v in variants))
    assert set(props["op"]["enum"]) == set().union(*(v["properties"]["op"]["enum"] for v in variants))
    assert node(True)["additionalProperties"] is False


@pytest.mark.parametrize("request_text,required", [
    ("创建长20宽30高40的实体", ["plan"]),
    ("画一个零件", ["intent", "plan"]),
    ("Draw a component", ["intent", "plan"]),
])
def test_creation_is_bounded_by_the_published_host_state(request_text, required):
    def feature(action):
        return next(t["function"]["parameters"] for t in action.tools
                    if t["function"]["name"] == "apply_features")

    original = json.dumps(TOOL_DEFINITIONS)
    loop, first = start(request_text)
    retry = loop.handle_tool_results([evidence("apply_features", "ERROR: invalid graph")])
    full = wire_tools({"apply_features"}, detailed=True)[0]["function"]["parameters"]

    def operations(schema):
        items = schema["properties"]["plan"]["properties"]["nodes"]["items"]["anyOf"]
        return [(v["properties"]["op"]["enum"], v["required"], set(v["properties"])) for v in items]

    for action in (first, retry):
        schema = feature(action)
        assert schema["required"] == required and "changes" not in schema["properties"]
        assert operations(schema) == operations(full)
        assert all("plane" not in props for ops, _, props in operations(schema) if "cylinder" in ops)
    assert "changes" in feature(loop.handle_tool_results([edit()]))["properties"]
    bounded = wire_tools({"apply_features"}, creating=True, bounded=True)[0]["function"]["parameters"]
    assert "plan" not in bounded["properties"] and "changes" in bounded["properties"]
    assert json.dumps(TOOL_DEFINITIONS) == original


@pytest.mark.parametrize("mode", ["auto", "react"])
def test_additional_comparison_without_user_targets_stays_incomplete_without_forced_retry(mode):
    loop, _ = start("画一个零件", mode)
    loop.handle_tool_results([edit()])
    failure = GeometryResult("ERROR: unsupported comparison", target="Doc.Body", failed=True,
                             attempted={"volume"}, mismatch=("Doc.Body", "volume", 17))
    retry = loop.handle_tool_results([evidence("verify_geometry", failure)])
    assert "supplemental comparison" in retry.messages[0]["content"]
    loop.handle_tool_results([evidence("verify_geometry", GeometryResult(
        "OK: one measurement", target="Doc.Body", checked=[{"size": [10, 20, 30]}]))])
    outcome = finish(loop)
    assert not outcome.success and outcome.summary == "design_unconfirmed_check"
    assert loop.verification_notice[0] == "verification_incomplete"
    assert loop._controller.session.rejected_replies[-1][1] == "Finished."
    assert "Finished." not in str(loop._controller.session.get_messages())
    assert not loop._controller.session.feedback or mode == "react"


def test_wire_archive_omits_old_tools_preserves_answer_context_and_keeps_transcript():
    session = ChatSession()
    session.add_user_message("保留最初目标")
    session.add_assistant_message({"tool_calls": [
        {"id": "prior", "function": {"name": "execute_code", "arguments": "oldcode" * 4000}}]})
    session.add_tool_result("prior", "obsolete measurements")
    session.add_assistant_message({"content": "请选择 1. 平移 2. 保留"})
    loop, action = start("第二个", session=session)
    assert action.history_compacted and not action.token_trimmed and len(action.messages) == 3
    payload = json.dumps(action.messages, ensure_ascii=False)
    assert "oldcode" not in payload and "obsolete measurements" not in payload
    assert "请选择" in payload and "最初目标" in payload
    assert "live document" in action.messages[0]["content"]
    assert action.messages[-1] == {"role": "user", "content": "第二个"}
    assert "oldcode" in json.dumps(session.get_messages())
    layers = loop.budget.last_layers
    assert sum(layers.values()) == action.token_used and all(layers.values())


def test_repair_detail_is_routed_to_the_failed_op_and_schemas_remain_bounded():
    host = {"execute_code", "verify_geometry", "apply_features"}
    original = json.dumps(TOOL_DEFINITIONS)

    def variants(tools):
        plan = next(t for t in tools if t["function"]["name"] == "apply_features")
        return plan["function"]["parameters"]["properties"]["plan"]["properties"]["nodes"]["items"]["anyOf"]

    detailed = wire_tools(host, creating=True, detailed=True)
    first = wire_tools(host, creating=True)
    retry = wire_tools(host, creating=True, detailed=True, repair=True, repair_op="revolve")
    for old, compact, selected in zip(variants(detailed), variants(first), variants(retry), strict=True):
        assert compact["required"] == selected["required"] == old["required"]
        assert set(compact["properties"]) == set(selected["properties"]) == set(old["properties"])
        assert selected == (old if "revolve" in old["properties"]["op"]["enum"] else compact)
        assert not compact["additionalProperties"]
    assert estimate_tokens(json.dumps(first)) < 0.8 * estimate_tokens(json.dumps(detailed))
    assert estimate_tokens(json.dumps(retry)) < estimate_tokens(json.dumps(detailed))
    assert json.dumps(TOOL_DEFINITIONS) == original
    react = system_prompt(True, host, compact=True, creating=True)
    assert "Simple polygon" in react or "simple polygon" in react
    assert len(system_prompt(False, host, compact=True, creating=True)) < len(react)


def test_wire_projection_expires_only_old_host_tickets_and_identical_document_summaries():
    failed = ("ERROR: Feature plan rejected before editing. [invalid_value] angle\n"
              "Draft 012345abcdef rejected, not committed. Prefer apply_features with {}")
    succeeded = "OK: Feature plan evaluated. CAD quality check PASSED.\nHost evidence\nDocument state:\nCurrent doc"
    history = [{"role": "user", "content": failed}, {"role": "assistant", "content": succeeded},
               {"role": "tool", "tool_call_id": "x", "content": failed},
               {"role": "tool", "tool_call_id": "y", "content": succeeded}]
    prior = json.dumps(history)
    assert compact_tool_results(history, "012345abcdef", "Current doc altered") == history
    projected = compact_tool_results(history, "different", "Current doc")
    assert projected[:2] == history[:2] and [r["tool_call_id"] for r in projected[2:]] == ["x", "y"]
    assert "012345abcdef" not in projected[2]["content"] and "[invalid_value]" in projected[2]["content"]
    assert "Current doc" not in projected[3]["content"] and "Host evidence" in projected[3]["content"]
    assert json.dumps(history) == prior
    scoped = failed.replace(", not committed. Prefer", ". Use")
    result = compact_tool_results([{"role": "tool", "content": scoped}], "", "")
    assert "Draft expired." in result[0]["content"] and "012345abcdef" not in result[0]["content"]


@pytest.mark.parametrize("mode", ["auto", "react"])
def test_missing_secondary_action_gets_one_restricted_retry(mode):
    loop, _ = start("创建实体并导出 STEP", mode)
    loop.handle_tool_results([edit()])
    retry = finish(loop)
    assert retry.kind == Kind.CALL_LLM
    assert loop.tool_restriction("execute_code", "{}") and loop.tool_restriction("apply_features", "{}")
    assert "export_step" in retry.messages[-1]["content"]
    session = loop._controller.session
    assert session.user_turn_count() == 1
    assert session.feedback[session.message_count()] == ""
    assert set(retry.messages[-1]) == {"role", "content"}
    if mode == "react":
        assert session.feedback[session.message_count() - 1] == "execute_code"
    if mode == "auto":
        assert names(retry) == {"export_step"}
    else:
        assert '<tool name="execute_code">' not in retry.messages[0]["content"]
    end = finish(loop)
    assert end.kind == Kind.FINISH and not end.success
    assert "Finished." not in str(loop._controller.session.get_messages())


def test_export_before_last_edit_or_a_printout_cannot_complete_a_task(monkeypatch):
    loop, _ = start("创建实体并导出 STEP")
    monkeypatch.setattr(loop.intent, "fresh", lambda: True)  # isolate the export gate
    exported = evidence("export_step", "SUCCESS: Exported 1 objects to synthetic.step")
    loop.handle_tool_results([exported, edit(), evidence("execute_code", "OK: SUCCESS: Exported 1")])
    assert finish(loop).kind == Kind.CALL_LLM
    loop.handle_tool_results([exported])
    end = finish(loop)
    assert end.success and not end.verified_count


def test_unavailable_output_or_failed_vision_never_succeeds():
    loop, _ = start("生成实体并截图")
    loop.handle_tool_results([edit(), evidence("capture_view", "ERROR: Vision API HTTP 403")])
    assert not finish(loop).success
    loop, _ = start("创建实体并显示底视图", host={"execute_code"})
    loop.handle_tool_results([edit()])
    assert not finish(loop).success


def test_wrong_camera_direction_needs_a_second_action_and_never_reopens_geometry(monkeypatch):
    loop, _ = start("创建实体并展示底视图")
    monkeypatch.setattr(loop.intent, "fresh", lambda: True)  # isolate the view gate
    loop.handle_tool_results([edit(), evidence("set_view", "OK: View orientation=top, fit=true.")])
    retry = finish(loop)
    assert names(retry) == {"set_view"}
    loop.handle_tool_results([evidence("set_view", "OK: View orientation=bottom, fit=true.")])
    assert finish(loop).success


def test_standalone_export_and_python_reference_load_distinct_surfaces():
    loop, action = start("请导出当前实体为 STEP")
    assert "export_step" in names(action)
    assert not names(action) & {"apply_features", "execute_code", "undo_last"}
    assert loop.tool_restriction("execute_code", "{}")
    loop, action = start("使用 Python 创建装配体")
    assert "assemble_links(" in action.messages[0]["content"]
