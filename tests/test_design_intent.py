"""Data provenance, model protocols and display-only reports. No CAD mocks as evidence."""
from __future__ import annotations

from copy import deepcopy
import json

import pytest

from agent.controller import AgentController
from agent.document_edit import current_intent, reviewing
from agent.intent_review import IntentReview
from agent.loop import AgentLoop, ToolExecution
from agent.request_context import wire_tools
from core.design_intent import DesignBrief, GUIDE, intent_schema, needs_intent
from core.feature_plan import FeatureError
from core.feature_request import decode_request
from core.session import ChatSession
from core.spatial_checks import measure_spatial
from ui.design_report import render_design_report
from ui.report_state import summarize_report
from ui.theme import _LIGHT_COLORS


def brief():
    return dict(assumptions=["<a>choose dimensions</a>"], solids=1, checks=[
        dict(kind="opening", at=[10, 9, 8], radius=4, axis="+Y", node="cutter"),
        dict(kind="filled", at=[10, 2, 8], radius=1),
    ])


def test_frozen_sources_cannot_come_from_tool_or_mutable_state():
    raw = brief()
    rows = [{"kind": "extent", "source": "宽18"}, {"kind": "unknown", "source": "创建"},
            {"kind": "extent", "source": "建议高20"}]
    b = DesignBrief.freeze("创建宽18，开口朝+Y", rows, raw)
    assert b.sources == ("宽18", "开口朝+Y")
    assert "choose dimensions" not in b.context() and "cutter" not in b.context()
    raw["checks"].clear()
    b.data["assumptions"].clear()
    assert b.data == brief()
    assert "choose dimensions" not in GUIDE
    assert intent_schema()["additionalProperties"] is False


@pytest.mark.parametrize("change", [
    {"solids": True}, {"solids": 0}, {"solids": 65}, {"solids": 1.0},
    {"assumptions": "choices"}, {"assumptions": [""]}, {"assumptions": ["\n"]},
    {"assumptions": ["a" * 161]}, {"assumptions": ["test"] * 9},
    {"checks": []}, {"checks": [None]}, {"checks": [{}]}, {"checks": brief()["checks"] * 8},
    {"checks": brief()["checks"] * 2}, {"request": "change goals"}, {"passed": True},
    {"user": ["confirmed"]}, {"sources": ["quoted text"]}, {"measurements": [1]},
])
def test_bad_envelope_rejected(change):
    with pytest.raises(FeatureError):
        DesignBrief.freeze("draw", [], {**brief(), **change})


@pytest.mark.parametrize("change", [
    {"radius": True}, {"radius": 0}, {"radius": 1e-6}, {"radius": -1},
    {"radius": float("nan")}, {"radius": 1e999}, {"radius": 10**400},
    {"at": [1, 2]}, {"at": [1, 2, True]}, {"at": ["$x", 1, 2]},
    {"axis": "Y"}, {"axis": ["+Y"]}, {"node": "bad.id"}, {"node": "<tag>"},
    {"status": "pass"}, {"kind": []}, {"kind": "custom"}, {"kind": "void"},
])
def test_invalid_probes_never_reach_kernel(change):
    raw = brief()
    raw["checks"][0].update(change)
    with pytest.raises(FeatureError) as exc:
        DesignBrief.freeze("render", [], raw)
    assert exc.value.diagnostic["path"] == "intent.checks[0]"


@pytest.mark.parametrize("probe", [
    dict(kind="bounds", min=[1, 2, 3], max=[2, 2, 4]),
    dict(kind="connected", at=[0, 0, 0], to=[0, 0, 1], radius=1),
    dict(kind="separated", at=[0, 0, 0], to=[0, 0, 5], radius=1, gap=1),
])
def test_degenerate_or_contradictory_constraints(probe):
    with pytest.raises(FeatureError):
        DesignBrief.freeze("draw", [], {**brief(), "checks": [probe]})


@pytest.mark.parametrize("text", [
    "开口朝向-Z", "沿＋X方向开口", "open to -X", "a +Z opening", "封闭的空腔",
    "sealed cavity", "两部分连成一体", "two separated solids",
])
def test_explicit_relationship_cannot_be_omitted_or_reversed(text):
    assert needs_intent(text, dimensional=True)
    with pytest.raises(FeatureError, match="requested relationship"):
        DesignBrief.freeze(text, [], brief())


