"""Open-ended requests and declared functions. No online or FreeCAD claims here."""
from copy import deepcopy

import pytest

from agent.controller import AgentController
from agent.feature_drafts import DraftStore, Evaluation
from agent.feature_model import Rejection
from agent.intent_review import IntentReview
from agent.loop import AgentLoop, LoopActionKind
from agent.request_scope import read_only, requests_edit
from core.concept_checks import declared_checks
from core.design_action import creation_request
from core.design_requirements import classify_revision
from core.feature_plan import FeatureError
from core.session import ChatSession
from ui.concept_view import viewing_direction
from ui.intent_report import concept_lines, render_intent
from ui.report_state import summarize_report
from ui.theme import _LIGHT_COLORS


def loop_for(text, mode="auto"):
    loop = AgentLoop(AgentController(ChatSession()), "", mode)
    return loop, loop.start(text)


@pytest.mark.parametrize("text", [
    "画一个马克杯", "帮我做个能让手机斜靠的桌面支架", "给我设计一个摆件", "能帮我建个笔筒吗？",
    "我想要一个水壶", "我需要一盏小灯", "设计一把椅子", "我想画个几何造型", "帮忙弄个小玩意",
    "给我一只飞鸟", "来个东西", "model a geometric object", "Design me a desk lamp",
    "Could you please help me draw a shape?", "I would like a shelf", "I'd like a little robot",
])
@pytest.mark.parametrize("mode", ["auto", "react"])
def test_action_gates_do_not_depend_on_object_name_or_dimensions(text, mode):
    assert creation_request(text) and requests_edit(text)
    assert classify_revision(text) == "replace"
    loop, action = loop_for(text, mode)
    assert not action.extracting and loop.intent.concept
    assert "intent.openings" in action.messages[0]["content"]
    prose = {"choices": [{"message": {"content": "Finished."}, "finish_reason": "stop"}]}
    result = loop.handle_stream_done(prose, False)
    assert result.kind == LoopActionKind.CALL_LLM


@pytest.mark.parametrize("text", [
    "请只讨论设计，不要建模", "我想要一个设计，先别画", "请解释如何设计一个实体",
    "怎么画个灯？", "我只想知道怎么画个摆件", "做一个方案", "给我一份说明",
    "先不建模，帮我设计个方案", "Create a report", "How to make a structure?",
    "Can you explain how to model a toy?", "Design a shape, discussion only",
    "你能画什么？", "你能帮我建模吗？", "请画一个形体，先说明方案，等我确认再建模。",
    "只想看看你怎么做，不要生成实际模型", "先别动手，给我一个可行的思路",
    "Can you create 3D models?", "Draw a shape only after I approve.",
    "Create an object, but wait for my confirmation.", "What can you draw?",
])
def test_asking_for_advice_cannot_authorize_geometry(text):
    assert not creation_request(text) and not requests_edit(text) and read_only(text)
    loop, _ = loop_for(text)
    assert not loop.intent
    for tool in ("apply_features", "execute_code"):
        assert loop.tool_restriction(tool, "{}").startswith("ERROR: Read-only")


@pytest.mark.parametrize("text", [
    "能帮我设计一个小摆件吗？", "帮我画个物件可以吗？", "Could you please draw a shape?",
    "Can you build a sculpture?", "我想要个斜面物件，不用等我确认再建模。",
])
def test_a_polite_request_needs_no_extra_model_round_for_punctuation(text):
    loop, _ = loop_for(text)
    assert loop.intent and not loop.intent.needs_reply()


@pytest.mark.parametrize("text", [
    "能帮我画个摆件并说明理由吗？", "帮我做一个物件，为什么选这个尺寸？",
    "Could you draw a shape and explain the steps?", "Could you build a box and tell me how it works?",
    "设计一个物件，截图给我。", "做个几何体并列出设计假设",
])
def test_polite_creation_keeps_requested_explanations_and_deliverables(text):
    assert IntentReview(text).needs_reply()


def proposal(**extra):
    return dict(solids=1, assumptions=["按空间关系设计", "短边支承"], **extra)


def plan(depth=None):
    nodes = [
        dict(id="s", op="box", size=[30, 24, 18]),
        dict(id="tool", op="box", size=[24, 16, 14], origin=[3, 4, 4]),
        dict(id="well", op="cut", left="s", right="tool"),
        dict(id="rail", op="add_arch", input="well", axis="X", side="-Y", radius=1, span=18, gap=6),
    ]
    if depth:
        nodes.extend([
            dict(id="second", op="box", size=[8, 8, depth], origin=[11, 8, 0]),
            dict(id="trim", op="cut", left="rail", right="second"),
        ])
    return dict(nodes=nodes, output=nodes[-1]["id"])


