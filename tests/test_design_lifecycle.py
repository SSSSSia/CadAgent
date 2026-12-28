"""Regression cases for cross-turn evidence and late messages."""
import json

import pytest

from agent.controller import AgentController
from agent.loop import AgentLoop, LoopActionKind, ToolExecution
from agent.verification import GeometryResult
from core.session import ChatSession


def respond(loop, text="Everything verified.", **fields):
    return loop.handle_stream_done({"choices": [{
        "message": {"content": text, **fields}, "finish_reason": "stop",
    }]}, False)


def result(loop, item):
    tool = "execute_code" if item.edited else "verify_geometry"
    return loop.handle_tool_results([ToolExecution(tool, "{}", "t", "", item, False)])


def edit(loop):
    return result(loop, GeometryResult("OK: edit", edited=True, target="Doc.Body"))


def new_loop(session=None, mode="auto", **kwargs):
    return AgentLoop(AgentController(session or ChatSession()), "", mode, **kwargs)


def measure(target, specs):
    return target, [dict(status="pass", measured="ok") for _ in specs]


@pytest.mark.parametrize("mode", ["auto", "react", "tool_calling"])
def test_new_requirements_in_flight_invalidate_both_text_and_tool_response(mode):
    session = ChatSession()
    loop = new_loop(session, mode, measure=measure)
    loop.start("创建长60宽40高8的实体")
    edit(loop)
    loop.queue_steering("把宽改为50")
    action = respond(loop)
    assert action.kind == LoopActionKind.CALL_LLM
    assert action.messages[-1]["content"] == "把宽改为50"
    assert "Everything verified" not in str(session.get_messages())
    assert next(s for s in loop.review.requirements.rows if s["axis"] == "Y")["value"] == 50
    assert loop.review.revision == 2
    loop.queue_steering("只展示底视图，不要修改模型")
    stale = respond(loop, "outdated", tool_calls=[{"function": {"name": "execute_code"}}])
    assert stale.kind == LoopActionKind.CALL_LLM
    assert loop.tool_restriction("execute_code", "{}")
    assert "outdated" not in str(session.get_messages())


def test_read_only_confirmation_requires_evidence_and_compares_original_fields():
    calls = []

    def mismatch(target, specs):
        calls.append(specs)
        return target, [dict(status="fail" if s["axis"] == "Y" else "pass", measured="40 mm")
                        for s in specs]

    loop = new_loop(measure=mismatch)
    loop.start("请只核对尺寸是否为60×50×8，不要修改模型")
    retry = respond(loop)
    assert retry.kind == LoopActionKind.CALL_LLM and "verify_geometry" in retry.messages[-1]["content"]
    assert "execute_code" not in retry.messages[-1]["content"]
    result(loop, GeometryResult("OK: measured", checked=[{"solid_count": 1}], target="Doc.Body"))
    end = respond(loop)
    assert not end.success and end.kind == LoopActionKind.FINISH
    assert [s["value"] for s in calls[-1]] == [60, 50, 8]
    assert "Everything verified" not in str(loop._controller.session.get_messages())


def test_printout_or_repeated_claim_cannot_close_explicit_check():
    loop = new_loop()
    if loop.start("核对当前尺寸是不是长20宽30高5").extracting:
        respond(loop, "[]")
    assert loop.tool_restriction("execute_code", "{}")
    result(loop, GeometryResult("OK: stdout", target=""))
    for _ in range(3):
        end = respond(loop)
    assert not end.success and end.kind == LoopActionKind.FINISH


