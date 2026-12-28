"""End-to-end design review state without a FreeCAD or model dependency."""

import json
import math

import pytest

from agent.controller import AgentController
from agent.loop import AgentLoop, LoopActionKind, ToolExecution
from agent.verification import GeometryResult
from core.design_requirements import classify_revision, ground_requirements
from core.session import ChatSession


def reply(loop, text, **message):
    return loop.handle_stream_done(
        {"choices": [{"finish_reason": "stop", "message": {"content": text, **message}}]}, False
    )


def edit(loop, target="Actual.Body", **kwargs):
    result = GeometryResult("OK: Code executed.", edited=True, target=target, **kwargs)
    return loop.handle_tool_results([ToolExecution("execute_code", "{}", "id", "", result, False)])


def _loop(measure=None, mode="auto"):
    return AgentLoop(
        AgentController(ChatSession()), "Existing measurements 93,84,75", mode, measure=measure
    )


def test_distinct_numeric_occurrences_units_and_no_invention():
    text = "外形尺寸 2×2×1 cm，底面位于Z=-3，中心通孔直径 1 cm"
    proposal = [
        dict(kind="bore_group", source="中心通孔直径 1 cm", through=True, diameter=10, centered=True)
    ]
    plan = ground_requirements(text, json.dumps(proposal))
    assert not plan.incomplete
    assert [s["value"] for s in plan.rows[:-1]] == [20, 20, 10, -3]
    assert plan.rows[-1]["diameter"] == 10
    returned = plan.rows
    returned[0]["value"] = 90
    assert plan.rows[0]["value"] == 20


def test_local_face_centers_do_not_cover_unverified_transverse_coordinates():
    source = "底面中心在 (-20,-6,2)"
    text = f"创建外径36的圆柱，{source}，沿 Z 延伸28"
    proposal = [dict(source="外径36", kind="outer_diameter", value=36)]
    proposal.extend(dict(source=source, kind="center", axis=a, value=v)
                    for a, v in zip("XYZ", [-20, -6, 2]))
    plan = ground_requirements(text, json.dumps(proposal))
    assert plan.incomplete
    known = [r for r in plan.rows if r["kind"] != "unknown"]
    assert known == [dict(source=source, kind="min", axis="Z", value=2), proposal[0]]
    sources = [r["source"] for r in plan.rows if r["kind"] == "unknown"]
    assert all(any(str(n) in s for s in sources) for n in (-20, -6, 28))


def test_explicit_directed_span_keeps_the_anchor_separate_from_the_overall_center():
    start = "底面中心在 (-20,-6,2)"
    source = f"{start}，向 Z 正方向延伸28"
    text = f"创建外径36的圆柱，{source}"
    outer = dict(source="外径36", kind="outer_diameter", value=36)
    proposal = [outer, dict(source=source, kind="unknown")]
    proposal.extend(dict(source=start, kind="center", axis=a, value=v)
                    for a, v in zip("XYZ", [-20, -6, 2]))
    rows = ground_requirements(text, json.dumps(proposal)).rows
    assert rows == [dict(source=source, kind="face_span", axis="Z", point=[-20, -6, 2],
                         circular=False, distance=28), outer]
    extended = source + "，另加未知特征"
    proposal.append(dict(kind="unknown", source=extended))
    assert ground_requirements(text + "，另加未知特征", json.dumps(proposal)).incomplete


@pytest.mark.parametrize("invalid", [
    {"distance": 0}, {"distance": False}, {"point": [0, 2]}, {"point": [0, 2, math.inf]},
    {"axis": "-X"}, {"circular": 1}, {"unexpected": True},
])
def test_face_span_validation_at_the_session_boundary(invalid):
    from agent.design_state import previous_constraints

    source = "起始端面圆心为 (-5,16,7)，沿世界 X 负方向延伸32"
    row, = ground_requirements(source).rows
    assert row["kind"] == "face_span"
    assert previous_constraints({"constraints": [row]}) == [dict(row, inherited=True)]
    with pytest.raises(ValueError):
        previous_constraints({"constraints": [{**row, **invalid}]})


