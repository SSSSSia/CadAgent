"""The same geometry may have different obligations. Only users set these targets."""
import json

import pytest

from agent.design_review import DesignReview, needs_review
from agent.design_state import bare, merge_targets, previous_constraints
from core.design_requirements import ground_requirements, supported_requirement
from core.section_requirements import parse, release, valid_cut_section


def spec(text):
    rows = ground_requirements(text).rows
    assert len(rows) == 1 and rows[0]["source"] in text
    return bare(rows[0])


@pytest.mark.parametrize("text", [
    "两条直槽必须等宽", "做个外壳，两处必须同宽。", "一对切口宽度必须相同", "两道槽宽度是否一致？",
    "画一个带两道等宽槽的实体", "设计一个有两道槽的结构，两槽等宽",
    "two parallel slots of equal width", "Make two notches of the same width", "两槽等宽",
])
def test_only_equality(text):
    assert spec(text) == dict(kind="cut_section", equal=True, count=2)


@pytest.mark.parametrize("text", [
    "两槽不需要宽度相同", "两处可以不等宽", "两槽不必等宽", "两条槽不要求相同宽度", "两道槽允许不等宽", "两槽宽度可不同",
    "两个缺口允许开边", "表面有两道开口", "two grooves need not be equal width", "两处宽度可以不一样",
    "做个宽 28 mm 的方块并开槽", "开一条槽，整体宽20mm", "做一个宽度10mm的方形框，带缺口",
])
def test_no_implicit_relation(text):
    assert not any(row["kind"] == "cut_section" for row in ground_requirements(text).rows)


def test_mixed_dimensions():
    rows = ground_requirements("新建 74×61×21 长方体，底面开两条沿Y贯穿的8 mm宽槽，深4mm，中心X分别为14mm和46mm。").rows
    assert [bare(r) for r in rows if r["kind"] != "extent"] == [
        dict(kind="cut_section", count=2, width=8, depth=4, along="Y", through=True, face="-Z",
             axis="X", datum="center", positions=[14, 46])]
    assert [r["value"] for r in rows if r["kind"] == "extent"] == [74, 61, 21]
    assert spec("2 slots 5 mm wide centered at X=5 and 14 mm") == dict(
        kind="cut_section", count=2, axis="X", width=5, datum="center", positions=[5, 14])


@pytest.mark.parametrize(("text", "target"), [
    ("两处都要 8 mm 宽，其他不动", dict(count=2, width=8)),
    ("两处都要8±0.01mm宽", dict(count=2, width=8, width_tolerance=.01)),
    ("做一个有两条槽的零件，槽宽3 mm", dict(width=3, count=2)),
    ("沿Z贯穿，开一条X宽4mm的槽", dict(width=4, count=1, through=True, axis="X", along="Z")),
    ("第二处左边界固定在 X=42 mm", dict(index=2, axis="X", positions=[42], datum="min")),
    ("第2条凹槽右边缘在 X=-1.1 cm", dict(index=2, axis="X", positions=[-11], datum="max")),
    ("两条槽宽0.8±0.02厘米，中心 X=2、4 cm", dict(count=2, width=8, width_tolerance=.2, positions=[20, 40],
                                          axis="X", datum="center")),
    ("在 Y=2cm 的截面，两道槽沿 X 等宽", dict(count=2, axis="X", along="Y", station=["Y", 20], equal=True)),
    ("两道槽，中心距Y最大面分别为 25 和 8 mm", dict(count=2, axis="Y", datum="center", positions=[25, 8],
                                      relative="max")),
    ("槽宽5毫米，中心离 X 最小面 7 mm", dict(width=5, axis="X", datum="center", positions=[7], relative="min")),
    ("两道槽不允许开边", dict(count=2, closed=True)),
    ("切削截面保持完整", dict(closed=True)),
    ("两道槽允许开边，槽宽3 mm", dict(count=2, width=3)),
])
def test_exact_wording(text, target):
    assert spec(text) == dict(kind="cut_section", **target)
    assert release(text)[1] is ("允许开边" in text and "不允许" not in text)