def test_only_latest_live_design_inherits_and_replaces_one_axis():
    session = ChatSession()
    baseline = {"target": "Doc.Body", "identity": "uid:1", "snapshot": {"v": 1}}

    def reader(target):
        return dict(baseline)

    loop = new_loop(session, measure=measure, capture=reader)
    loop.start("创建长60宽40高8的实体")
    edit(loop)
    assert respond(loop).success
    session = ChatSession.from_dict(json.loads(json.dumps(session.to_dict())))
    assert session.design_state["revision"] == 1
    second = new_loop(session, measure=measure, capture=reader)
    second.start("把宽改为50")
    specs = second.review.requirements.rows
    assert {s["axis"]: s["value"] for s in specs} == {"X": 60, "Y": 50, "Z": 8}
    assert {s["axis"] for s in specs if s.get("inherited")} == {"X", "Z"}
    assert second.review.revision == 2
    assert session.design_state["revision"] == 1
    replacement = new_loop(session, measure=measure, capture=reader)
    replacement.start("替换为长10宽4高3的零件")
    assert not any(s.get("inherited") for s in replacement.review.requirements.rows)
    assert [s["value"] for s in replacement.review.requirements.rows] == [10, 4, 3]


@pytest.mark.parametrize("change", [{"identity": "other:1"}, {"snapshot": {"v": 2}}])
def test_external_edit_and_reused_object_name_block_inheritance(change):
    session = ChatSession()
    baseline = {"target": "Doc.Body", "identity": "uid:1", "snapshot": {"v": 1}}
    loop = new_loop(session, measure=measure, capture=lambda target: dict(baseline))
    loop.start("创建长60宽40高8的实体")
    edit(loop)
    assert respond(loop).success
    again = new_loop(session, measure=measure, capture=lambda target: {**baseline, **change})
    end = again.start("只把宽改为50，其他不变")
    assert end.kind == LoopActionKind.FINISH and not end.success and end.summary == "design_conflict"
    assert session.design_state["revision"] == 1


def test_capture_failure_and_unconfirmed_rollback_do_not_advance_revision():
    def unavailable(target):
        raise ReferenceError("object unavailable")

    session = ChatSession()
    loop = new_loop(session, measure=measure, capture=unavailable)
    loop.start("创建长60宽40高8的实体")
    edit(loop)
    assert respond(loop).summary == "design_unknown" and not session.design_state
    saved = {"target": "Doc.Body", "identity": "uid:1", "snapshot": {"v": 1}}
    loop = new_loop(session, measure=measure, capture=lambda target: saved)
    loop.start("创建长60宽40高8的实体")
    edit(loop)
    assert respond(loop).success
    loop = new_loop(session, measure=measure, capture=lambda target: saved)
    loop.start("把宽改为50")
    loop.review.rolled_back({"rows": [{"status": "fail"}]}, "rollback failed")
    end = loop.prepare_llm_call()
    assert end.summary == "design_restore_failed" and not end.success
    assert not loop.review.report["restored"] and session.design_state["revision"] == 1


def test_retained_bore_qualifiers_survive_rewording_and_ambiguous_changes_are_unknown():
    from agent.design_state import merge_targets, previous_constraints, remove_targets, to_state

    old = dict(kind="bore_group", source="中心通孔直径6", diameter=6, through=True, centered=True)
    new = dict(kind="bore_group", source="孔径改为8", diameter=8)
    merged = merge_targets([old], [dict(new)], "孔径改为8")
    restored = previous_constraints(to_state(2, merged.rows, {}))
    assert restored == [dict(old, diameter=8, source=new["source"], inherited=True)]
    other = dict(kind="bore_group", source="盲孔直径8", diameter=8, through=False)
    # Matching the desired new diameter does not identify the intended old hole.
    assert merge_targets([old, other], [new], "孔径改为8").incomplete
    assert not remove_targets("删除中心孔", [old, dict(old, diameter=8)])
    assert not remove_targets("不要删除中心通孔", [old])
    assert not remove_targets("删除中心盲孔", [old])
    retained, selector = remove_targets("只删除中心通孔，其他保持不变", [old, other])
    assert retained == [other] and selector["through"]


def test_candidate_binding_cannot_leak_into_a_later_call():
    from agent.document_edit import current_review, reviewing

    token = object()
    assert current_review() is None
    with pytest.raises(RuntimeError), reviewing(token):
        assert current_review() is token
        with reviewing(None):
            assert current_review() is None
        assert current_review() is token
        raise RuntimeError("interrupted")
    assert current_review() is None