def test_two_world_endpoints_are_locally_bound_before_model_proposals():
    source = "两个端面的圆心分别位于 (6, 8, -2) 和 (6, -8, -2)"
    text = "外径16、轴线平行于世界 Y 轴。" + source
    proposal = [
        dict(kind="outer_diameter", source="外径16", value=16),
        dict(kind="end_centers", source=source, axis="Y", points=[[6, 0, -2], [6, 8, -2]]),
        dict(kind="unknown", source=source),
    ]
    plan = ground_requirements(text, json.dumps(proposal))
    assert not plan.incomplete
    pair, diameter = plan.rows
    assert pair == dict(kind="end_centers", axis="Y", source=source, points=[[6, -8, -2], [6, 8, -2]])
    assert diameter == proposal[0]
    assert ground_requirements(text + "，粗糙度6", json.dumps(proposal)).incomplete
    assert ground_requirements(source, json.dumps(proposal[:2])).incomplete
    assert ground_requirements(text.replace("Y 轴", "X 轴"), json.dumps(proposal[:2])).incomplete


def test_endpoints_survive_a_saved_revision_and_are_replaced_as_one_target():
    from agent.design_state import merge_targets, previous_constraints

    text = "沿 Z 轴，两端中心分别为(1,2,3)与(1,2,8)"
    initial = ground_requirements(text)
    assert not initial.incomplete
    before = previous_constraints({"constraints": initial.rows})
    assert before[0]["inherited"]
    after = ground_requirements(text.replace("2,8", "2,10"))
    assert merge_targets(before, after.rows, text).rows == after.rows
    for bad in [None, [[1, 2, 3]], [[1, 2, 3], [4, 2, 5]], [[1, 2, 3], [1, 2, True]]]:
        with pytest.raises(ValueError):
            previous_constraints({"constraints": [dict(initial.rows[0], points=bad)]})


@pytest.mark.parametrize(
    "change",
    [
        {"source": "通孔直径为4"},
        {"count": 3},
        {"diameter": 2},
        {"diameter": -4},
        {"diameter": float("nan")},
        {"count": True},
        {"axis": "T"},
        {"through": "true"},
        {"pcd": 4},
        {"through": False},
        {"code": "print('forged')"},
        {"kind": "eval"},
    ],
)
def test_reject_unfounded_targets_even_if_literal_appears_elsewhere(change):
    text = "长30，有2个直径4的通孔，宽3"
    spec = dict(kind="bore_group", count=2, diameter=4, source="2个直径4的通孔", through=True)
    spec.update(change)
    plan = ground_requirements(text, json.dumps([spec]))
    assert plan.incomplete and not any(s["kind"] == "bore_group" for s in plan.rows)


def test_missing_qualifier_and_unclaimed_value_remain_unknown():
    text = "高15，孔径6贯穿，表面粗糙度0.8"
    spec = dict(kind="bore_group", diameter=6, source="孔径6")
    rows = ground_requirements(text, json.dumps([spec])).rows
    unknown = [s["source"] for s in rows if s["kind"] == "unknown"]
    assert unknown == ["表面粗糙度0.8", "孔径6贯穿"]


@pytest.mark.parametrize("keep", [
    "板的中心、两个通孔及其他尺寸都保持不变",
    "现有的通孔和盲孔保持原样",
    "保持 2 个通孔不变",
    "通孔位置不动",
    "keep both through holes and other dimensions unchanged",
])
def test_preserved_bore_mentions_are_not_new_hole_targets(keep):
    text = f"把 Y 方向尺寸改为 54 毫米，{keep}。"
    assert classify_revision(text) == "preserve"
    plan = ground_requirements(text)
    assert not plan.incomplete
    assert [(s["kind"], s["axis"], s["value"]) for s in plan.rows] == [("extent", "Y", 54)]


@pytest.mark.parametrize("extra", [
    "保持直径8的通孔不变",
    "2个直径8的通孔保持不变",
    "2到3个通孔保持不变",
    "中心通孔保持不变",
    "新增盲孔且现有通孔保持不变",
    "将盲孔改为通孔，中心保持不变",
    "通孔位置不变，另加一个盲孔",
    "keep the existing through holes unchanged and add a blind hole",
    "keep Ø6 through holes unchanged",
])
def test_preservation_does_not_swallow_numbers_or_additional_instructions(extra):
    assert ground_requirements(f"只把宽度改为 45，{extra}").incomplete


