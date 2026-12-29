"""Functional hypotheses remain distinct from measured shape evidence."""
from __future__ import annotations

from copy import deepcopy

import pytest

from agent.feature_drafts import DraftStore, Evaluation
from agent.intent_review import IntentReview
from core.design_intent import DesignBrief, explicit_relations, intent_schema
from core.feature_bindings import bindings, compile_submission
from core.feature_plan import FeatureError, compile_plan
from core.native_plan import native_steps
from core.witness_regions import Regions
from ui.intent_report import render_intent
from ui.process_graph import features
from ui.theme import _LIGHT_COLORS


def graph(top=20):
    return dict(nodes=[
        dict(id="stock", op="box", size=[24, 30, 16], origin=[-8, 11, 4]),
        dict(id="tool", op="box", size=[12, 18, top], origin=[-2, 17, 6]),
        dict(id="out", op="cut", left="stock", right="tool", keep_clear=True)], output="out")


def intent(*checks):
    return dict(solids=1, assumptions=[], checks=list(checks))


def brief(*checks, plan=None, request="Make"):
    return DesignBrief.freeze(request, [], intent(*checks), plan=plan)


@pytest.mark.parametrize("text,axis,present", [
    ("沿 +Z 开口，底部保留材料", "+Z", True), ("沿 -Y 开口，反向保留一层材料", "-Y", True),
    ("沿 +X 开口，保留底部", "+X", False), ("沿 +Z 开口，不要保留底部", "+Z", False),
    ("Opening along +Z with a solid floor", "+Z", True), ("Opening on -Z with a back wall", "-Z", True),
    ("Opening on -Z with a solid floor", "-Z", False),
    ("沿 +Z 开口，保留底部，开口改为 -Y", "-Y", False),
    ("沿 +X 开口，沿 +Z 开口，底部保留材料", "+Z", False),
])
def test_one_oriented_positive_relation_only(text, axis, present):
    spec, = (s for _, s in explicit_relations(text) if s["axis"] == axis)
    assert spec.get("backed", False) is present


def test_host_backing_is_immutable_and_user_sourced():
    request = "从 (4,26,12) 沿 +Z 开口，底部保留材料"
    probe = dict(kind="opening", axis="+Z")
    b = brief(probe, plan=graph(), request=request)
    assert b.data["checks"] == [dict(probe, backed=True, at=[4, 26, 12])]
    assert "底部保留材料" in b.sources and "backed" not in probe
    with pytest.raises(FeatureError, match="Missing"):
        brief(dict(probe, backed=False), plan=graph(), request=request)
    with pytest.raises(FeatureError, match="Conflicting"):
        brief(probe, dict(kind="sections", at=[4, 26, 12], material=[], clear=["-Z"]),
              plan=graph(), request=request)
    with pytest.raises(FeatureError, match="boolean"):
        brief(dict(probe, backed=1), plan=graph())


def test_access_to_exterior_cannot_be_replaced_by_an_air_sample_or_seal():
    for text in ("创建空腔与外界连通", "Make a cavity connected to the outside"):
        for kind in ("void", "sealed_void"):
            with pytest.raises(FeatureError, match="open_void"):
                brief(dict(kind=kind, at=[0, 0, 0]), request=text)
    with pytest.raises(FeatureError, match="conflict"):
        brief(dict(kind="open_void", at=[1, 2, 3]), dict(kind="sealed_void", at=[1, 2, 3]))


def test_predicted_exit_is_a_preflight_only_and_does_not_rewrite_the_plan(monkeypatch):
    monkeypatch.setenv("CADAGENT_LANG", "zh")
    plan = graph()
    idea = intent(dict(kind="sealed_void"))
    review = IntentReview("Create hollow geometry")
    with pytest.raises(FeatureError, match="predicts") as err:
        review.bind(dict(plan=plan, intent=idea), None)
    assert err.value.diagnostic["intent_issue"] == "predicted_open"
    assert not review.brief and not review.readings
    assert "方案预判" in render_intent(review.report()["intent"], _LIGHT_COLORS)
    assert plan == graph() and idea["checks"] == [dict(kind="sealed_void")]
    review.bind(dict(plan=plan, intent=intent(dict(kind="open_void"))), None)
    assert review.brief.data["checks"][0]["kind"] == "open_void"
    with pytest.raises(FeatureError, match="locked"):
        review.bind(dict(plan=plan, intent=idea), None)
    for request in ("Make a sealed cavity", "创建密闭空腔", "外界与内部隔绝"):
        assert brief(dict(kind="sealed_void"), plan=plan, request=request).witnesses
    # A thin positive cap must not be skipped by the analytic predictor.
    assert brief(dict(kind="sealed_void"), plan=graph(13.999)).witnesses
    limited = Regions(plan)
    limited.work = 200_000
    assert limited.predicted_exit([4, 26, 12]) is None


