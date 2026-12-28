"""Only the user's property/number pairs may become geometric checks."""

import json

import pytest

from core.design_requirements import classify_revision, ground_requirements


def _ground(text, *rows):
    return ground_requirements(text, json.dumps(rows, ensure_ascii=False))


def _bore(source, **kwargs):
    return dict(kind="bore_group", source=source, **kwargs)


def test_positions_belong_to_the_same_group_as_diameter_depth_and_passage():
    source = "钻一个直径6深8的盲孔"
    coords = "孔轴位于 X=6、Y=-8"
    text = source + "，" + coords
    target = _bore(source, diameter=6, depth=8, through=False)
    plan = _ground(text, target, dict(kind="unknown", source=coords))
    assert plan.rows == [dict(target, source=text, axis="Z", count=1, positions=[{"X": 6, "Y": -8}])]
    assert _ground(text, plan.rows[0]).rows == plan.rows
    separate = _bore(coords, axis="Z", positions=[{"X": 6, "Y": -8}])
    assert _ground(text, separate, target).rows == plan.rows
    assert _ground(text, target, dict(kind="unknown", source=text)).incomplete


def test_position_list_is_ordered_by_the_named_axes_not_a_default_xy_projection():
    source = "沿 X 轴钻两个直径5的通孔"
    text = source + "，孔轴的世界 ZY 坐标分别是 (-1,2) 和 (3,8)"
    target = _bore(source, axis="X", diameter=5, through=True)
    expected = dict(target, source=text, count=2, positions=[{"Z": -1, "Y": 2}, {"Z": 3, "Y": 8}])
    assert _ground(text, target).rows == [expected]
    assert _ground(text, dict(target, count=2)).rows == [expected]
    assert _ground(text, expected).rows == [expected]
    assert _ground(text, dict(expected, positions=[{"Y": -1, "Z": 2}, {"Y": 3, "Z": 8}])).incomplete
    assert _ground(text, dict(expected, axis="Y")).incomplete
    assert _ground(text, dict(expected, center=[0, 1, 1])).incomplete


@pytest.mark.parametrize("text,axis", [
    ("孔轴位于X=-1, Y=2", "Z"), ("孔轴线 Z=5 X=1.3", "Y"), ("孔轴 YZ 坐标为(3,0)", "X")
])
def test_standalone_bore_location_never_invents_a_midpoint(text, axis):
    row, = _ground(text).rows
    assert row["axis"] == axis and row["kind"] == "bore_group"
    assert set(row["positions"][0]) == set("XYZ") - {axis}
    assert "center" not in row and "depth" not in row


@pytest.mark.parametrize("suffix", [
    "孔轴 X=1", "孔轴 X=1, Z=3", "孔轴 X=1、Y=2、Z=3", "孔轴 XY (1,2) 和 (1,2)",
    "孔轴 XX (1,2)", "孔轴坐标(1,2)", "孔轴 XY (1,2) 和 (3,4)", "局部孔轴 X=1,Y=2",
])
def test_unconfirmed_positions_remain_unknown_to_the_agent(suffix):
    source = "沿 Z 轴钻一个孔径6的通孔"
    plan = _ground(source + "，" + suffix, _bore(source, axis="Z", diameter=6, through=True))
    assert plan.incomplete and not any("positions" in row for row in plan.rows)


def test_ambiguous_owner_and_competing_hole_groups_must_not_reuse_points():
    a, b = _bore("孔径4", diameter=4), _bore("孔径5", diameter=5)
    assert _ground("孔径4和孔径5，孔轴 X=4,Y=5", a, b).incomplete
    text = "孔径4，孔轴 X=4,Y=5；孔径5，孔轴 X=5,Y=4"
    rows = _ground(text, a, b).rows
    assert [r["positions"] for r in rows] == [[{"X": 4, "Y": 5}], [{"X": 5, "Y": 4}]]
    assert _ground("两个孔径4的孔，孔轴 X=4,Y=5", _bore("孔径4的孔", diameter=4)).incomplete
    assert _ground("两个孔轴 X=4,Y=5").incomplete
    assert _ground("two hole axes at X=4,Y=5").incomplete