@pytest.mark.parametrize("text", [
    "开两道槽，不要求宽8mm", "两道槽不需要宽度是6mm", "不要把槽宽改为8mm",
    "两条槽不会等宽", "两道槽宽度约4毫米", "两道槽不得等宽", "两槽宽度分别为 4 mm 和 7 mm", "槽宽10或12mm", "槽宽0mm",
    "槽宽沿Y，沿Y贯穿，宽7mm", "两道槽至少8mm宽",
    "两槽宽5mm，中心在X=8和Y=11", "槽宽度5±8mm", "两槽宽5 mm，宽度12 mm",
])
def test_ambiguous_does_not_become_a_firm_target(text):
    assert ground_requirements(text).incomplete
    assert not any(row["kind"] == "cut_section" for row in ground_requirements(text).rows)


@pytest.mark.parametrize("fields", [
    {"width": True}, {"width": 10**500}, {"width": float("nan")}, {"equal": "yes"}, {"count": 0},
    {"count": 33}, {"index": 0}, {"positions": [1, 1], "datum": "min"}, {"positions": [1]},
    {"axis": "X", "along": "X"}, {"face": "Z"}, {"station": ["Y", 30]}, {"equal": True, "index": 2},
    {"relative": "max"}, {"station": ["Y", 2], "along": "Y", "through": True},
    {"width_tolerance": -1}, {"assumed": True}, {"source": "text"}, {"notes": "test"},
])
def test_persisted_data_is_validated(fields):
    assert not valid_cut_section({"kind": "cut_section", "width": 4, **fields})


def test_unresolved_location_keeps_independent_dimensions():
    grounded = ground_requirements("槽宽5毫米，中心距左面7mm")
    assert grounded.incomplete
    assert [bare(r) for r in grounded.rows if r["kind"] != "unknown"] == [
        dict(kind="cut_section", width=5)]


def test_local_source_only():
    text = "两道槽等宽"
    assert needs_review(text)
    assert not needs_review("只调整视图")
    assert parse("一" * 12001 + text) is None
    assert not supported_requirement(spec(text), text)
    review = DesignReview(text, None)
    assert not review.collecting
    review.accept_proposal(json.dumps([dict(kind="cut_section", count=2, width=8, source=text)]))
    assert bare(review.requirements.rows[0]) == dict(kind="cut_section", count=2, equal=True)
    review.report = {"revision": 1, "rows": [{"status": "pass"}]}
    review.steer("两处都改成9mm宽，允许不等宽")
    assert review.revision == 2 and not review.report
    assert [bare(r) for r in review.requirements.rows] == [dict(kind="cut_section", count=2, width=9)]


def test_only_replace_changes_and_keep_peers():
    source = "两道槽等宽，宽6mm，中心X=13、28mm"
    old = previous_constraints({"constraints": ground_requirements(source).rows})
    text = "两道槽允许不等宽，将第二道槽改为宽7mm，其他不变"
    rows = merge_targets(old, ground_requirements(text).rows, text).rows
    assert [bare(r) for r in rows] == [
        dict(kind="cut_section", axis="X", count=2, index=1, width=6),
        dict(kind="cut_section", axis="X", count=2, datum="center", positions=[13, 28]),
        dict(kind="cut_section", axis="X", count=2, index=2, width=7),
    ]
    assert all(r["inherited"] and r["source"] == source for r in rows[:-1])
    assert rows[-1]["source"] == text
    assert all(supported_requirement(bare(r)) for r in rows)


def test_local_position_supersedes_only_one_coordinate():
    old = previous_constraints({"constraints": ground_requirements("两条槽等宽，中心 X=11、45").rows})
    text = "第二道槽中心改到 X=48，其他不变"
    merged = merge_targets(old, ground_requirements(text).rows, text)
    assert not merged.incomplete
    assert sorted((r["index"], r["positions"]) for r in merged.rows if "positions" in r) == [(1, [11]), (2, [48])]
    assert any(r.get("equal") for r in merged.rows)
    assert all(supported_requirement(bare(r)) for r in merged.rows)