@pytest.mark.parametrize("point", [[4, 26, 12], "@tool", "auto"])
def test_access_does_not_require_an_extra_straight_port(point, monkeypatch):
    monkeypatch.setenv("CADAGENT_LANG", "zh")
    plan = graph()
    opening = dict(kind="opening", axis="-X", at=point)
    access = dict(kind="open_void", at=point)
    review = IntentReview("创建内腔与外界相通的单一实体")
    with pytest.raises(FeatureError, match="planned material") as exc:
        review.bind(dict(plan=plan, intent=intent(access, opening)), None)
    assert exc.value.diagnostic["intent_issue"] == "route_conflict"
    assert not review.brief and not review.readings and plan == graph()
    assert "直线开口" in render_intent(review.report()["intent"], _LIGHT_COLORS)
    with pytest.raises(FeatureError, match="Missing requested"):
        review.bind(dict(plan=plan, intent=intent(dict(kind="void", at=point))), None)
    # A compatible extra check still has to be preserved and measured.
    clear = dict(opening, axis="+Z")
    review.bind(dict(plan=plan, intent=intent(access, clear)), None)
    assert len(review.brief.data["checks"]) == 2
    with pytest.raises(FeatureError, match="locked"):
        review.bind(dict(plan=plan, intent=intent(access)), None)
    assert len(review.brief.data["checks"]) == 2


@pytest.mark.parametrize("request_text", [
    "内腔与外界连通，沿 -X 开口", "内腔与外界相通，要求一直线通道",
    "Make a cavity connected to the exterior with a straight exit",
    "Make a cavity connected to the outside and an opening on -X",
])
def test_requested_openings_remain_hard_geometry_obligations(request_text):
    probe = dict(kind="opening", at=[4, 26, 12], axis="-X")
    access = dict(kind="open_void", at=probe["at"])
    b = brief(access, probe, plan=graph(), request=request_text)
    assert b.data["checks"] == [access, probe]


def test_prediction_is_bounded_and_works_in_the_output_frame():
    p = graph(13.999)
    p["nodes"].append(dict(id="moved", op="translate", input="out", offset=[10, -20, -14]))
    p["output"] = "moved"
    r = Regions(p)
    at = [14, 6, -2]
    for sign in "+-":
        for key in "XYZ":
            barrier = r.predicted_barrier(at, sign + key)
            assert barrier and r._margin(r.output, barrier) > 1e-4
            assert (barrier["XYZ".index(key)] > at["XYZ".index(key)]) == (sign == "+")
    assert at == [14, 6, -2] and r.predicted_barrier([0]*3, "+X") is None
    r.work = 200_000
    assert r.predicted_barrier(at, "+Z") is None
    # A B-rep-only declaration cannot be rejected based on a missing graph.
    assert brief(dict(kind="open_void", at=at), dict(kind="opening", at=at, axis="-Z"),
                 request="Make a cavity connected to the outside").data["solids"] == 1


def test_straight_paths_need_separate_ends_and_preserve_the_full_radius():
    p = dict(kind="clear_path", at="@tool.min.Y", to="@tool.max.Y", radius=2)
    spec, = brief(p, plan=graph()).data["checks"]
    assert spec["at"][1] < 26 < spec["to"][1] and spec["radius"] == 2
    with pytest.raises(FeatureError, match="two ends"):
        brief(dict(kind="clear_path"), plan=graph())
    with pytest.raises(FeatureError, match="distinct endpoints"):
        brief(dict(kind="material_path", at=[0]*3, to=[0]*3))
    schema = intent_schema(features=True, automatic=True)["properties"]["checks"]["items"]["anyOf"]
    kinds = {k: set(row["required"]) for row in schema for k in row["properties"]["kind"]["enum"]}
    assert kinds["clear_path"] == {"kind", "at", "to"} and kinds["material_path"] == {"kind"}