def reviewed(p, **extra):
    review = IntentReview("给我设计一个物件")
    review.bind(dict(plan=p, intent=proposal(**extra)), None)
    return review


def test_assumptions_do_not_override_an_explicit_check_or_any_user_location():
    for text, kwargs in [
        ("画个长度30的物件", {}), ("做个开口朝+Z的物件", {}), ("Draw an object [image: test]", {}),
        ("新建一个物件 [mark] clicked", {}), ("Draw something", {"dimensional": True}),
    ]:
        review = IntentReview(text, **kwargs)
        assert not review.concept
        with pytest.raises(FeatureError):
            review.bind(dict(plan=plan(), intent=proposal()), None)
    review = IntentReview("画一个小物件")
    with pytest.raises(FeatureError):
        review.bind(dict(code="pass", intent=proposal()), None)
    with pytest.raises(FeatureError):
        review.bind(dict(plan=plan(), intent=proposal(checks=[])), None)
    explicit = [dict(kind="filled", at=[2, 3, 4], radius=1)]
    obj = reviewed(plan(), checks=explicit)
    assert not obj.derived and obj.brief.data["checks"] == explicit


def test_graph_hypotheses_are_frozen_before_building_and_survive_repair():
    c = plan()
    review = reviewed(c)
    assert review.derived and review.stage == "pending" and review.report()["intent"]["graph_checks"]
    before = review.brief.data
    assert before["solids"] == 1
    checks = before["checks"]
    assert {s["kind"] for s in checks} == {"sections", "material_path", "connected", "opening"}
    section, = [s for s in checks if s["kind"] == "sections"]
    assert section["clear"] == ["+Z", "-Z"] and section["at"] == [15, -3, 9]
    paths = [s for s in checks if s["kind"] == "material_path"]
    assert len(paths) == 2 and paths[0]["at"] != paths[1]["at"]
    opening, = [s for s in checks if s["kind"] == "opening"]
    assert opening["axis"] == "+Z" and opening["backed"] and opening["at"] == [15, 12, 11]
    c["nodes"][-1]["span"] = 16
    review.bind(dict(plan=c, intent=proposal()), None)
    assert review.brief.data == before and not review.readings
    changed = proposal(openings=[dict(node="well", kind="through", axis="+Z")])
    with pytest.raises(FeatureError, match="locked"):
        review.bind(dict(plan=c, intent=changed), None)


def test_blind_and_through_are_different_and_later_boolean_cannot_silently_drop_a_requirement():
    with pytest.raises(FeatureError) as err:
        reviewed(plan(4))
    assert err.value.diagnostic["code"] == "backing_removed"
    assert err.value.diagnostic["stage"] == "preflight"
    for kind in ("through", "recess"):
        review = reviewed(plan(4), openings=[dict(node="well", kind=kind, axis="+Z")])
        checks = review.brief.data["checks"]
        assert checks[0]["backed"] == (kind == "recess")
        assert any(s.get("clear") == ["-Z"] for s in checks) == (kind == "through")
        assert sum(s["kind"] == "material_path" for s in checks) == 2
        with pytest.raises(FeatureError):
            review.bind(dict(plan=plan(4), intent=proposal()), None)
    # A legitimate recess on the opposite side with material in between.
    checks = reviewed(plan(2)).brief.data["checks"]
    assert sum(s.get("backed") is True for s in checks) == 2
    assert sum(s["kind"] == "material_path" for s in checks) == 2


@pytest.mark.parametrize("value", [
    None, False, {}, [None], [{"kind": "through"}],
    [dict(node="typo", axis="+Z", kind="through")], [dict(node="well", axis="z", kind="through")],
    [dict(node="well", axis="+Z", kind="maybe")], [dict(node="well", axis="+Z", kind="recess")]*2,
    [dict(node="well", axis="+Z", kind="recess", verified=True)],
])
def test_invalid_functional_contract_cannot_disappear(value):
    with pytest.raises(FeatureError) as err:
        reviewed(plan(), openings=value)
    assert err.value.diagnostic["code"] == "invalid_opening"