@pytest.mark.parametrize("text", [
    "只把第二道槽的宽度改为9mm，中心不变，其他不动",
    "把第一道槽左边界改到 X=-17 mm，其他不动",
    "两处都要8mm宽，其他不变",
    "两边的槽都要 8 mm 宽，其余保持不变",
    "请把两条槽改为等宽，以第一条为准，其余不变",
    "两条槽允许不等宽，将第二条槽宽改为8毫米，其他不动",
])
def test_bounded_authority(text):
    from core.section_change import authority
    auth = authority(text, spec(text))
    assert auth
    assert auth.reference == int("以第一条为准" in text)


@pytest.mark.parametrize("tail", [
    "，再加倒角", "，给出加工建议", "，导出STEP", "，不要这么改", "，第三处改到 X=11",
    "，允许加料", "，旋转", "，选右边之外的", "，保留中心孔", "，同时让边缘对齐底面",
])
def test_measurement_does_not_authorize_a_second_instruction(tail):
    from core.section_change import authority
    text = "只把第二道槽宽改成6mm，其他不动" + tail
    parsed = parse(text)
    assert not parsed or authority(text, bare(parsed.row)) is None


def test_an_explicit_master_releases_only_the_other_width():
    old = previous_constraints({"constraints": [spec_with_source("第一道槽宽8mm"),
                                                 spec_with_source("第二道槽宽6mm"),
                                                 spec_with_source("第二道槽中心在X=43mm")]})
    text = "请把两条槽改为等宽，以第一条为准，其余不变"
    merged = merge_targets(old, ground_requirements(text).rows, text)
    assert [r["width"] for r in merged.rows if "width" in r] == [8]
    assert [r["positions"] for r in merged.rows if "positions" in r] == [[43]]
    assert merged.rows[-1]["equal"] and all(supported_requirement(bare(r)) for r in merged.rows)


def spec_with_source(text):
    return dict(spec(text), source=text)


def test_ui_projects_only_host_readings_of_a_live_output():
    from ui.turn_progress import document_lines
    row = dict(spec_with_source("两道槽宽8mm"), status="pass", measured="ignored",
               section_reading=dict(axis="Y", spans_mm=[[1, 9.03], [14, 22]]))
    live = dict(identity="id", target="D.Object", snapshot={})
    report = dict(rows=[row], target="D.Object", coverage={"complete": False})
    assert "8.03" in document_lines(live, report)[0]
    for override in ({"historical": True}, {"stale": True}, {"target": "D.Other"}, {"restored": True}):
        assert document_lines(live, {**report, **override}) == []
    for val in ("<b>fake</b>", [[0, 1, 2]], [[0, float("inf")]], [[0, True]]):
        row["section_reading"]["spans_mm"] = val
        assert document_lines(live, report) == []


def test_informational_cuts_are_not_constraints_or_live_after_changes():
    from ui.intent_report import render_intent
    from ui.theme import _LIGHT_COLORS
    data = dict(stage="document", cut_sections=[dict(
        source="<b>unsafe</b>", instance=2, size_mm=[2.5, 25, 4], min_mm=[1, -5, 0])])
    shown = render_intent(data, _LIGHT_COLORS)
    assert "&lt;b&gt;unsafe" in shown and "<b>unsafe" not in shown and "2.5" in shown
    assert "2.5" not in render_intent(dict(data, stage="stale"), _LIGHT_COLORS)