@pytest.mark.parametrize(("text", "at", "axis"), [
    ("从世界原点沿 -Y 方向开口", [0, 0, 0], "-Y"),
    ("新建实体，从（2，-3，4）沿 +Z 开口", [2, -3, 4], "+Z"),
    ("单位厘米，从(-2.5,0,1)朝 -X 方向开口", [-25, 0, 10], "-X"),
    ("from the world origin open to +X", [0, 0, 0], "+X"),
    ("from (3,-5,4) along -Z opening", [3, -5, 4], "-Z"),
])
def test_opening_cannot_move_away_from_explicit_origin(text, at, axis):
    payload = dict(solids=1, assumptions=[], checks=[dict(kind="opening", at=at, axis=axis, radius=.5)])
    assert DesignBrief.freeze(text, [], payload).sources
    shifted = deepcopy(payload)
    shifted["checks"][0]["at"][0] += 1
    with pytest.raises(FeatureError, match="relationship"):
        DesignBrief.freeze(text, [], shifted)


def test_sealed_space_cannot_be_substituted_by_an_ordinary_void():
    payload = dict(solids=1, assumptions=[], checks=[dict(kind="void", at=[0, 0, 0])])
    with pytest.raises(FeatureError, match="sealed_void"):
        DesignBrief.freeze("创建带封闭空腔的实体", [], payload)
    payload["checks"][0]["kind"] = "sealed_void"
    assert DesignBrief.freeze("创建带封闭空腔的实体", [], payload).sources == ("封闭空腔",)


def test_negation_and_only_dimensions():
    assert not needs_intent("创建长20宽30高40的实体", dimensional=True)
    assert needs_intent("创建实体", dimensional=False)
    assert not DesignBrief.freeze("不要沿+X方向开口", [], brief()).sources
    assert not DesignBrief.freeze("no sealed cavity", [], brief()).sources
    with pytest.raises(FeatureError, match="beyond bounds"):
        DesignBrief.freeze("有间隙", [], {**brief(), "checks": [
            dict(kind="bounds", min=[0, 0, 0], max=[5, 5, 5])]})


def test_scope_and_frozen_retries():
    intent = IntentReview("开口朝+Y")
    assert not current_intent()
    with reviewing(None, intent=intent):
        assert current_intent() is intent
        with reviewing(None):
            assert current_intent() is None
        with pytest.raises(FeatureError):
            intent.bind({}, None)
        assert not intent.brief
        args = {"intent": brief(), "plan": {}}
        intent.bind(args, None)
        assert args == {"plan": {}}
        intent.bind(args, None)
        intent.bind({"intent": brief()}, None)
        with pytest.raises(FeatureError, match="locked"):
            intent.bind({"intent": {**brief(), "solids": 2}}, None)
        assert intent.brief.data["solids"] == 1
        assert "choose dimensions" not in intent.context()
    assert not current_intent()
    with pytest.raises(FeatureError):
        decode_request('{"plan":{},"intent":{},"intent":{}}')


@pytest.mark.parametrize("mode", ["auto", "react"])
def test_one_call_planning_and_steering_revoke_prior_authority(mode):
    loop = AgentLoop(AgentController(ChatSession()), "", mode)
    action = loop.start("新建一个开口朝+Y的实体")
    assert not action.extracting and GUIDE in action.messages[0]["content"]
    if mode == "auto":
        tools = {x["function"]["name"]: x["function"]["parameters"] for x in action.tools}
        for name in ("execute_code", "apply_features"):
            assert "intent" in tools[name]["required"]
    current = loop.intent
    current.bind({"intent": brief()}, None)
    assert "private" in loop.tool_restriction("verify_geometry", "{}")
    assert not loop.tool_restriction("apply_features", "{}")
    assert "verify_geometry" not in [t["function"]["name"] for t in (loop.prepare_llm_call().tools or [])]
    loop.drafts.focus = ("cutter",)
    assert loop.tool_restriction("execute_code", "{}")
    loop.queue_steering("改为仅展示底视图，不要修改几何")
    loop.prepare_llm_call()
    assert loop.intent is not current and not loop.drafts.focus


@pytest.mark.parametrize("text", ["生成一个中空的单一实体", "Create a single solid with a void"])
def test_spelled_out_count_is_binding_without_numeric_extraction(text):
    loop = AgentLoop(AgentController(ChatSession()), "")
    action = loop.start(text)
    assert not action.extracting and '"solids": 1' in action.messages[0]["content"]
    with pytest.raises(FeatureError, match="Requested solid count"):
        loop.intent.bind({"intent": dict(brief(), solids=2)}, loop.review)
    assert not loop.intent.brief
    loop.intent.bind({"intent": brief()}, loop.review)
    assert loop.intent.brief.sources


