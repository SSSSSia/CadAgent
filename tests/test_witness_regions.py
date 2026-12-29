"""Sampling is a pre-build agreement, never evidence of the resulting geometry."""
from __future__ import annotations

from copy import deepcopy
import json

import pytest

from agent.intent_review import IntentReview
from agent.request_context import wire_tools
from core.design_intent import DesignBrief
from core.feature_plan import FeatureError
from core.spatial_checks import measure_spatial
from ui.intent_report import render_intent
from ui.theme import _LIGHT_COLORS


def graph():
    return dict(params={"width": 20, "wall": .4}, output="solid", nodes=[
        dict(id="a", op="box", origin=[-2, 17, 3], size=["$width", 30, 40]),
        dict(id="b", op="cylinder", radius=8, height="@a.size.Z",
             origin=["@a.center.X", "@a.center.Y", dict(terms={"@a.min.Z": 1, "wall": 1})]),
        dict(id="removed", op="cut", left="a", right="b"),
        dict(id="tab", op="box", origin=[17, 26, 9], size=[4, 6, 10]),
        dict(id="solid", op="union", left="removed", right="tab")])


def request(*checks, solids=1):
    return dict(assumptions=[], solids=solids, checks=list(checks))


def points(plan, *checks, solids=1):
    return DesignBrief.freeze("Create", [], request(*checks, solids=solids), plan=plan).data["checks"]


def test_select_from_declared_regions_not_solid_centroids():
    plan = graph()
    saved = deepcopy(plan)
    probes = [dict(kind="opening", at="auto", axis="+Z"),
              dict(kind="filled", at="@a.min.Z", radius=.19),
              dict(kind="connected", at="auto", to="auto"),
              dict(kind="sections", at="@b", clear=["+Z"], material=["-Z"])]
    brief = DesignBrief.freeze("沿+Z开口，连成一体", [], request(*probes), plan=plan)
    air, retained, pair, rays = brief.data["checks"]
    assert air["at"] == [8, 32, 23.2] == rays["at"]
    assert retained["at"] == pytest.approx([8, 32, 3.2])
    assert pair["to"][0] > 18 and pair["at"][0] < 17
    assert (pair["at"][0]-8)**2+(pair["at"][1]-32)**2 > 64
    assert '"@' not in brief.context() and "tab" not in brief.context()
    assert len(brief.witnesses) == 5
    assert probes[2]["at"] == "auto" and plan == saved
    assert all(row["status"] == "unknown" for row in measure_spatial(None, brief))


def test_shifted_air_and_material_do_not_change_original_coordinates_or_clearance():
    initial = graph()
    specs = request(dict(kind="opening", at="@b", radius=4, axis="+Z"),
                    dict(kind="filled", at="@a.min.Z"))
    review = IntentReview("开口朝+Z")
    review.bind(dict(intent=specs, plan=initial), None)
    assert review.stage == "pending" and not review.fresh() and review.readings == []
    original = review.brief.data
    initial["params"]["width"] = 36
    assert points(initial, *specs["checks"])[0]["at"][0] == 16
    review.bind(dict(plan=initial, intent=deepcopy(specs)), None)
    review.bind(dict(plan=initial), None)
    assert review.brief.data == original
    specs["checks"][0]["radius"] = 2
    with pytest.raises(FeatureError) as exc:
        review.bind(dict(plan=initial, intent=specs), None)
    assert exc.value.diagnostic["code"] == "frozen_intent"
    assert review.brief.data == original


def test_explicit_user_anchor_wins_and_contradictions_are_not_pardoned():
    spec = dict(kind="opening", at="auto", axis="+Z")
    text = "创建从 (5,32,12) 沿 +Z 开口的实体"
    frozen = DesignBrief.freeze(text, [], request(spec), plan=graph())
    assert frozen.data["checks"][0]["at"] == [5, 32, 12] and not frozen.witnesses
    for changed in (dict(spec, at="@b"), dict(spec, axis="-Z")):
        with pytest.raises(FeatureError, match="Missing requested"):
            DesignBrief.freeze(text, [], request(changed), plan=graph())
    with pytest.raises(FeatureError, match="outside"):
        points(graph(), spec, dict(kind="bounds", min=[0, 0, 0], max=[10, 10, 10]))