@pytest.mark.parametrize(("text", "kind", "values"), [
    ("新建实体，最小角点为（3，3，3）cm。", "min", [30, 30, 30]),
    ("最小角点 (1 cm, 2 mm, -0.2 inch)", "min", [10, 2, -5.08]),
    ("maximum corner at (1, 2, 3) cm", "max", [10, 20, 30]),
    ("最大角 (2, 5, 7) cm", "max", [20, 50, 70]),
])
def test_corner_binds_each_axis_once(text, kind, values):
    target = ground_requirements(text)
    assert not target.incomplete
    assert [bare(row) for row in target.rows] == [
        dict(axis=axis, value=value, kind=kind) for axis, value in zip("XYZ", values)]


def test_corner_of_a_feature_or_face_center_is_not_a_world_corner():
    assert not any(r["kind"] in ("min", "max") for r in ground_requirements("槽的最小角点（1,2,3）").rows)
    target = ground_requirements("底面的中心为 (5,5,5)")
    assert target.incomplete
    assert [r.get("axis") for r in target.rows if r["kind"] == "min"] == ["Z"]


def test_coordinates_in_adjacent_group_qualifier_preserve_source_and_units():
    text = "三道槽宽0.5 cm。这三道槽的 Z 中心分别在1、2、4 cm。"
    assert spec(text) == dict(kind="cut_section", count=3, width=5, datum="center",
                              positions=[10, 20, 40], axis="Z")
    assert ground_requirements(text).rows[0]["source"] == text[:-1]


@pytest.mark.parametrize("text", [
    "三条槽宽5。两个槽的中心在X=10、20。",
    "两个切口等宽。另两个切口宽 6 mm。",
    "两槽宽5。两槽X中心为14和14。",
    "三条槽宽3，中心X分别为14和22。",
    "两道槽等宽。这两个孔的中心位于X=8和18。",
    "两处直槽等宽。上方有凸起。两处直槽中心在X=9和18。",
])
def test_never_join_different_groups_or_conflicting_locations(text):
    rows = ground_requirements(text)
    assert rows.incomplete
    assert not any("positions" in r and r["kind"] == "cut_section" for r in rows.rows)


@pytest.mark.parametrize(("text", "axis", "distance", "order", "rank"), [
    ("只将 Z 最大的槽沿 -Z 移动 1.5 mm，其他不变。", "Z", -1.5, 0, "最大"),
    ("将第三条槽沿着Y负方向平移0.25厘米，保持其余不变", "Y", -2.5, 3, ""),
    ("只把第2处切口往世界＋x移动.5 mm", "X", .5, 2, ""),
    ("请仅把 X 坐标较小的那条槽向 x 正方向移动 200 微米。", "X", .2, 0, "较小"),
])
def test_relative_distance_requires_original_geometry(text, axis, distance, order, rank):
    from core.section_change import Motion, motion
    shift = motion(text)
    assert shift == Motion(axis, distance, rank, order)
    with pytest.raises(ValueError):
        shift.target(None)


@pytest.mark.parametrize("text", [
    "只把第一道槽向+Y移动 1mm，再加圆角",
    "只把 X 最大的那条槽向 +Y 移动 1 mm，其余不变",
    "请勿把第三条槽向+Z移动1毫米，其余不变",
    "把第二处切口沿+X移动1mm",
    "只把第二处切口沿+X移动1mm？",
    "只将第一道槽沿+X移动0毫米",
    "只将第一道槽沿+X移动-1毫米",
    "只将第一道槽沿+X移动5度",
    "只将第一道槽沿+X移动1或2毫米",
    "只将第一道槽沿X移动1毫米",
    "只把第二道槽向 +X 移动 1.2 mm，保留中心孔",
])
def test_do_not_infer_motion_or_expand_authority(text):
    from core.section_change import motion
    assert motion(text) is None


def test_left_reference_needs_real_x_order():
    from core.section_change import authority
    text = "请把两条槽改为等宽，以左槽为准，其余不变"
    assert authority(text, spec(text)).side_reference
    text = "请把两条槽改为等宽，以第一条为准，其余不变"
    assert not authority(text, spec(text)).side_reference