@pytest.mark.parametrize("mode", ["auto", "react"])
@pytest.mark.parametrize("replacement", ["新建一个开口朝 -Z 的实体", "新建开口朝 -Z 的实体，高40毫米。"])
def test_explicit_replacement_revokes_old_relations_and_exports_but_retains_chat(mode, replacement):
    session = ChatSession()
    loop = AgentLoop(AgentController(session), "", mode)
    original = "新建一个沿 +Y 开口的实体，并导出 STEP"
    loop.start(original)
    previous = loop.intent
    previous.bind({"intent": brief()}, None)
    assert loop._missing_outputs() == {"export_step"}
    loop.queue_steering(replacement)
    loop.prepare_llm_call()
    assert loop.intent and loop.intent is not previous and not loop.intent.brief
    assert loop.intent.request == replacement and loop.tool_restriction("export_step", "{}")
    assert not loop._missing_outputs()
    current = brief()
    current["checks"][0]["axis"] = "-Z"
    loop.intent.bind({"intent": current}, loop.review)
    assert [m["content"] for m in session.get_messages() if m["role"] == "user"] == [original, replacement]


def test_direction_correction_preserves_the_original_anchor_and_other_checks():
    from core.design_intent import explicit_relations
    text = "新建一个实体，从世界原点沿 +X 开口，两侧连成一体"
    loop = AgentLoop(AgentController(ChatSession()), "")
    loop.start(text)
    loop.queue_steering("请把开口方向改为 -Z")
    loop.prepare_llm_call()
    assert loop.intent is not None
    assert [p for _, p in explicit_relations(loop.intent.request)] == [
        {"kind": "opening", "axis": "-Z", "at": [0, 0, 0]}, {"kind": "connected"}]
    assert [p["axis"] for _, p in explicit_relations("open to +X, open to +Y") if "axis" in p] == ["+X", "+Y"]
    assert [p["axis"] for _, p in explicit_relations("open to +X, change the opening to -Y")] == ["-Y"]


def test_non_edit_followup_never_grants_a_second_publication():
    loop = AgentLoop(AgentController(ChatSession()), "")
    loop.start("新建一个开口朝+Y的实体")
    contract = loop.intent
    contract.bind({"intent": brief()}, None)
    contract.live = {"target": "Doc.Body"}
    contract.stage = "document"
    loop.queue_steering("请说明理由")
    loop.prepare_llm_call()
    assert loop.intent is contract and contract.live
    assert all(loop.tool_restriction(name, "{}") for name in ("apply_features", "execute_code"))


def test_steering_cannot_clear_failed_restoration():
    loop = AgentLoop(AgentController(ChatSession()), "")
    loop.start("新建一个开口朝+Y的实体")
    loop.intent.restoration_failed = True
    loop.queue_steering("新建一个实体")
    assert loop.prepare_llm_call().summary == "design_restore_failed"
    assert loop.intent.restoration_failed and loop.tool_restriction("apply_features", "{}")


def test_numeric_grounding_reselects_creation_contract_before_building():
    from scripts.cad_benchmark_cases import PROFILE_CASES

    turn = next(c["turns"][0] for c in PROFILE_CASES if len(c["turns"]) > 1)
    loop = AgentLoop(AgentController(ChatSession()), "")
    assert loop.start(turn["prompt"]).extracting
    response = {"choices": [{"message": {"content": json.dumps(turn["proposal"])}, "finish_reason": "stop"}]}
    request = loop.handle_stream_done(response, False)
    assert not request.extracting and loop.intent is None
    tools = {t["function"]["name"]: t["function"]["parameters"] for t in request.tools}
    assert "intent" not in tools["apply_features"]["properties"]
    assert {r["kind"] for r in loop.review.requirements.rows} >= {"material", "bore_group"}