@pytest.mark.parametrize("probe", [
    dict(kind="filled", at="@b"), dict(kind="void", at="@tab"),
    dict(kind="opening", at="@b", axis="+X", radius=8.1),
    dict(kind="filled", at="@a.min.Z", radius=.21),
    dict(kind="filled", at="@unknown"), dict(kind="filled", at="@a[0]"),
    dict(kind="filled", at="@a.center.X"), dict(kind="filled", at="@a.min.Q"),
    dict(kind="filled", at="@a.__class__"), dict(kind="filled", at="@a+5"),
    dict(kind="filled", at="@a[-1]"), dict(kind="connected", at="@a", to="@solid"),
    dict(kind="connected", at="@a", to="@a.min.Z"),
])
def test_unavailable_or_ambiguous_locations_reject_before_build(probe):
    with pytest.raises(FeatureError) as exc:
        points(graph(), probe)
    assert exc.value.diagnostic["intent_issue"] == "witness"


def test_multiple_removals_and_guide_only_feature_cannot_supply_a_unique_location():
    plan = graph()
    plan["nodes"].extend([dict(id="extra", op="box", size=[1]*3, origin=[0, 21, 6]),
                          dict(id="result", op="cut", left="solid", right="extra")])
    plan["output"] = "result"
    with pytest.raises(FeatureError, match="unique"):
        points(plan, dict(kind="void", at="auto"))
    assert points(plan, dict(kind="void", at="@extra"))[0]["at"] == [.5, 21.5, 6.5]
    plan = dict(nodes=[dict(id="g", op="box", size=[1]*3),
                       dict(id="m", op="box", size=["@g.size.X", 2, 2])], output="m")
    with pytest.raises(FeatureError, match="material path"):
        points(plan, dict(kind="filled", at="@g"))


def test_placement_across_translations_is_world_space_and_not_inferred_from_final_air():
    plan = graph()
    plan["nodes"].insert(2, dict(id="moved", op="translate", input="b", offset=[0, -1, 1]))
    plan["nodes"][3]["right"] = "moved"
    plan["nodes"].append(dict(id="output", op="translate", input="solid", offset=[3, 7, -4]))
    plan["output"] = "output"
    air = points(plan, dict(kind="opening", at="@b", axis="-Y"))[0]
    assert air["at"] == pytest.approx([11, 38, 19.7])
    plan["nodes"].extend([dict(id="fill", op="box", size=[3]*3, origin=[10, 37, 19]),
                          dict(id="blocked", op="union", left="output", right="fill")])
    plan["output"] = "blocked"
    assert points(plan, dict(kind="opening", at="@b", axis="+Z"))[0]["at"] == air["at"]


@pytest.mark.parametrize("pattern,last", [
    (dict(op="linear_pattern", step=[0, -6, 1]), [10, -12, 5]),
    (dict(op="polar_pattern", axis="-Z", origin=[2, 0, 2]), [-6, 0, 3]),
    (dict(op="polar_pattern", axis="Z", origin=[2, 0, 2], angle=-180), [2-4, -4*3**.5, 3]),
])
def test_indexed_occurrences_and_ambiguity(pattern, last):
    plan = dict(nodes=[dict(id="a", op="cylinder", origin=[10, 0, 2], radius=1, height=2),
                       dict(id="array", input="a", count=4, **pattern)], output="array")
    pair, = points(plan, dict(kind="separated", at="@array[0]", to="@array[2]", gap=1), solids=4)
    assert pair["at"] == [10, 0, 3] and pair["to"] == pytest.approx(last)
    for token in ("@array[4]", "@array", "@a"):
        with pytest.raises(FeatureError):
            points(plan, dict(kind="filled", at=token))