def test_explicit_unknown_and_replacement_remain_unverified():
    clause = "通孔保持不变"
    proposal = json.dumps([{"source": clause, "kind": "unknown"}])
    assert ground_requirements("只将宽改为20，" + clause, proposal).incomplete
    assert ground_requirements("新建宽20的零件，" + clause).incomplete


def test_preserved_count_must_not_authorize_a_hole_change():
    source = "2 个通孔"
    text = f"仅把板宽改为 36，{source}保持不变"
    reply = json.dumps([dict(kind="bore_group", source=source, count=2, through=True)])
    plan = ground_requirements(text, reply)
    assert [row["kind"] for row in plan.rows] == ["extent"]


@pytest.mark.parametrize("diameter", [8, 8.5])
def test_model_cannot_turn_an_unsupported_reference_into_a_modifiable_dimension(diameter):
    source = f"2个直径{diameter}的通孔"
    text = f"只把宽度改为45，{source}保持不变"
    reply = json.dumps([dict(kind="bore_group", source=source, count=2, diameter=diameter, through=True)])
    plan = ground_requirements(text, reply)
    assert plan.incomplete and not any(r["kind"] == "bore_group" for r in plan.rows)


def test_steering_before_a_first_snapshot_cannot_confirm_preserved_bores():
    from agent.design_review import DesignReview

    def measure(target, specs):
        return target, [dict(status="pass", measured="ok") for _ in specs]

    review = DesignReview("长20宽15高5", measure)
    review.steer("只把宽度改为24，两个通孔保持不变")
    review.on_edit("Test.Part")
    assert review.decision() == "unknown"


@pytest.mark.parametrize("clause,holes,expected", [
    ("两个通孔保持不变", [True, True], "pass"),
    ("两个通孔保持不变", [True], "fail"),
    ("两个通孔保持不变", [True, True, True], "fail"),
    ("2 个通孔保持不变", [True, False], "fail"),
    ("2 个盲孔保持不变", [False, False, True], "pass"),
    ("通孔位置不动", [], "fail"),
    ("通孔位置不动", [None], "unknown"),
    ("keep both through holes unchanged", [False, False], "fail"),
    ("keep three blind bores unchanged", [False] * 3, "pass"),
])
def test_named_bore_inventory_is_checked_before_any_edit(clause, holes, expected):
    from agent.design_review import _baseline_bores

    baseline = {"snapshot": {"holes": [{"through": h} for h in holes]}}
    text = f"只把宽度改为 40，{clause}"
    assert not ground_requirements(text).incomplete
    assert [r["status"] for r in _baseline_bores(text, baseline)] == [expected]
    baseline["snapshot"]["unsupported"] = ["incomplete"]
    assert [r["status"] for r in _baseline_bores(text, baseline)] == ["unknown"]


