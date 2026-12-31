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