def test_unevaluated_plan_retry_requires_only_a_corrected_brief_and_the_original_ticket():
    from agent.feature_drafts import Evaluation

    loop = AgentLoop(AgentController(ChatSession()), "")
    loop.start("生成一个新实体")
    plan = dict(nodes=[dict(id="base", op="box", size=[5, 10, 8])], output="base")
    loop.drafts.reject(plan, None, Evaluation(), {"code": "invalid_intent"})
    retry = loop.prepare_llm_call()
    tools = {t["function"]["name"]: t["function"]["parameters"] for t in retry.tools}
    assert "execute_code" not in tools and "verify_geometry" not in tools
    graph = tools["apply_features"]
    assert graph["required"] == ["intent", "repair"]
    assert set(graph["properties"]) == {"intent", "repair"}
    assert list(graph["properties"]["repair"]["properties"]) == ["base"]
    assert loop.drafts.base in retry.messages[0]["content"]
    assert GUIDE.splitlines()[0] not in retry.messages[0]["content"]
    assert loop.drafts.base in loop.drafts.hint()
    loop.queue_steering("只看模型，不要改变几何")
    loop.prepare_llm_call()
    assert not loop.drafts.base and not loop.drafts.brief_pending


def test_diagnostics_list_all_outside_coordinates_before_any_geometry():
    raw = brief()
    raw["checks"].append(dict(kind="bounds", min=[0, 0, 0], max=[7, 9, 9]))
    with pytest.raises(FeatureError) as caught:
        DesignBrief.freeze("生成实体", [], raw)
    error = caught.value.diagnostic
    assert error["intent_issue"] == "outside"
    first, second = error["witness_bounds"]
    assert first["field"] == second["field"] == "at"
    assert first["min"] == [4, 4, 4] and first["max"] == [3, 5, 5]
    assert second["min"] == [1, 1, 1] and second["max"] == [6, 8, 8]


def test_invalid_layout_cannot_be_rendered_as_a_live_measurement(monkeypatch):
    monkeypatch.setenv("CADAGENT_LANG", "zh")
    review = IntentReview("新建开口朝+Y的实体")
    data = brief()
    data["checks"].append(dict(kind="bounds", min=[0, 0, 0], max=[7, 9, 9]))
    with pytest.raises(FeatureError):
        review.bind({"intent": data}, None)
    report = review.report()
    assert summarize_report(report)["title"] == "方案尚未发布"
    html = render_design_report(report, _LIGHT_COLORS, compact=True)
    assert "球心允许范围" in html and "文档实测" not in html and "已核对" not in html
    review.bind({"intent": brief()}, None)
    assert "witness_bounds" not in review.report()["intent"]


def test_stop_notice_distinguishes_measured_failures_from_unknowns(monkeypatch):
    from ui.intent_report import stopped_caption

    monkeypatch.setenv("CADAGENT_LANG", "zh")
    report = dict(stage="candidate", readings=[dict(status="unknown", spec={"kind": "filled"})])
    assert "未通过" not in stopped_caption(report)
    for kind in ("bounds", "connected", "bounds", "opening", "<unsafe>"):
        report["readings"].append(dict(status="fail", spec={"kind": kind}))
    assert stopped_caption(report) == "世界坐标范围、同一实体、开口未通过核对。已达重试上限，未发布模型。"
    assert "未通过" not in stopped_caption(dict(report, stage="pending"))


def test_reference_evidence_is_not_document_evidence_or_a_frozen_contract(monkeypatch):
    from types import SimpleNamespace
    from agent import intent_review
    from core import material_checks

    monkeypatch.setenv("CADAGENT_LANG", "zh")
    target = SimpleNamespace(requirements=SimpleNamespace(rows=[{"kind": "material"}, {"kind": "bore_group"}]))
    review = IntentReview("创建开口朝+Y的实体")
    references = []
    monkeypatch.setattr(material_checks, "material_reference", lambda spec, holes: references.append(holes))
    conflict = dict(spec=brief()["checks"][1], status="fail", measured=dict(material=False, clearance=1))
    monkeypatch.setattr(intent_review, "measure_spatial", lambda *_: [
        dict(spec={"kind": "solids", "count": 1}, status="pass"), conflict])
    with pytest.raises(FeatureError, match="explicit material"):
        review.bind({"intent": brief()}, target)
    assert references == [[{"kind": "bore_group"}]] and not review.brief
    report = review.report()
    html = render_design_report(report, _LIGHT_COLORS, compact=True)
    assert "明确尺寸冲突" in html and "尚未建模" in html and "已核对" not in html and "文档实测" not in html
    assert not review.readings and report["intent"]["reference_conflicts"][0]["path"] == "checks[0]"
    assert summarize_report(report)["title"] == "方案尚未发布"

    # A kernel uncertainty is never a reference pass, nor grounds to override the document gate.
    monkeypatch.setattr(intent_review, "measure_spatial", lambda *_: [{**conflict, "status": "unknown"}])
    review.bind({"intent": brief()}, target)
    assert review.brief and not review.live and not review.readings and not review.reference_conflicts
    assert not review.fresh() and review.check(None)[0]["status"] == "unknown"