@pytest.mark.parametrize("saved", [True, False])
def test_preservation_reference_still_checks_the_previous_snapshot(saved):
    from agent.design_review import DesignReview

    def snapshot(width, x):
        return dict(
            target="Test.Part", identity="same-object",
            snapshot=dict(bounds={"X": [-20, 20], "Y": [-width / 2, width / 2], "Z": [0, 8]},
                          volume=40 * width * 8 - 32 * math.pi,
                          solid_count=1, unsupported=[], hole_count=1,
                          holes=[dict(axis="Z", center=[x, 0, 4], radius=2, depth=8,
                                      through=True, steps=[[2, 8]])]),
        )

    current = snapshot(20, 0)
    constraint = dict(kind="bore_group", diameter=4, through=True, source="直径4通孔")
    previous = dict(current, constraints=[constraint]) if saved else None

    def measure(target, specs):
        # A drifted hole still satisfies the original diameter and passage.
        assert any(s["kind"] == "bore_group" for s in specs) == saved
        return target, [dict(status="pass", measured="ok") for _ in specs]

    review = DesignReview("只把宽度改为24，现有通孔保持不变", measure,
                          previous=previous, capture=lambda _: current)
    assert review.preserve and not review.collecting and not review.conflict
    current = snapshot(24, 0)
    assert review.candidate("Test.Part") is None
    current = snapshot(24, 3)
    rows = review.candidate("Test.Part")["rows"]
    assert any(row["kind"] == "preserve" and row["status"] == "fail" for row in rows)

    # Keeping the same single hole is insufficient if the user referred to two.
    current = snapshot(20, 0)
    review = DesignReview("只把宽度改为24，现有两个通孔保持不变", measure,
                          previous=previous, capture=lambda _: current)
    current = snapshot(24, 0)
    rows = review.candidate("Test.Part")["rows"]
    assert any(row["source"] == "两个通孔" and row["status"] == "fail" for row in rows)

    current = snapshot(20, 0)
    review = DesignReview("把宽度改为24，整体中心、通孔保持不变", measure,
                          previous=previous, capture=lambda _: current)
    current = snapshot(24, 0)
    assert review.candidate("Test.Part") is None
    current["snapshot"]["bounds"]["Y"] = [-10, 14]
    rows = review.candidate("Test.Part")["rows"]
    assert any(row["source"] == "保持 Y 方向中心" and row["status"] == "fail" for row in rows)


@pytest.mark.parametrize("text, keep", [
    ("整体中心保持原样", True), ("保持中心不变", True),
    ("keep the center unchanged", True), ("孔的中心保持不变", False),
    ("中心通孔保持不变", False), ("keep the hole center unchanged", False),
])
def test_preservation_distinguishes_component_centers(text, keep):
    from core.design_requirements import preserves_center
    assert preserves_center(text) is keep


@pytest.mark.parametrize("source", ["居中通孔直径8", "中心贯穿孔直径8", "central through hole diameter 8"])
def test_omitted_position_cannot_be_verified_by_diameter_and_passage(source):
    spec = dict(kind="bore_group", source=source, diameter=8, through=True)
    assert ground_requirements(source, json.dumps([spec])).incomplete
    assert not ground_requirements(source, json.dumps([dict(spec, centered=True)])).incomplete


def test_dimension_only_request_with_no_output_cannot_pass_or_trigger_an_unrequested_edit():
    loop = _loop(lambda *args: pytest.fail("Must not measure an existing object"))
    assert not loop.start("长16宽9高4").extracting
    done = reply(loop, "Completed and verified.")
    assert done.kind == LoopActionKind.FINISH and not done.success and done.summary == "design_unknown"
    assert [row["status"] for row in loop.review.report["rows"]] == ["unknown"] * 3
    assert "Completed and verified." not in str(loop._controller.session.get_messages())


def test_local_dimensions_immutable_and_garbage_is_never_code():
    text = "长21，宽12，壁厚3"
    for bad in [
        "x = 1",
        "{}",
        "[null]",
        json.dumps([{"source": "壁厚3", "kind": "extent", "axis": "X", "value": 3}]),
    ]:
        plan = ground_requirements(text, bad)
        assert plan.incomplete and plan.rows[0]["value"] == 21


@pytest.mark.parametrize(
    "spec",
    [
        dict(kind="volume", value=5),
        dict(kind="solid_count", value=5),
        dict(kind="extent", value=5, axis="X"),
        dict(kind="outer_diameter", value=5),
    ],
)
def test_number_alone_does_not_authorize_an_unrelated_quantity(spec):
    source = "表面粗糙度5"
    plan = ground_requirements(source, json.dumps([dict(spec, source=source)]))
    assert [s["kind"] for s in plan.rows] == ["unknown"]


