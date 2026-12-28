"""A counted noun is explicit evidence, not a unit or a selector for one hole."""
import json

import pytest

from agent.design_state import merge_targets
from core.design_requirements import ground_requirements, preserved_bore_references


def _bore(source, **values):
    return dict(kind="bore_group", source=source, **values)


def _ground(text, *rows):
    return ground_requirements(text, json.dumps(rows, ensure_ascii=False))


@pytest.mark.parametrize("given", [{"count": 2}, {}])
def test_counted_edit_replaces_the_group_diameter_and_keeps_positions(given):
    text = "只把两个通孔的直径改为 9 毫米，其余保持不变。"
    source = "两个通孔的直径改为 9 毫米"
    target = _bore(source, through=True, diameter=9, **given)
    result = _ground(text, target)
    assert result.rows == [dict(target, count=2)]
    old = _bore("已有孔组", count=2, diameter=5, through=True, axis="Z",
                positions=[{"X": 3, "Y": 2}, {"X": 13, "Y": 2}])
    assert merge_targets([old], result.rows, text).rows == [dict(old, diameter=9, source=source)]


@pytest.mark.parametrize("word,count", [
    ("一个", 1), ("两处", 2), ("二个", 2), ("三个", 3), ("十个", 10), ("十二个", 12),
    ("二十个", 20), ("三十二个", 32),
])
def test_explicit_count_requires_no_positions_and_is_never_unit_scaled(word, count):
    source = f"开{word}直径1深2的盲孔"
    target = _bore(source, count=count, diameter=10, depth=20, through=False)
    text = f"单位厘米。{source}。"
    assert _ground(text, target).rows == [target]
    wrong = _ground(text, dict(target, count=count + 1))
    assert wrong.incomplete and not any(r["kind"] == "bore_group" for r in wrong.rows)


def test_different_groups_bind_only_to_their_own_words():
    a = _bore("两个通孔直径6", count=2, diameter=6, through=True)
    b = _bore("三处盲孔深4", count=3, through=False, depth=4)
    text = f"创建一个长方体。{a['source']}，{b['source']}。"
    assert _ground(text, a, b).rows == [a, b]
    combined = _bore(text, count=3, diameter=6, depth=4)
    result = _ground(text, combined)
    assert result.incomplete and not any(r["kind"] == "bore_group" for r in result.rows)


def test_count_only_is_valid_evidence_but_an_unchanged_count_is_not_an_edit():
    group = _bore("十二个通孔", count=12, through=True)
    assert _ground("钻十二个通孔", group).rows == [group]
    text = "只把宽改为18，十二个通孔保持不变。"
    assert list(preserved_bore_references(text))[0][2:] == (12, True)
    assert _ground(text, group).rows == [{"kind": "extent", "axis": "Y", "value": 18, "source": "宽改为18"}]


@pytest.mark.parametrize("prefix", [
    "其中", "第", "任意", "两个通孔中的", "约",
])
def test_subset_range_or_ordinal_cannot_change_the_entire_group(prefix):
    source = "一个通孔的直径改为9"
    text = f"只把{prefix}{source}，其余保持不变。"
    for quote in (source, prefix + source, "通孔的直径改为9"):
        result = _ground(text, _bore(quote, count=1, through=True, diameter=9))
        assert result.incomplete and not any(r["kind"] == "bore_group" for r in result.rows)


@pytest.mark.parametrize("phrase", ["两三个", "两至三个", "约三个", "至少三个", "两个或三个"])
def test_ambiguous_counts_never_authorize_an_exact_number(phrase):
    source = f"{phrase}通孔直径3"
    result = _ground(source, _bore(source, count=3, diameter=3, through=True))
    assert result.incomplete and not any(r["kind"] == "bore_group" for r in result.rows)


def test_clipping_the_count_or_borrowing_it_from_the_stock_is_rejected():
    for text, quote in (("十一个通孔直径5", "一个通孔直径5"), ("一个板上开通孔直径5", "一个板上开通孔直径5")):
        result = _ground(text, _bore(quote, count=1, diameter=5, through=True))
        assert result.incomplete and not any(r["kind"] == "bore_group" for r in result.rows)


@pytest.mark.parametrize("prefix,target,position", [
    ("在顶面钻", _bore("直径8深6的盲孔", diameter=8, depth=6, through=False), {"X": 8, "Y": -6}),
    ("在左侧钻", _bore("直径6的通孔", diameter=6, through=True), {"X": -3, "Y": 2}),
    ("从起始面钻", _bore("直径6深8的盲孔", diameter=6, depth=8, through=False), {"X": 17, "Z": 4}),
])
def test_unique_short_quote_recovers_the_classifier_and_binds_the_position(prefix, target, position):
    axis, = set("XYZ") - position.keys()
    coords = "、".join(f"{axis}={value}" for axis, value in position.items())
    source = f"一个{target['source']}，孔轴位于 {coords}"
    result = _ground(f"{prefix}{source}。", target)
    assert result.rows == [dict(target, count=1, axis=axis, positions=[position], source=source)]


def test_recovered_count_must_agree_with_the_coordinate_list():
    target = _bore("直径6的通孔", diameter=6, through=True)
    source = "两个直径6的通孔，孔轴的世界 XY 坐标分别是(1,2)和(8,4)"
    assert _ground("钻" + source, target).rows == [dict(
        target, source=source, count=2, axis="Z", positions=[{"X": 1, "Y": 2}, {"X": 8, "Y": 4}],
    )]
    assert _ground("钻两个直径6的通孔，孔轴位于 X=1、Y=2", target).incomplete
