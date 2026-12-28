"""Regression tests for the boundary between kernel evidence and a final answer."""
import json

import pytest

from agent.controller import AgentController
from agent.loop import AgentLoop, LoopActionKind as Kind, ToolExecution
from agent.verification import GeometryResult
from core import config
from core.session import ChatSession


GOAL = "创建长方体，最小角点 (-8,2,4)，尺寸为38×12×9。"
TARGET = "Doc.Body"


def loop_for(request=GOAL, mode="auto", *, measure=None, capture=None):
    def passing(target, specs):
        return target, [dict(status="pass", measured="checked") for _ in specs]

    def current(target):
        return dict(target=target, identity="uid:2", snapshot={"v": 2})

    loop = AgentLoop(AgentController(ChatSession()), "", mode, measure=measure or passing,
                     capture=capture or current)
    action = loop.start(request)
    if action.extracting:
        reply(loop, "[]")
    return loop


def reply(loop, text="", reason="stop", calls=None):
    message = {"content": text}
    if calls is not None:
        message["tool_calls"] = calls
    return loop.handle_stream_done({"choices": [{"message": message, "finish_reason": reason}]}, False)


def call(key="one", name="apply_features", args="{}"):
    return dict(id=key, type="function", function=dict(name=name, arguments=args))


def result(name="apply_features", value=None, key="one", **options):
    if value is None:
        value = GeometryResult("OK: Output", edited=name != "verify_geometry", target=TARGET, **options)
    return ToolExecution(name, "{}", key, "", value, value.startswith(("FAIL", "ERROR")))


@pytest.mark.parametrize("mode", ["auto", "tool_calling", "react"])
@pytest.mark.parametrize("tool", ["apply_features", "execute_code"])
def test_last_call_can_finish_from_a_fresh_live_review(mode, tool, monkeypatch):
    samples = []

    def measured(target, specs):
        samples.append(target)
        return target, [dict(status="pass", measured="ok") for _ in specs]

    monkeypatch.setattr(config, "MAX_ITERATIONS", 1)
    loop = loop_for(mode=mode, measure=measured)
    action = (reply(loop, f'<tool name="{tool}">\n{{"a":1}}\n</tool>') if mode == "react" else
              reply(loop, reason="tool_calls", calls=[call(name=tool)]))
    assert action.kind == Kind.EXECUTE_TOOLS
    end = loop.handle_tool_results([result(tool)])
    assert end.kind == Kind.FINISH and end.success and end.verified_count == 1
    assert samples == [TARGET, TARGET] and end.iterations == 1
    assert loop._controller.session.design_state["identity"] == "uid:2"


@pytest.mark.parametrize("suffix", [
    "导出为 STEP。", "显示底视图。", "给我截图。", "解释各个步骤。", "还要一个加强筋。",
    "加倒角。", "表面粗糙度 1.6。", "提供可修改的参数。", "Save a file.", "Report its volume.",
])
def test_matching_numbers_do_not_drop_the_rest_of_the_request(suffix):
    loop = loop_for(GOAL + suffix)
    assert loop.handle_tool_results([result()]).kind == Kind.CALL_LLM
    final = loop.handle_tool_results([result("verify_geometry", checked=[{"volume": 4104}])])
    assert final.kind == Kind.CALL_LLM
    assert not loop._controller.session.design_state


@pytest.mark.parametrize("case", ["capture", "changed", "unavailable", "unknown", "failed", "wrong_target"])
def test_preliminary_pass_does_not_skip_identity_or_final_comparison(case):
    times = []

    def measure(target, specs):
        if times and case == "unavailable":
            raise ReferenceError
        label = "Doc.Other" if times and case == "wrong_target" else target
        status = {"unknown": "unknown", "failed": "fail"}.get(case, "pass") if times else "pass"
        times.append(status)
        return label, [dict(status=status, measured="checked") for _ in specs]

    def capture(target):
        if case == "capture":
            raise ReferenceError
        return dict(target=target, identity="changed" if times and case == "changed" else "uid",
                    snapshot={"v": 1})

    loop = loop_for(measure=measure, capture=capture)
    end = loop.handle_tool_results([result()])
    assert end.kind == Kind.CALL_LLM or not end.success
    assert not loop._controller.session.design_state


def test_wait_for_entire_batch_and_never_treat_stdout_as_a_commit():
    loop = loop_for()
    execution = reply(loop, reason="tool_calls", calls=[call(), call("two", "verify_geometry")])
    assert execution.kind == Kind.EXECUTE_TOOLS
    mismatch = GeometryResult("ERROR: mismatch", failed=True, attempted=["volume"], target=TARGET)
    next_action = loop.handle_tool_results([result(), result("verify_geometry", mismatch, "two")])
    assert next_action.kind == Kind.CALL_LLM and loop.verification_notice[0] == "verification_incomplete"
    assert loop.handle_tool_results([result()]).kind == Kind.CALL_LLM
    final = loop.handle_tool_results([result("verify_geometry", checked=[{"volume": 4104}])])
    assert final.kind == Kind.FINISH and final.success and final.verified_count
    fake = loop_for()
    assert fake.handle_tool_results([result(value="OK: All checks passed.")]).kind == Kind.CALL_LLM
    assert not fake._controller.session.design_state


def test_a_warning_requires_a_further_review_even_with_a_passing_geometry_table():
    loop = loop_for()
    action = loop.handle_tool_results([result(warnings=True)])
    assert action.kind == Kind.CALL_LLM and not loop._controller.session.design_state
    assert loop.handle_tool_results([result("verify_geometry", checked=[{"solid_count": 1}])]).kind == Kind.CALL_LLM