def test_partial_profile_falls_back_to_authored_points_only_before_lock():
    p = dict(nodes=[dict(id="rot", op="revolve", plane="XZ", axis="V", angle=120,
                         profile=[[1, 0], [5, 0], [5, 4], [1, 4]])], output="rot")
    loop, _ = loop_for("设计一个形体")
    with pytest.raises(FeatureError) as err:
        loop.intent.bind(dict(plan=p, intent=proposal()), None)
    assert not loop.intent.brief and not loop.intent.automatic and not loop.intent.concept
    loop.drafts.reject(p, None, Evaluation(), err.value.diagnostic)
    assert loop.drafts.brief_pending
    tools = loop.prepare_llm_call().tools
    props = tools[0]["function"]["parameters"]["properties"]
    assert "checks" in props["intent"]["required"] and "plan" not in props
    loop.intent.bind(dict(plan=p, intent=proposal(checks=[dict(kind="filled", at=[2, 1, 2])])), None)
    assert not loop.intent.derived


def test_unknown_geometry_and_unused_parameters_do_not_lock_the_wrong_goal():
    for name in ("unused_parameter", "disconnected_join"):
        p = plan()
        if name == "unused_parameter":
            p["params"] = dict(orphan=8)
        else:
            p["nodes"][-1]["side"] = "+Z"  # both points in the removal
        review = IntentReview("帮我建个新物件")
        with pytest.raises(FeatureError) as exc:
            review.bind(dict(plan=p, intent=proposal()), None)
        assert exc.value.diagnostic["code"] == name
        assert not review.brief and not review.readings and review.preflight_failures == 1


def test_unbuilt_disjoint_plan_can_repair_both_brief_and_graph():
    broken = dict(nodes=[dict(id="a", op="box", size=[4, 5, 6]),
                         dict(id="b", op="box", size=[2, 3, 4], origin=[9, 0, 0]),
                         dict(id="c", op="union", left="a", right="b")], output="c")
    for notes in (proposal(), proposal(checks=[dict(kind="void", at="@missing")])):
        review = IntentReview("画一个东西")
        with pytest.raises(FeatureError) as exc:
            review.bind(dict(plan=broken, intent=notes), None)
        assert exc.value.diagnostic["join_gap"]["gap"] == 5
        drafts = DraftStore()
        drafts.reject(broken, None, Evaluation(), exc.value.diagnostic)
        assert not drafts.brief_pending and drafts.base
        assert "5 mm" in Rejection(exc.value, plan=broken, drafts=drafts)
    # A later bridge makes an intermediate two-body union legitimate.
    broken["nodes"].extend([dict(id="join", op="box", size=[10, 1, 2], origin=[1, 1, 1]),
                            dict(id="out", op="union", left="join", right="c")])
    broken["output"] = "out"
    assert declared_checks(broken, 1)


def test_translated_members_and_patterns_get_world_samples():
    p = plan()
    p["nodes"].append(dict(id="placed", op="translate", input="rail", offset=[9, 10, 20]))
    p["output"] = "placed"
    data = reviewed(p).brief.data["checks"]
    assert next(s["at"] for s in data if s["kind"] == "sections") == [24, 7, 29]
    assert next(s["at"] for s in data if s["kind"] == "opening") == [24, 22, 31]
    p = dict(nodes=[dict(id="s", op="box", size=[2, 2, 2]),
                    dict(id="p", op="linear_pattern", input="s", count=3, step=[7, 0, 0])], output="p")
    assert declared_checks(p, 3)[0]["at"] == "@p[0]"


def test_only_live_confirmed_geometry_gets_a_comparison_free_caption(monkeypatch):
    monkeypatch.setenv("CADAGENT_LANG", "zh")
    r = reviewed(plan())
    assert not concept_lines(r.report()["intent"])
    r.readings = [dict(spec={"kind": "solids", "count": 1}, status="pass", measured={"count": 1})]
    r.committed(dict(target="A.B", snapshot=dict(bounds={"X": [-3, 7], "Y": [-2, 6], "Z": [0, 18]})))
    report = r.report()
    assert summarize_report(report)["state"] == "partial"
    d = report["intent"]
    assert concept_lines(d) == ["外形 10 × 8 × 18 mm", "1 个实体"]
    assert "建模前" in render_intent(d, _LIGHT_COLORS)
    assert not concept_lines(dict(d, stage="stale"))
    assert not concept_lines(dict(d, readings=[{"status": "unknown"}]))
    assert len(concept_lines(dict(d, size_mm=[1, 2, float("nan")]))) == 1
    assert concept_lines(dict(d, assumptions=["x"*150])) == concept_lines(d)


def test_view_hint_reads_confirmed_directions_and_cannot_mutate_evidence():
    rows = [dict(status="pass", spec=s) for s in reviewed(plan()).brief.data["checks"]]
    before = deepcopy(rows)
    direction = viewing_direction(rows)
    assert direction[1] < 0 < direction[2]
    assert rows == before
    assert not viewing_direction([dict(status="unknown", spec={})])
    assert not viewing_direction([dict(status="pass", spec={"kind": "filled"})])