@pytest.mark.parametrize("other", [
    dict(kind="void", at=[0, 0, .5], radius=.25),
    dict(kind="clear_path", at=[0, -8, .4], to=[0, 8, .4]),
    dict(kind="clear_path", at=[-2, 0, .3], to=[2, 0, .3]),
    dict(kind="opening", axis="+Z", at=[0, 0, -7]),
])
def test_path_opposing_witness_conflicts_apply_in_both_orders(other):
    route = dict(kind="material_path", at=[-8, 0, 0], to=[8, 0, 0], radius=.6)
    for a, b in ((other, route), (route, other)):
        with pytest.raises(FeatureError, match="crosses"):
            brief(a, b)
    assert brief(route, dict(kind="clear_path", at=[0, -8, 1], to=[0, 8, 1], radius=.4))


@pytest.mark.parametrize("flag", [1, 0, "false", None, [], {}])
def test_cut_boolean_not_a_scalar_or_expression(flag):
    p = graph()
    p["nodes"][-1]["keep_clear"] = flag
    with pytest.raises(FeatureError, match="boolean"):
        compile_plan(p)


def test_cut_keeps_its_identity_across_protected_edits_and_never_flattens():
    p = graph()
    assert not any(r["path"] == "keep_clear" for r in bindings(p))
    assert ("keep_clear", "True") in features(p)["out"].values
    with pytest.raises(FeatureError, match="cannot preserve"):
        native_steps(p)
    for edit in (dict(keep_clear=False), dict(left="tool", right="stock")):
        other = deepcopy(p)
        other["nodes"][-1].update(edit)
        with pytest.raises(FeatureError, match="protected cut"):
            compile_submission(other, preserve=p)
    assert compile_submission(graph(12), preserve=p)[-1]["keep_clear"]


def test_repair_ticket_guards_validated_cut_even_without_a_passing_point():
    p = graph()
    drafts = DraftStore()
    evaluation = Evaluation(nodes=compile_plan(p))
    drafts.reject(p, None, evaluation, dict(code="clearance_refilled"))
    assert drafts.protects(None)
    for path, value in (("keep_clear", False), ("keep_clear", None), ("left", "tool")):
        with pytest.raises(FeatureError, match="protected cut"):
            drafts.resume(dict(base=drafts.base, edits=[dict(node="out", path=path, value=value)]), None)
    for foreign in (None, {}, dict(nodes=[])):
        with pytest.raises(FeatureError, match="protected cut"):
            drafts.guard(foreign, None)
    plan, trial = drafts.resume(dict(base=drafts.base, edits=[
        dict(node="tool", path="origin[0]", value=0)]), None)
    assert plan["nodes"][1]["origin"][0] == 0 and trial is not evaluation
    assert plan["nodes"][-1]["keep_clear"] and p == graph()


def test_unbuilt_plan_faults_have_a_separate_bounded_retry_budget():
    from agent.controller import AgentController
    from agent.loop import AgentLoop, ToolExecution
    from core.session import ChatSession
    loop = AgentLoop(AgentController(ChatSession()), "")
    loop.start("创建沿+Z开口的实体")
    review = loop.intent
    for x in (50, 52, 54):
        p = graph()
        p["nodes"][1]["origin"][0] = x
        with pytest.raises(FeatureError) as error:
            review.bind(dict(plan=p, intent=intent(dict(kind="opening", axis="+Z"))), None)
        assert error.value.diagnostic["code"] == "empty_cut"
        assert not review.invalid_issue and not review.failures and not review.brief
    assert review.preflight_failures == 3
    final = loop.handle_tool_results([ToolExecution("apply_features", "{}", "x", "", "ERROR: failed", True)])
    assert not final.success and final.summary == "preflight_limit"


def test_display_retains_uncertainty_and_escapes_cut_names(monkeypatch):
    monkeypatch.setenv("CADAGENT_LANG", "zh")
    reading = dict(spec=dict(kind="opening", at=[0, 0, 0], axis="+X", backed=True),
                   status="unknown", measured=dict(back_axis="-X", back_material=2, reason="disjoint_walls"))
    data = dict(stage="candidate", readings=[reading], clearances=[
        dict(source="<tool>", instance=1, removed_mm3=75, refilled_mm3=0)])
    html = render_intent(data, _LIGHT_COLORS)
    assert "无法确认底和侧壁" in html and "75 mm³" in html and "回填 0 mm³" in html
    assert "<tool>" not in html and "&lt;tool&gt;" in html