def test_host_exception_pairs_calls_and_cancellation_wins_over_transport_error():
    loop = loop_for()
    reply(loop, reason="tool_calls", calls=[call()])
    assert not loop.abort("host error").success
    assert loop._controller.session.get_messages()[-1]["tool_call_id"] == "one"
    loop = loop_for()
    loop.request_stop()
    assert loop.handle_error("network").summary == "Stopped by user."


def test_steering_and_undo_invalidate_completion():
    loop = loop_for()
    loop.queue_steering("把高度改为 23")
    assert loop.handle_tool_results([result()]).kind == Kind.CALL_LLM
    assert not loop._controller.session.design_state
    loop = loop_for("modify the part")
    loop.handle_tool_results([result(), result("undo_last", "SUCCESS: restored", "two")])
    assert reply(loop, "Done.").kind == Kind.CALL_LLM
    assert "Done." not in str(loop._controller.session.get_messages())


@pytest.mark.parametrize("mode", ["auto", "react"])
def test_repeated_checks_stop_as_unconfirmed_and_new_evidence_resets_the_counter(mode):
    loop = loop_for(GOAL + "表面粗糙度1.6。", mode)
    assert loop.handle_tool_results([result()]).kind == Kind.CALL_LLM
    for size in (8, 8, 9, 9, 9):
        action = loop.handle_tool_results([result("verify_geometry", checked=[dict(size=[38, 12, size])])])
        if action.kind == Kind.FINISH:
            break
    assert loop.iteration == 6
    assert action.kind == Kind.FINISH and not action.success and action.summary == "design_stalled"
    assert loop.review.decision() == "unknown" and not loop._controller.session.design_state


def test_successful_rebuilds_without_new_kernel_evidence_stall_only_on_equivalent_results():
    state = {"target": TARGET, "identity": "uid:1", "snapshot": {"signature": [0]}}
    loop = loop_for(GOAL + "表面粗糙度1.6。", capture=lambda _: state.copy())
    for token in (10, 10, 12, 12):
        state["snapshot"] = dict(signature=[token])
        assert loop.handle_tool_results([result()]).kind == Kind.CALL_LLM
    action = loop.handle_tool_results([result()])
    assert action.kind == Kind.FINISH and action.summary == "design_stalled" and not action.success
    assert "unrecognized" in loop.review.report["gaps"]["reasons"]
    assert not loop.review.report["coverage"]["complete"]


def test_reordered_verification_with_unresolved_output_cannot_report_completion():
    loop = loop_for(GOAL + "随后导出 STEP")
    assert loop.handle_tool_results([result()]).kind == Kind.CALL_LLM
    for args in ("{}", '{"object":"Body"}', '{"document":"Doc","object":"Body"}'):
        ex = result("verify_geometry", GeometryResult("OK: measured", target=TARGET))
        ex.tool_args = args
        action = loop.handle_tool_results([ex])
    assert action.kind == Kind.FINISH and action.summary == "design_stalled" and not action.success
    gaps = loop.review.report["gaps"]
    assert "pending_output" in gaps["reasons"] and "export_step" in gaps["outputs"]
    assert not loop._controller.session.design_state


@pytest.mark.parametrize("resolved", [True, False])
def test_reread_after_transient_error_keeps_original_constraints(resolved):
    readings = []
    def measure(target, specs):
        readings.append(specs)
        if len(readings) == 1:
            raise RuntimeError("not available yet")
        return target, [dict(status="pass" if resolved else "fail", measured="kernel") for _ in specs]
    loop = loop_for(measure=measure)
    assert loop.handle_tool_results([result()]).kind == Kind.CALL_LLM
    assert loop._gaps()["retryable"]
    final = loop.handle_tool_results([result("verify_geometry", checked=[{"solid_count": 1}])])
    assert len(readings) >= 2 and all(items == readings[0] for items in readings)
    if resolved:
        assert final.kind == Kind.FINISH and final.success and final.verified_count == 1
    else:
        assert final.kind == Kind.CALL_LLM and loop._gaps()["repairable"]
        assert not loop._controller.session.design_state


@pytest.mark.parametrize("reason,calls", [
    ("length", [call()]), ("length", None), ("content_filter", None), ("stop", [call()]),
    ("tool_calls", []), ("tool_calls", [call(), call()]), ("tool_calls", [call(args="{")]),
])
def test_truncated_or_inconsistent_packets_never_commit_an_orphan_call(reason, calls):
    loop = loop_for("hello")
    end = reply(loop, "partial", reason, calls)
    assert end.kind == Kind.FINISH and not end.success
    assert not any("tool_calls" in m for m in loop._controller.session.get_messages())


def test_late_tool_request_after_local_cancel_is_not_written_to_history():
    loop = loop_for()
    loop.request_stop()
    end = reply(loop, "partial", "tool_calls", [call()])
    assert not end.success and end.summary == "Stopped by user."
    assert loop._controller.session.get_last_assistant_text() == "partial"
    assert not any("tool_calls" in m for m in loop._controller.session.get_messages())


@pytest.mark.parametrize("stop", [True, False])
def test_interrupted_batch_has_a_result_for_every_recorded_tool(stop):
    loop = loop_for()
    reply(loop, reason="tool_calls", calls=[call(), call("two", "verify_geometry")])
    if stop:
        loop.request_stop()
    end = loop.handle_tool_results([result()])
    assert not end.success and not loop._controller.session.design_state
    messages = json.loads(json.dumps(loop._controller.session.get_messages()))
    paired = [m for m in messages if m["role"] == "tool"]
    assert [m["tool_call_id"] for m in paired] == ["one", "two"]
    assert paired[-1]["content"].startswith("ERROR")