@pytest.mark.parametrize("axis", ["+X", "-X", "+Y", "-Y", "+Z", "-Z"])
def test_opposed_material_is_detected_before_freezing_and_both_corrections_are_possible(axis):
    index = "XYZ".index(axis[1])
    dims = [12] * 3
    dims[index] = 17
    start = [4] * 3
    start[index] = 0 if axis[0] == "-" else 3
    p = dict(nodes=[dict(id="stock", op="box", size=[20] * 3),
                    dict(id="tool", op="box", origin=start, size=dims),
                    dict(id="channel", op="cut", left="stock", right="tool")], output="channel")
    declared = dict(node="channel", kind="through", axis=axis)
    review = IntentReview("设计一个自由形体")
    args = dict(plan=p, intent=proposal(openings=[declared]))
    with pytest.raises(FeatureError, match="No geometry measured") as err:
        review.bind(deepcopy(args), None)
    info = err.value.diagnostic
    assert info["conflict"] == "blocked_reverse" and info["axis"] != axis
    assert info["sample"][index] == (18.5 if axis[0] == "-" else 1.5)
    assert info["stage"] == "preflight" and info["code"] == "opening_conflict"
    assert review.preflight_failures == 1 and not review.brief and not review.readings
    assert review.failures == 0 and not review.live
    drafts = DraftStore()
    drafts.reject(p, None, Evaluation(), info)
    assert drafts.base and not drafts.brief_pending and "corrected intent" in drafts.hint()
    with pytest.raises(FeatureError, match="latest draft"):
        drafts.resume({"base": "old"}, None)
    patch = {"base": drafts.base}
    for missing in (None, {}, proposal(openings=[]), proposal(openings=[dict(declared, node="other")])):
        with pytest.raises(FeatureError, match="Re-declare"):
            drafts.revised_opening(patch, missing)
    same, _ = drafts.resume(patch, None)
    correction = proposal(openings=[dict(declared, kind="recess")])
    assert drafts.revised_opening(patch, correction)["kind"] == "recess" and same == p
    review.bind(dict(plan=same, intent=correction), None)
    opening, = [s for s in review.brief.data["checks"] if s["kind"] == "opening"]
    assert opening["backed"] and opening["axis"] == axis
    with pytest.raises(FeatureError, match="locked"):
        review.bind(deepcopy(args), None)
    # A through passage can instead be preserved, with a real geometry change.
    moved, _ = drafts.resume(dict(patch, edits=[
        dict(node="tool", path=f"size[{index}]", value=20),
        dict(node="tool", path=f"origin[{index}]", value=0)]), None)
    fixed = reviewed(moved, openings=[declared])
    opening, = [s for s in fixed.brief.data["checks"] if s["kind"] == "opening"]
    reverse, = [s for s in fixed.brief.data["checks"] if s["kind"] == "sections"]
    assert not opening["backed"] and reverse["clear"] == [info["axis"]]
    assert p == same and moved != same


def test_declared_exit_is_checked_on_the_whole_plan_but_does_not_replace_a_user_check():
    with pytest.raises(FeatureError) as err:
        reviewed(plan(), openings=[dict(node="well", kind="recess", axis="-Z")])
    assert err.value.diagnostic["conflict"] == "blocked_exit"
    # A literal check is still frozen even if it will fail. It is not an inferred opening.
    explicit = dict(kind="sections", at=[15, 12, 11], clear=["-Z"], material=[])
    authored = reviewed(plan(), checks=[explicit])
    assert authored.brief.data["checks"] == [explicit]
    draft = DraftStore()
    draft.reject(plan(), None, Evaluation(), dict(code="invalid_value"))
    with pytest.raises(FeatureError, match="Change 1"):
        draft.resume(dict(base=draft.base), None)


@pytest.mark.parametrize("request_text", [
    "设计一个有通孔的形体", "做一个必须贯通的切口", "Design a shape with a through hole",
    "创建一个带盲孔的物件", "Design a part with a blind pocket",
])
def test_explicit_access_does_not_enter_reconsideration(request_text):
    review = IntentReview(request_text)
    assert review.concept
    args = dict(plan=plan(), intent=proposal(openings=[dict(node="well", kind="through", axis="+Z")]))
    review.bind(args, None)
    assert not review.preflight_failures
    assert any(s.get("clear") == ["-Z"] for s in review.brief.data["checks"])
    with pytest.raises(FeatureError, match="locked"):
        review.bind(dict(plan=plan(), intent=proposal(
            openings=[dict(node="well", kind="recess", axis="+Z")])), None)