def test_revision_keeps_the_original_location_and_rejects_bad_saved_positions():
    from agent.design_state import merge_targets, previous_constraints

    old = _bore("旧孔", diameter=4, axis="Y", positions=[{"X": 3, "Z": 6}], count=1)
    update = _bore("孔径改为5", diameter=5)
    result = merge_targets(previous_constraints({"constraints": [old]}), [update], "孔径改为5")
    assert result.rows == [dict(old, diameter=5, source=update["source"])]
    for invalid in (None, [], [{"X": 1}], [{"Y": 1, "Z": 2}], [{"X": True, "Z": 1}],
                    [{"X": 1, "Z": 2}, {"X": 1, "Z": 2}]):
        with pytest.raises(ValueError):
            previous_constraints({"constraints": [dict(old, positions=invalid)]})


def test_swapped_diameter_and_depth_never_reach_the_geometry_checker():
    text = "创建长60宽40高12的实体，中心盲孔直径4深8"
    hole = _bore("中心盲孔直径4深8", diameter=4, depth=8, centered=True, through=False)
    wrong = _ground(text, dict(hole, diameter=8, depth=4))
    assert wrong.incomplete and not any(row["kind"] == "bore_group" for row in wrong.rows)
    plan = _ground(text, hole)
    assert not plan.incomplete and plan.rows[-1] == hole
    assert [row["value"] for row in plan.rows[:-1]] == [60, 40, 12]


@pytest.mark.parametrize("source, fields", [
    ("直径4深3的盲孔", dict(diameter=4, depth=3, through=False)),
    ("盲孔深4直径4", dict(diameter=4, depth=4, through=False)),
    ("blind bore diameter 0.4 cm depth 8 mm", dict(diameter=4, depth=8, through=False)),
    ("blind hole 4 mm diameter, 8 mm deep", dict(diameter=4, depth=8, through=False)),
    ("分布圆70上均布4个直径10通孔", dict(pcd=70, uniform=True, count=4, diameter=10, through=True)),
    ("沿直径80的节圆均布5个直径6通孔", dict(pcd=80, uniform=True, count=5, diameter=6, through=True)),
    ("直径7 cm的分布圆上均匀分布4个直径10 mm的贯穿孔",
     dict(pcd=70, uniform=True, count=4, diameter=10, through=True)),
    ("4个直径8孔分布于直径50的圆周上", dict(count=4, diameter=8, pcd=50)),
    ("5 holes Ø6 on a diameter 80 mm pitch circle", dict(count=5, diameter=6, pcd=80)),
    ("4 equally spaced holes Ø1cm on a 7 cm PCD", dict(count=4, uniform=True, diameter=10, pcd=70)),
    ("沿Y轴开孔，孔径5，孔中心坐标(1,-2,0) cm", dict(axis="Y", diameter=5, center=[10, -20, 0])),
    ("hole along the X axis, diameter 3, center (1,2,3)", dict(axis="X", diameter=3, center=[1, 2, 3])),
    ("中心通孔直径改为8", dict(diameter=8, centered=True, through=True)),
])
def test_valid_property_evidence(source, fields):
    spec = _bore(source, **fields)
    assert _ground(source, spec).rows == [spec]


@pytest.mark.parametrize("source, fields", [
    ("分布圆直径70上均布4个直径10通孔", dict(pcd=10, uniform=True, count=4, diameter=70, through=True)),
    ("沿直径80的节圆均布5个直径6通孔", dict(pcd=6, uniform=True, count=5, diameter=80, through=True)),
    ("分布圆70上均布4个直径10通孔", dict(pcd=70, uniform=True, count=10, diameter=4, through=True)),
    ("blind hole 4 mm diameter, 8 mm deep", dict(diameter=8, depth=4, through=False)),
    ("孔径4深0.8cm", dict(diameter=4, depth=0.8)),
    ("孔径4，角度30°", dict(diameter=4, depth=30)),
    ("孔径4，角度30°", dict(diameter=4, count=30)),
    ("孔径4，孔中心坐标(1,2,3)", dict(diameter=4, center=[2, 1, 3])),
    ("孔径4，孔中心坐标(1,2,3)", dict(diameter=4, centered=True, center=[1, 2, 3])),
    ("孔径4，位置X1 Y2，角度3", dict(diameter=4, center=[1, 2, 3])),
    ("孔径4", dict(diameter=4, axis="Z")),
    ("hole along X, diameter 4", dict(diameter=4, axis="Y")),
    ("4 mm holes", dict(count=4)),
    ("孔深3 cm³", dict(depth=3000)),
    ("孔半径4", dict(diameter=4)),
    ("孔径4深8，另孔径6深10", dict(diameter=4, depth=10)),
    ("通孔直径4，盲孔深8", dict(through=True, diameter=4, depth=8)),
    ("沿X轴开孔直径4", dict(diameter=4)),
    ("孔径4°", dict(diameter=4)),
])
def test_measurable_values_need_unambiguous_property_evidence(source, fields):
    plan = _ground(source, _bore(source, **fields))
    assert plan.incomplete and not any(row["kind"] == "bore_group" for row in plan.rows)