def test_concave_polygon_and_swept_profile_with_nonstandard_planes():
    profile = [[0, 0], [5, 0], [5, 1], [1, 1], [1, 6], [0, 6]]
    plan = dict(nodes=[dict(id="r", op="extrude", plane="XZ", profile=profile, distance=-4)], output="r")
    x, y, z = points(plan, dict(kind="filled", at="auto"))[0]["at"]
    assert (x < 1 or z < 1) and 0 < y < 4
    plan["nodes"][0] = dict(id="r", op="revolve", plane="YZ", axis="U",
                            profile=[[0, -4], [7, -4], [7, -3], [0, -3]])
    occupied, air = points(plan, dict(kind="filled", at="auto"), dict(kind="opening", at="auto", axis="+Y"))
    x, y, z = occupied["at"]
    assert 0 < y < 7 and 9 < x*x+z*z < 16
    assert air["at"] == pytest.approx([0, 3.5, 0])
    plan["nodes"][0]["angle"] = 180
    with pytest.raises(FeatureError, match="partial sweep"):
        points(plan, dict(kind="filled", at="auto"))


def test_relation_only_wire_keeps_legacy_numbers_strict_and_uses_the_host_by_default():
    from agent.controller import AgentController
    from agent.loop import AgentLoop
    from core.session import ChatSession

    action = AgentLoop(AgentController(ChatSession()), "").start("创建一个开口朝+Z的实体，连成一体")
    choices = {x["function"]["name"]: x["function"]["parameters"]["properties"]["intent"]
               ["properties"]["checks"]["items"]["anyOf"] for x in action.tools
               if x["function"]["name"] in ("apply_features", "execute_code")}
    graph_types = {k: v for v in choices["apply_features"] for k in v["properties"]["kind"]["enum"]}
    assert "bounds" not in graph_types
    assert set(graph_types["opening"]["required"]) == {"kind", "axis"}
    assert graph_types["connected"]["required"] == ["kind"]
    assert graph_types["filled"]["properties"]["at"]["type"] == "string"
    assert all("radius" not in row["properties"] for row in graph_types.values())
    assert any("min" in row["required"] for row in choices["execute_code"])
    assert not IntentReview("从 (0,0,4) 沿 +Y 开口").automatic
    assert not IntentReview("指定尺寸", dimensional=True).automatic
    data = points(graph(), dict(kind="opening", axis="+Z"), dict(kind="connected"))
    assert data == points(graph(), dict(kind="opening", axis="+Z", at="auto"),
                          dict(kind="connected", at="auto", to="auto"))
    assert points(graph(), dict(kind="filled", at=[8, 32, 14], radius=1))[0]["at"] == [8, 32, 14]
    for value in (None, [], {"at": "auto"}):
        with pytest.raises(FeatureError):
            points(graph(), dict(kind="filled", at=value))


def test_ambiguity_allows_literal_fallback_before_lock_and_never_after():
    review = IntentReview("Create an opening along +Z")
    assert review.automatic
    with pytest.raises(FeatureError):
        review.bind(dict(plan=graph(), intent=request(dict(kind="opening", axis="+Z", at="@missing"))), None)
    assert not review.automatic and not review.brief
    assert "literal world XYZ" in review.context(brief_only=True)
    literal = request(dict(kind="opening", axis="+Z", at=[8, 32, 10]))
    review.bind(dict(plan=graph(), intent=literal), None)
    assert not review.brief.witnesses
    with pytest.raises(FeatureError):
        review.bind(dict(plan=graph(), intent=request(dict(kind="opening", axis="+Z"))), None)
    assert review.brief.data == literal


def test_only_complete_user_anchors_can_supply_a_missing_check_list():
    from agent.controller import AgentController
    from agent.loop import AgentLoop
    from core.session import ChatSession

    text = "新建一个实体，从原点沿 +X 开口"
    action = AgentLoop(AgentController(ChatSession()), "").start(text)
    for tool in action.tools:
        fn = tool["function"]
        if fn["name"] in ("apply_features", "execute_code"):
            required = fn["parameters"]["properties"]["intent"]["required"]
            assert ("checks" in required) == (fn["name"] == "execute_code")
            keys = fn["parameters"]["properties"]["intent"]["properties"]
            assert ("checks" in keys) == (fn["name"] == "execute_code")
    review = IntentReview(text)
    empty = dict(assumptions=[], solids=1)
    review.bind(dict(intent=empty, plan=graph()), None)
    assert review.brief.data["checks"] == [dict(kind="opening", at=[0, 0, 0], axis="+X")]
    for data in [dict(plan=graph(), intent=dict(empty, checks=[])), dict(code="pass", intent=empty)]:
        with pytest.raises(FeatureError):
            IntentReview(text).bind(data, None)
    with pytest.raises(FeatureError):
        IntentReview("开口朝+Z").bind(dict(plan=graph(), intent=empty), None)
    with pytest.raises(FeatureError):
        IntentReview(text + "，另有封闭空腔").bind(dict(plan=graph(), intent=empty), None)