def test_optional_point_is_qualitative_and_cannot_downgrade_a_frozen_radius(monkeypatch):
    monkeypatch.setenv("CADAGENT_LANG", "zh")
    review = IntentReview("创建沿 +Y 开口的实体")
    review.bind({"intent": brief()}, None)
    point = brief()
    for probe in point["checks"]:
        del probe["radius"]
    with pytest.raises(FeatureError, match="locked"):
        review.bind({"intent": point}, None)
    assert review.brief.data == brief()
    probe = point["checks"][1]
    reading = dict(spec=probe, status="pass", measured=dict(material=True, clearance=.3))
    report = {"rows": [], "intent": {"stage": "document", "readings": [reading]}}
    html = render_design_report(report, _LIGHT_COLORS, compact=True)
    assert "仅检查点位" in html and "半径" not in html
    assert summarize_report(report)["state"] == "partial"
    point["checks"].append(dict(kind="void", at=probe["at"]))
    with pytest.raises(FeatureError, match="conflict"):
        DesignBrief.freeze("draw", [], point)


def test_lost_rollback_stops_edits_without_retry():
    loop = AgentLoop(AgentController(ChatSession()), "")
    loop.start("创建一个开口朝+Y的实体")
    loop.intent.bind({"intent": brief()}, None)
    loop.intent.restoration_failed = True
    assert loop.tool_restriction("apply_features", "{}")
    assert summarize_report(loop.design_report)["state"] == "restore_failed"
    final = loop.handle_tool_results([ToolExecution("execute_code", "{}", "x", "", "FAIL: rolled back", True)])
    assert not final.success and final.summary == "design_restore_failed"


def test_named_failed_hypothesis_is_not_evidence():
    loop = AgentLoop(AgentController(ChatSession()), "")
    loop.start("创建一个开口朝+Y的实体")
    loop.intent.bind({"intent": brief()}, None)
    failures = loop.intent.check(object())
    assert len(failures) == 3 and {r["status"] for r in failures} == {"unknown"}
    assert not loop.intent.fresh()
    original = {"rows": [], "coverage": {"complete": True}}
    display = loop.intent.report(original)
    assert original["coverage"]["complete"] is True
    assert not display["coverage"]["complete"]
    assert summarize_report(display)["state"] == "partial"
    for _ in range(3):
        loop.intent.rejection(failures)
    final = loop.handle_tool_results([ToolExecution("apply_features", "{}", "x", "", "ERROR: failed", True)])
    assert not final.success and final.summary == "intent_limit"


@pytest.mark.parametrize("text", ["请帮我做个实体", "帮我建一件实体", "制作一个实体", "给我构建一组实体"])
def test_colloquial_creation_plans_before_building(text):
    loop = AgentLoop(AgentController(ChatSession()), "")
    action = loop.start(text)
    assert loop.intent and GUIDE in action.messages[0]["content"]


@pytest.mark.parametrize("text", ["如何做一个实体", "请做一个总结", "做一个截图", "帮我做个测量",
                                 "仅展示已有模型", "给现有零件添加特征", "只读，不要修改几何"])
def test_not_a_new_creation(text):
    loop = AgentLoop(AgentController(ChatSession()), "")
    loop.start(text)
    assert loop.intent is None


def test_wire_shape_explicitly_requires_fields_for_each_variant():
    checks = intent_schema()["properties"]["checks"]["items"]["anyOf"]
    types = {name: set(s["required"]) for s in checks for name in s["properties"]["kind"]["enum"]}
    assert types["opening"] == {"kind", "at", "axis"}
    assert types["connected"] == {"kind", "at", "to"}
    assert types["separated"] == types["connected"] | {"gap"}
    assert types["filled"] == types["void"] == types["sealed_void"] == {"kind", "at"}
    assert all("radius" in s["properties"] for s in checks if "at" in s["required"] and "material" not in s["required"])
    assert types["bounds"] == {"kind", "min", "max"}
    assert types["sections"] == {"kind", "at", "clear", "material"}