def test_clipped_quote_cannot_reinterpret_a_feature_as_overall_size():
    text = "外形尺寸60×40×12，壁厚2，中心盲孔直径4深8"
    plan = _ground(
        text,
        dict(kind="extent", axis="Z", source="厚2", value=2),
        dict(kind="outer_diameter", source="直径4", value=4),
        dict(kind="volume", source=text, value=8),
    )
    assert plan.incomplete
    assert [r["value"] for r in plan.rows if "value" in r] == [60, 40, 12]


@pytest.mark.parametrize("text", ["不要孔径4", "孔径4左右", "沿Y轴开孔径4"])
def test_omitted_context_still_requires_review(text):
    assert _ground(text, _bore("孔径4", diameter=4)).incomplete


def test_overall_center_cannot_be_reused_as_a_feature_position():
    text = "中心坐标(1,2,3)，另开孔径4"
    plan = _ground(text, _bore(text, center=[1, 2, 3], diameter=4))
    assert plan.incomplete and not any(r["kind"] == "bore_group" for r in plan.rows)


def test_scalar_roles_and_units_are_decided_from_text():
    text = "2 cm long, 10 mm wide, 3 mm thick"
    plan = _ground(text, dict(kind="extent", axis="X", value=10, source=text))
    assert not plan.incomplete
    assert [(r["axis"], r["value"]) for r in plan.rows] == [("X", 20), ("Y", 10), ("Z", 3)]
    assert _ground("角度高30°").incomplete
    assert _ground("实体数4 mm").incomplete


def test_complete_request_preserves_multiple_independent_groups():
    text = "画一个外径100、厚10、中心贯穿孔直径40、分布圆70上均布4个直径10通孔的零件，底面Z=0"
    plan = _ground(
        text,
        dict(source="外径100", kind="outer_diameter", value=100),
        dict(source="厚10", kind="extent", axis="Z", value=10),
        _bore("中心贯穿孔直径40", centered=True, diameter=40, through=True),
        _bore("分布圆70上均布4个直径10通孔", pcd=70, uniform=True, count=4, diameter=10, through=True),
    )
    assert not plan.incomplete and len(plan.rows) == 5


@pytest.mark.parametrize("text, intent", [
    ("将宽改为50", "edit"),
    ("只把宽改为50，其他保持不变", "preserve"),
    ("只把中心通孔直径改为8，其他保持不变", "preserve"),
    ("替换为长20、宽12、高8的长方体", "replace"),
    ("不要新建，只修改宽度", "preserve"),
    ("另起任务，做新零件", "replace"),
    ("创建一个实体，再添加孔", "replace"),
    ("在现有模型上添加孔", "edit"),
    ("change width to 50", "edit"),
    ("only change width to 50", "preserve"),
    ("set width to 50, keep all else unchanged", "preserve"),
    ("start over and create a new model", "replace"),
    ("do not create a new part, modify the width", "edit"),
    ("check the current model", "other"),
    ("宽50", "other"),
])
def test_revision_intent(text, intent):
    assert classify_revision(text) == intent


def test_partial_edits_still_have_measurable_targets():
    for text in ("将宽改为50", "只把宽改为50，其他保持不变"):
        assert _ground(text).rows == [dict(source="宽改为50", kind="extent", axis="Y", value=50)]
    spec = _bore("中心通孔直径改为8", diameter=8, centered=True, through=True)
    assert _ground("只把中心通孔直径改为8，其他保持不变", spec).rows == [spec]