@pytest.mark.parametrize("checks", [{}, {"checks": [{"kind": "opening", "axis": "+X"}]}])
def test_repeating_a_user_location_keeps_one_required_check(checks):
    review = IntentReview("新建一个实体，从原点沿 +X 开口。确认从原点沿 +X 开口。")
    review.bind(dict(intent=dict(assumptions=[], solids=1, **checks), plan=graph()), None)
    assert review.brief.data["checks"] == [dict(kind="opening", at=[0, 0, 0], axis="+X")]
    assert not review.brief.witnesses


def test_fixed_points_are_per_request_and_never_drop_a_submitted_obligation():
    text = "沿 -X 开口"
    ordinary = wire_tools({"apply_features"}, creating=True, intent=True)
    fixed = wire_tools({"apply_features"}, creating=True, intent=True, anchored=True)
    assert "checks" not in fixed[0]["function"]["parameters"]["properties"]["intent"]["properties"]
    assert "checks" in ordinary[0]["function"]["parameters"]["properties"]["intent"]["properties"]
    assert wire_tools({"apply_features"}, creating=True, intent=True) == ordinary
    review = IntentReview("从 (5,15,10) " + text)
    extra = dict(kind="filled", at=[2, 19, 20])
    review.bind(dict(plan=graph(), intent=request(dict(kind="opening", axis="-X"), extra)), None)
    assert review.brief.data["checks"][-1] == extra
    assert not review.using_reference


def test_unknown_additional_dimensions_never_authorize_reference_coordinates():
    from core.reference_points import reference_points
    material = dict(kind="material", regions=[dict(type="box", low=[-1]*3, high=[2]*3)])
    assert not reference_points([material, dict(kind="unknown")], [dict(kind="connected")])
    assert not reference_points([material], [dict(kind="opening", axis="+Y")])
    review = IntentReview("两侧连成一体", reference_rows=[dict(material, inherited=True)])
    assert not review.anchors
    with pytest.raises(FeatureError):
        review.bind(dict(plan=graph(), intent=dict(assumptions=[], solids=1)), None)


def _start(request):
    from agent.controller import AgentController
    from agent.loop import AgentLoop
    from core.session import ChatSession
    loop = AgentLoop(AgentController(ChatSession()), "")
    return loop, loop.start(request)


def test_user_start_points_are_not_three_unknown_dimensions_or_an_extra_model_request():
    text = "创建从 (0,0,0) 朝 -Y 开口的实体"
    loop, action = _start(text)
    assert not action.extracting and loop.review is None and loop._creating_graph()
    assert loop.intent.anchors == [dict(kind="opening", at=[0, 0, 0], axis="-Y")]
    loop, action = _start("创建从 (1,2,3) 朝 +Z 开口的实体。请将开口改为 -Z")
    assert not action.extracting and loop.review is None
    assert loop.intent.anchors == [dict(kind="opening", at=[1, 2, 3], axis="-Z")]


def test_mixed_dimensions_with_same_value_and_unknown_positions_remain_independent():
    text = "创建总长 20 mm 的实体，从 (20,3,4) 朝 -Y 开口"
    loop, action = _start(text)
    assert not action.extracting and not loop.intent.automatic
    assert loop.review.requirements.rows == [dict(source="长 20 mm", kind="extent", axis="X", value=20)]
    assert loop.intent.anchors[0]["at"] == [20, 3, 4]
    loop, action = _start("新建从 (1,2,3) 朝 -Y 开口的实体，边距 1")
    assert action.extracting
    loop.review.accept_proposal("[]")
    assert loop.review.requirements.rows == [dict(kind="unknown", source="边距 1")]
    assert loop.intent.anchors[0]["at"] == [1, 2, 3]


