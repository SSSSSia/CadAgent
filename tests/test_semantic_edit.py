"""Semantic dispatch is always gated by the active plan and fresh evidence."""
from copy import deepcopy
import json

import pytest

from agent import semantic_edit
from agent.controller import AgentController
from agent.design_review import DesignReview
from agent.loop import AgentLoop, LoopActionKind as Kind, ToolExecution
from agent.verification import GeometryResult
from core.requirement_coverage import explicit_group_edit
from core.session import ChatSession


REQUEST = "只把宽改为18，其他保持不变"
TARGET = "Work.Item"
PLAN = {
    "params": {"width": 44, "v": 5},
    "nodes": [
        dict(op="box", id="raw", size=["$width", {"terms": {"v": 2}, "offset": 4}, 6], anchor="center"),
        dict(op="translate", id="final", input="raw", offset=[3, 0, 0]),
    ],
    "output": "final",
}


def baseline(width=14):
    snapshot = dict(bounds={"X": [-19, 25], "Y": [-width/2, width/2], "Z": [-3, 3]},
                    volume=44*width*6, holes=[], hole_count=0, solid_count=1,
                    outer=[], unsupported=[], signature=[5, width])
    return dict(target=TARGET, identity="u:3", snapshot=snapshot)


def measure(target, specs):
    return target, [dict(status="pass", measured="host reading") for _ in specs]


def test_single_extent_maps_by_axis_anchor_and_expression_not_name():
    review = DesignReview(REQUEST, measure, capture=lambda _: baseline())
    original = deepcopy(PLAN)
    assert semantic_edit.protected_patch(review, PLAN) == {"v": 7}
    assert PLAN == original
    assert not review.target and not review.report and not review.local_changes


@pytest.mark.parametrize("extra", ["，并导出 STEP", "，改完后绕中心旋转", "，标记 A", "，给出建议"])
def test_extra_work_never_disappears_into_a_local_change(extra):
    review = DesignReview(REQUEST + extra, measure, capture=lambda _: baseline())
    assert semantic_edit.protected_patch(review, PLAN) is None


@pytest.mark.parametrize("alter", ["stale", "unsupported", "wrong_envelope", "same", "rejected", "unknown"])
def test_only_edit_a_coherent_unambiguous_baseline(alter):
    state = baseline()
    review = DesignReview(REQUEST, measure, capture=lambda _: state)
    if alter == "stale":
        review.conflict = True
    elif alter == "unsupported":
        state["snapshot"]["unsupported"] = ["unmeasurable"]
    elif alter == "wrong_envelope":
        state.update(baseline(15))
    elif alter == "same":
        review.changes[0]["value"] = 14
    elif alter == "rejected":
        review.rejected = {"restored": True}
    else:
        review.collecting = True
    assert semantic_edit.protected_patch(review, PLAN) is None


@pytest.mark.parametrize("quantity", ["两", "2", "二"])
def test_whole_group_is_resolved_against_measured_count(quantity):
    before = {"holes": [{"through": True}, {"through": True}], "unsupported": []}
    text = f"只把{quantity}个通孔的直径改为 0.8 cm，其余保持不变。"
    group = explicit_group_edit(text, before)
    assert group and group["count"] == 2 and group["diameter"] == 8
    for other in (True, None):
        assert not explicit_group_edit(text, {**before, "holes": before["holes"] + [{"through": other}]})
    assert not explicit_group_edit(text + "再展示底面。", before)
    assert not explicit_group_edit(text.replace("直径", "深度"), before)
    assert not explicit_group_edit(text, dict(before, unsupported=["uncertain"]))
    for invalid in ("8 mm³", "1e500", "-3", "0", "4 mm 或 5 mm"):
        assert not explicit_group_edit(text.replace("0.8 cm", invalid), before)


def new_loop(monkeypatch, *, identity="u:3", mode="auto", tools=None):
    from agent import feature_model
    live = [baseline()]
    def state(doc):
        return dict(target=TARGET, identity=identity, plan=PLAN, record="original")
    monkeypatch.setattr(semantic_edit, "current_shape", lambda target: (object(), TARGET, object()))
    monkeypatch.setattr(feature_model, "editor_state", state)
    loop = AgentLoop(AgentController(ChatSession()), "", mode, available_tools=tools,
                     capture=lambda _: live[0], measure=measure)
    return loop, live


@pytest.mark.parametrize("mode", ["auto", "react", "tool_calling"])
def test_resolved_edit_uses_normal_review_and_never_sends_or_invents_tool_history(monkeypatch, mode):
    loop, live = new_loop(monkeypatch, mode=mode)
    action = loop.start(REQUEST)
    assert action.kind == Kind.EXECUTE_TOOLS and loop.local_edit and loop.review.edit_record == "original"
    fn = action.tool_calls[0]["function"]
    assert fn["name"] == "apply_features" and json.loads(fn["arguments"]) == {"changes": {"v": 7}}
    live[0] = baseline(18)
    value = GeometryResult("OK: result", edited=True, target=TARGET)
    result = loop.handle_tool_results([ToolExecution("apply_features", fn["arguments"], "local", "", value, False)])
    assert result.kind == Kind.FINISH and result.success and result.verified_count
    assert loop.iteration == loop.budget.calls == 0
    assert loop.review.report["gaps"]["reasons"] == []
    session = loop._controller.session
    assert session.design_state["revision"] == 1
    assert [m["role"] for m in session.get_messages()] == ["system", "user"]


@pytest.mark.parametrize("case", ["plain_text", "failed", "warning", "stale", "steering"])
def test_no_fallback_or_automatic_acceptance_after_uncertain_local_execution(monkeypatch, case):
    loop, live = new_loop(monkeypatch)
    assert loop.start(REQUEST).kind == Kind.EXECUTE_TOOLS
    live[0] = baseline(18)
    value = GeometryResult("OK: result", edited=True, target=TARGET, warnings=case == "warning")
    if case == "plain_text":
        value = "OK: all checks passed"
    if case == "failed":
        value = "ERROR: stale graph"
    if case == "stale":
        live[0]["identity"] = "other:2"
    if case == "steering":
        assert loop.queue_steering("改为19")
    result = loop.handle_tool_results([ToolExecution("apply_features", "{}", "local", "", value, case == "failed")])
    assert result.kind == Kind.FINISH and not result.success
    assert not loop._controller.session.design_state and loop.budget.calls == 0
    if loop.review.report:
        assert not loop.review.report["coverage"]["complete"]


@pytest.mark.parametrize("settings", [{"identity": "other:2"}, {"tools": {"verify_geometry"}}])
def test_nonmatching_target_or_missing_capability_does_not_dispatch(monkeypatch, settings):
    loop, _ = new_loop(monkeypatch, **settings)
    assert loop.start(REQUEST).kind == Kind.CALL_LLM and not loop.local_edit