@pytest.mark.parametrize("material,clear", [
    ([], []), (["+X"], ["+X"]), (["-Z", "-Z"], []), ("-Z", []), ([{}], []), ([], ["Y"]),
    (["+Y"], []), ([], ["-X"]),  # contradict the opening at the same coordinates
])
def test_ambiguous_or_inconsistent_sections(material, clear):
    raw = brief()
    raw["checks"].append(dict(kind="sections", at=[10, 9, 8], material=material, clear=clear))
    with pytest.raises(FeatureError):
        DesignBrief.freeze("draw", [], raw)


def test_directional_material_requirements_do_not_need_guessed_wall_points():
    raw = brief()
    raw["checks"].append(dict(kind="sections", at=[10, 9, 8], material=["-Y", "+Z"], clear=["+Y"]))
    probe = DesignBrief.freeze("draw", [], raw).data["checks"][-1]
    assert probe == dict(kind="sections", at=[10, 9, 8], material=["+Z", "-Y"], clear=["+Y"])
    raw["checks"].append(dict(probe, material=["-Y", "+Z"]))
    with pytest.raises(FeatureError, match="Duplicate"):
        DesignBrief.freeze("draw", [], raw)


@pytest.mark.parametrize("extra", [
    dict(kind="bounds", min=[0, 0, 0], max=[11, 12, 12]),
    dict(kind="filled", at=[10, 30, 8], radius=2),
    dict(kind="sealed_void", at=[10, 30, 8], radius=2),
    dict(kind="void", at=[10, 1, 8], radius=1),
])
@pytest.mark.parametrize("reverse", [False, True])
def test_incompatible_witnesses_must_be_corrected_before_locking(extra, reverse):
    raw = brief()
    raw["checks"].append(extra)
    if reverse:
        raw["checks"].reverse()
    review = IntentReview("draw")
    with pytest.raises(FeatureError):
        review.bind({"intent": raw}, None)
    assert not review.brief
    review.bind({"intent": brief()}, None)
    assert review.brief and not review.live


def test_plan_summary_does_not_skip_a_requested_explanation():
    assert not IntentReview("Create a hollow shape").needs_reply()
    assert IntentReview("创建实体，请解释假设").needs_reply()
    assert IntentReview("Create and report the volume").needs_reply()
    assert IntentReview("新建实体并做视觉检查").needs_reply()


def test_missing_kernel_evidence_is_inconclusive():
    b = DesignBrief.freeze("create", [], brief())
    rows = measure_spatial(None, b)
    assert len(rows) == 3 and all(r["status"] == "unknown" and r["measured"]["reason"] for r in rows)


def test_wire_schema_is_local_to_request_and_draft():
    names = {"apply_features"}
    before = wire_tools(names, creating=True)
    planned = wire_tools(names, creating=True, intent=True)[0]["function"]["parameters"]
    assert "intent" in planned["required"]
    patch = wire_tools(names, creating=True, repair=True, scoped=True)[0]["function"]["parameters"]
    assert patch["required"] == list(patch["properties"]) == ["repair"]
    assert wire_tools(names, creating=True) == before


def test_report_is_escaped_separate_persisted_and_never_complete(monkeypatch):
    monkeypatch.setenv("CADAGENT_LANG", "zh")
    intent = IntentReview("开口朝+Y")
    intent.bind({"intent": brief()}, None)
    intent.stage = "document"
    intent.readings = [{"spec": brief()["checks"][0], "status": "pass",
                        "measured": {"path_clearance": 6.25, "missing_walls": []}}]
    report = intent.report({"rows": [{"kind": "extent", "source": "长度", "measured": "14", "status": "pass"}]})
    report["after"] = 1
    old = deepcopy(report)
    html = render_design_report(report, _LIGHT_COLORS, compact=True)
    assert all(value in html for value in ["AI 设计假设", "用户明确要求", "开口朝+Y", "通路净空半径 6.25 mm"])
    assert "&lt;a&gt;" in html and "<a>choose" not in html and old == report
    assert summarize_report(report)["state"] == "partial"
    assert summarize_report(report, stale=True)["state"] == "stale"
    assert summarize_report(dict(report, historical=True))["state"] == "historical"
    session = ChatSession()
    session.design_reports.append(report)
    loaded = ChatSession.from_dict(json.loads(json.dumps(session.to_dict())))
    assert loaded.design_reports == [report] and not loaded.design_state