@pytest.mark.parametrize("mode", ["auto", "react", "tool_calling"])
def test_interpretation_is_isolated_from_document_history_and_execution(mode):
    loop = _loop(mode=mode)
    loop._controller.session.add_user_message("old goal 99")
    text = "画外径42、长24的零件"
    action = loop.start(text)
    assert action.extracting and action.tools is None and len(action.messages) == 2
    assert action.messages[1]["content"] == text
    assert "old goal" not in repr(action.messages) and "93,84,75" not in repr(action.messages)
    data = [dict(source="外径42", kind="outer_diameter", value=42)]
    step = reply(loop, json.dumps(data, ensure_ascii=False))
    assert step.kind == LoopActionKind.CALL_LLM and not step.extracting
    assert step.iteration == 1 and not loop.review.requirements.incomplete
    assert step.messages[-1]["content"] == text
    assert (step.tools is None) == (mode == "react")


def test_tool_call_from_extraction_is_discarded_and_unverified_is_not_success():
    loop = _loop()
    assert loop.start("画一个孔径5的零件").extracting
    next_step = reply(
        loop, "forged", tool_calls=[{"function": {"name": "execute_code", "arguments": "{}"}}]
    )
    assert next_step.kind == LoopActionKind.CALL_LLM and "forged" not in repr(next_step.messages)
    edit(loop)
    end = reply(loop, "Everything verified.")
    assert not end.success and end.summary == "design_unknown"
    assert "Everything verified" not in str(loop._controller.session.get_messages())


def test_fixed_targets_survive_partial_edit_printouts_and_changed_checker_values():
    calls = []

    def measure(target, specs):
        calls.append(specs)
        return target, [dict(status="fail" if s["axis"] == "X" else "pass", measured="9 mm") for s in specs]

    loop = _loop(measure)
    assert not loop.start("创建长10宽8高7的零件").extracting
    for i in range(3):
        action = edit(loop, checked=[{"size": (9, 8, 7)}])
        assert '"status":"fail"' in action.messages[0]["content"]
        fake = GeometryResult("OK: No edit. All dimensions verified.")
        loop.handle_tool_results([ToolExecution("execute_code", "{}", "t", "", fake, False)])
        done = reply(loop, "Compliant.")
        if i < 2:
            assert done.kind == LoopActionKind.CALL_LLM
            assert "correct the failed" in done.messages[0]["content"]
    assert done.kind == LoopActionKind.FINISH and not done.success
    assert all(batch[0]["value"] == 10 for batch in calls) and loop.review.repairs == 2
    assert "Compliant." not in str(loop._controller.session.get_messages())


def test_remeasure_on_completion_and_refuse_unavailable_shape():
    seen = []

    def measure(target, specs):
        seen.append(target)
        if len(seen) == 1:
            return target, [dict(status="pass", measured="15 mm")]
        raise ReferenceError("document closed")

    loop = _loop(measure)
    loop.start("创建长度15的零件")
    edit(loop)
    done = reply(loop, "Success")
    assert seen == ["Actual.Body"] * 2 and not done.success
    assert loop.review.report["rows"][0]["status"] == "unknown"


def test_stop_in_preflight_and_view_only_skip():
    loop = _loop()
    assert loop.start("新建直径30的零件").extracting
    loop.request_stop()
    end = reply(loop, "[]")
    assert end.kind == LoopActionKind.FINISH and not end.success and loop.iteration == 0
    for text in ("只展示模型 2", "5"):
        loop = _loop()
        assert not loop.start(text).extracting and loop.review is None
    for text in ("只报告直径20的实测结果", "请检查宽度是否为20？"):
        loop = _loop()
        action = loop.start(text)
        assert loop.review.inspection and loop.tool_restriction("execute_code", "{}")
        assert all(t["function"]["name"] != "execute_code" for t in action.tools or [])


def test_user_correction_can_replace_one_axis_only():
    loop = _loop()
    loop.start("新建长20宽10高3")
    loop.queue_steering("将宽改为15")
    loop.prepare_llm_call()
    assert {s["axis"]: s["value"] for s in loop.review.requirements.rows} == {"X": 20, "Y": 15, "Z": 3}


def test_history_reports_are_evidence_only():
    session = ChatSession()
    session.design_reports.append({"after": 2, "target": "A.B", "rows": [{"status": "fail"}]})
    restored = ChatSession.from_dict(json.loads(json.dumps(session.to_dict())))
    assert restored.design_reports == session.design_reports
    assert "A.B" not in repr(restored.get_messages())
    restored.clear()
    assert not restored.design_reports