@pytest.mark.parametrize("request_text", [
    "新建从相对坐标 (4,5,6) 朝 -Y 开口的实体",
    "新建从 (1,2,3) 开口的实体",
    "新建实体，不要从 (1,2,3) 朝 +Y 开口",
])
def test_uncertain_coordinates_are_never_reserved_from_extraction(request_text):
    loop, action = _start(request_text)
    assert action.extracting and loop.review.requirements.incomplete


def test_clear_ray_and_sealed_air_cannot_be_locked_at_the_same_location():
    with pytest.raises(FeatureError, match="Conflicting clear"):
        points(graph(), dict(kind="sections", material=[], clear=["-X"]), dict(kind="sealed_void"))


def test_refilled_material_is_informational_and_not_a_pass_or_user_criterion(monkeypatch):
    monkeypatch.setenv("CADAGENT_LANG", "zh")
    data = dict(stage="candidate", readings=[dict(
        spec=dict(kind="sealed_void", at=[0, 0, 2]),
        measured=dict(sealed=False, clear_exits=["+Z"], clearance=5), status="fail")],
        refills=[dict(source="<x>", removed_mm3=900, refilled_mm3=112)])
    rendered = render_intent(data, _LIGHT_COLORS)
    assert "112 mm³" in rendered and "&lt;x&gt;" in rendered and "直通方向 +Z" in rendered
    assert "通向外部" in rendered and "已核对" not in rendered


def test_python_and_declared_opaque_selectors_require_literal_evidence():
    raw = request(dict(kind="opening", at="auto", axis="+Z"))
    with pytest.raises(FeatureError):
        IntentReview("开口朝+Z").bind(dict(intent=raw, code="pass", plan=graph()), None)
    plan = dict(nodes=[dict(id="a", op="box", size=[3, 4, 5]),
                       dict(id="b", op="box", size=[1]*3),
                       dict(id="placed", op="attach", input="b", reference=dict(node="a", kind="plane"))],
                output="placed")
    with pytest.raises(FeatureError):
        points(plan, dict(kind="filled", at="auto"))
    assert points(plan, dict(kind="filled", at=[1, 2, 3]))[0]["at"] == [1, 2, 3]
    types = {}
    for entry in wire_tools({"apply_features", "execute_code"}, creating=True, intent=True):
        fn = entry["function"]
        data = fn["parameters"]["properties"]["intent"]["properties"]["checks"]["items"]["anyOf"]
        types[fn["name"]] = next(item["properties"]["at"]["type"] for item in data if "at" in item["properties"])
    assert types == {"apply_features": ["array", "string"], "execute_code": "array"}


def test_ui_keeps_provenance_after_failure_sorting_and_session_roundtrip(monkeypatch):
    monkeypatch.setenv("CADAGENT_LANG", "zh")
    review = IntentReview("开口朝+Z")
    specs = request(dict(kind="opening", at="auto", axis="+Z"), dict(kind="filled", at="@tab"))
    review.bind(dict(intent=specs, plan=graph()), None)
    review.stage = "candidate"
    review.readings = [
        dict(spec=dict(kind="solids", count=1), status="pass", measured=dict(count=1)),
        dict(spec=review.brief.data["checks"][0], status="pass", measured=dict(path_clearance=8)),
        dict(spec=review.brief.data["checks"][1], status="fail", measured=dict(material=False))]
    report = json.loads(json.dumps(review.report()))
    assert report["coverage"]["complete"] is False
    html = render_intent(report["intent"], _LIGHT_COLORS)
    assert html.index("自动选点 · @tab") < html.index("自动选点 · @b")
    assert "23.2" in html and "8 mm" in html
    report["intent"]["witnesses"][0]["source"] = "<b>unknown"
    assert "&lt;b&gt;unknown" in render_intent(report["intent"], _LIGHT_COLORS)