@pytest.mark.parametrize(("request_text", "axis", "low", "high", "first", "last"), [
    ("做一个 78×20×45 mm 的方块，最小角点在 (-3,8,4)。"
     "左侧面开三个沿 Y 贯通的直槽，Z方向宽5，深3。三道槽的 Z 中心分别在10、22、40 mm。",
     "Z", [-3, 8, 4], [75, 28, 49], [-3, 8, 7.5], [0, 28, 42.5]),
    ("新建长方体，最小角点 (5,1,-2)，尺寸 21×42×13。"
     "顶面开两条沿 X 贯通的直槽，宽3，深2，中心Y分别在10和30。",
     "Y", [5, 1, -2], [26, 43, 11], [5, 8.5, 9], [26, 31.5, 11]),
    ("做一个 30×40×13 的长方体，最大角点 (15,20,13)。"
     "底面开两道沿Y贯穿的X宽4的槽，深3，中心X=-5、6。",
     "X", [-15, -20, 0], [15, 20, 13], [-7, -20, 0], [8, 20, 3]),
])
def test_only_fully_located_material_can_authorize_local_creation(request_text, axis, low, high, first, last):
    from agent.contract_plan import feature_plan
    from core.operation_contract import construction
    from core.requirement_coverage import creation_coverage
    contract = construction(request_text)
    assert contract is not None
    rows = contract.rows
    assert creation_coverage(request_text, rows, {}) == ([], [], True)
    stock, *cuts = rows[0]["regions"]
    assert stock == dict(type="box", low=low, high=high)
    assert cuts[0]["low"] == first and cuts[-1]["high"] == last
    section = rows[-1]
    assert section["axis"] == axis and len(cuts) == section["count"]
    assert all(r["operation"] == "cut" for r in cuts)
    assert all(r["source"] in request_text and supported_requirement(bare(r)) for r in rows)
    drivers = feature_plan(contract)["params"]
    assert [v for k, v in drivers.items() if k.endswith("_center_" + axis)] == section["positions"]
    rows[0]["regions"].pop()
    assert creation_coverage(request_text, rows, {}) != ([], [], True)
    assert len(contract.rows[0]["regions"]) == len(cuts) + 1


@pytest.mark.parametrize(("quoted", "replacement"), [
    ("最小角点 (5,1,-2)，", ""), ("最小角点", "参考点"), ("长方体", "整体"),
    ("21×42×13", "21×42"), ("新建", "只检查"), ("顶面", ""), ("开两条", "开几条"),
    ("贯通", ""), ("沿 X", "沿 Y"), ("宽3", "等宽"), ("宽3", "宽3±0.2"),
    ("宽3", "宽3且斜面"), ("深2", "深20"), ("深2", "深约2"), ("10和30", "10"),
    ("10和30", "10和11"), ("10和30", "2和30"), ("中心Y", "相对中心Y"),
    ("。", "，并加圆角。"), ("。", "，其余听你的。"), ("。", "。另开一孔。"),
    ("。", "。生成工程图。"), ("。", "？"), ("。", "，不要执行。"),
])
def test_no_local_shortcut_with_incomplete_or_conflicting_text(quoted, replacement):
    from core.operation_contract import construction
    text = "新建长方体，最小角点 (5,1,-2)，尺寸 21×42×13。顶面开两条沿 X 贯通的直槽，宽3，深2，中心Y分别在10和30。"
    assert construction(text)
    before, _, after = text.rpartition(quoted)
    assert construction(before + replacement + after) is None


@pytest.mark.parametrize("cut", [
    "右侧面开两道等宽的槽", "顶面开两道宽3mm的槽，允许开边", "顶面两道槽不允许开边",
])
def test_partial_subtraction_must_not_require_full_uncut_material(cut):
    text = "新建方块，最小角点 (0,0,0)，尺寸 28×48×32。" + cut
    rows = ground_requirements(text).rows
    assert not any(r["kind"] == "material" for r in rows)
    assert len([r for r in rows if r["kind"] in ("min", "extent")]) == 6
    assert any(r["kind"] == "cut_section" for r in rows)


@pytest.mark.parametrize(("position", "edges"), [
    ("Y最小值分别为9和31", [(9, 12), (31, 34)]),
    ("Y最大值分别为9和31", [(6, 9), (28, 31)]),
    ("中心距Y最大面分别为 35 和 11 mm", [(11.5, 14.5), (35.5, 38.5)]),
    ("中心距Y最小面分别为 12 和 27 mm", [(10.5, 13.5), (25.5, 28.5)]),
])
def test_complete_subtractions_with_independent_datum_and_origin(position, edges):
    from core.operation_contract import construction
    text = "新建方块，最小角点 (0,0,0)，尺寸 28×48×32。右侧面开两道沿 Z 贯通的槽，宽3，深2，" + position
    rows = ground_requirements(text).rows
    assert rows == construction(text).rows
    assert rows[0]["kind"] == "material"
    assert [(c["low"][1], c["high"][1]) for c in rows[0]["regions"][1:]] == edges
    assert all(r["source"] in text for r in rows)


@pytest.mark.parametrize("bad", [
    "X从1到23，Y从0到10", "X从1到23，Y从0到10，X从4到9",
    "X从1到23，Y从0到10，Z从4到2", "X从1到23，Y从0到10，Z从4cm到8",
    "X从1到23，Y从0到10，Z从4到8立方毫米", "X从1到23，Y从0到10，Z从4到8，棱边倒角",
])
def test_stock_requires_distinct_axes_consistent_units_and_no_additional_instructions(bad):
    from core.operation_contract import construction
    assert construction("做一个长方体，" + bad + "。顶面开两条沿 Y 贯通的槽，宽2，深1，中心X=4、8。") is None


@pytest.mark.parametrize(("text", "axis", "dst", "src", "anchor"), [
    ("只将第三条槽的宽度调为与第一条槽相同，固定第三条槽的 Z 最大值，其余不变。", "Z", 3, 1, "max"),
    ("仅把第一道槽改为与第三道同宽，保持第一道槽的 Y 最小值，其他不变。", "Y", 1, 3, "min"),
    ("请将第2道切口宽度设为与第1道切口一样宽，保留第2道切口的 X 中心线，其他部位不变。", "X", 2, 1, "center"),
])
def test_target_and_reference_keep_independent_roles(text, axis, dst, src, anchor):
    from core.section_change import relative_edit, CopyWidth
    assert needs_review(text)
    assert relative_edit(text) == CopyWidth(axis, dst, src, anchor)


@pytest.mark.parametrize(("part", "replacement"), [
    ("第一道同宽", "第三道同宽"), ("保持第三道", "保持第二道"), ("第三道槽改", "第三道切口改"),
    ("第一道同宽", "第一道相同"), ("Y", ""), ("同宽", "一样高"), ("保持", "不要保持"),
    ("只把", "不要把"), ("，其他不变", "，再移动第四道"), ("其他不变", "其他不变？"),
])
def test_missing_or_contradictory_role_cannot_authorize_width_transfer(part, replacement):
    from core.section_change import relative_edit
    text = "只把第三道槽改为与第一道同宽，保持第三道槽的 Y 最小值，其他不变"
    assert relative_edit(text)
    assert relative_edit(text.replace(part, replacement)) is None


@pytest.mark.parametrize("tail", [
    "在一侧开两道缺口，允许不等宽", "表面开三道槽，尺寸你定", "上表面切除一部分，比例自由",
])
def test_open_dimensions_do_not_turn_stock_into_final_material(tail):
    text = "新建方块，最小角点 (0,0,0)，尺寸 28×48×32。" + tail
    rows = ground_requirements(text).rows
    assert {r["kind"] for r in rows} == {"extent", "min"}
    assert len(rows) == 6


def test_negated_subtraction_keeps_a_fully_specified_block():
    text = "新建方块，最小角点 (0,0,0)，尺寸 28×48×32。不要开槽。"
    assert [r["kind"] for r in ground_requirements(text).rows] == ["material"]
