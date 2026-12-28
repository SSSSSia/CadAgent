"""Pure graph inversions. A returned patch is only a candidate for host review."""
from copy import deepcopy
import math

import pytest

from agent.bore_drivers import bore_candidates


def _plan(tool, **params):
    return {
        "params": params,
        "nodes": [
            dict(id="stock", op="box", size=[60, 60, 60], anchor="center"),
            dict(id="bit", op="cylinder", radius=2, **tool),
            dict(id="cut", op="cut", left="stock", right="bit"),
        ],
        "output": "cut",
    }


def _hole(center=(3, -5, 26), axis="Z", radius=2, depth=8, through=False):
    return dict(center=list(center), axis=axis, radius=radius, depth=depth, through=through, steps=[[radius, depth]])


def _through(x, y, radius=2):
    return _hole((x, y, 0), radius=radius, depth=60, through=True)


def _snap(*holes):
    return dict(bounds={a: [-30, 30] for a in "XYZ"}, solid_count=1, holes=list(holes),
                hole_count=len(holes), unsupported=[])


def _change(**fields):
    return dict(kind="bore_group", **fields)


def _blind():
    return _plan(dict(origin=[3, -5, 32], height="$alpha", axis="-Z"), alpha=10)


def _pair():
    plan = _plan(dict(start=[3, -5, -32], end=[3, -5, 32]), q=2)
    plan["nodes"][1]["radius"] = "$q"
    plan["nodes"].insert(2, dict(id="array", op="linear_pattern", input="bit", count=2, step=[6, -7, 0]))
    plan["nodes"][-1]["right"] = "array"
    return plan


@pytest.mark.parametrize("k", range(3))
@pytest.mark.parametrize("sign", [-1, 1])
@pytest.mark.parametrize("field", ["height", "start", "end", "center"])
def test_both_openings_each_axis_direct_and_reverse_endpoints(k, sign, field):
    origin, center, floor = [3, -5, 4], [3, -5, 4], [3, -5, 4]
    origin[k], center[k], floor[k] = sign*32, sign*26, "$d"
    if field in ("start", "end"):
        tool = {"start": origin, "end": floor}
        if field == "start":
            tool = dict(start=floor, end=origin)
        plan, target = _plan(tool, d=sign*22), sign*18
    else:
        tool = dict(origin=origin, axis=("-" if sign == 1 else "") + "XYZ"[k], height="$d")
        target = 14  # Target depth 12 plus 2 mm beyond the opening.
        if field == "center":
            origin[k], tool["anchor"] = sign*27, "center"
            target = 18
        plan = _plan(tool, d=10)
    snapshot = _snap(_hole(center, "XYZ"[k]))
    saved = deepcopy((plan, snapshot))
    assert bore_candidates(plan, snapshot, _change(depth=12, through=False)) == [{"d": target}]
    assert (plan, snapshot) == saved


def test_affine_center_and_height_share_a_driver_and_are_not_double_counted():
    # Center=31-depth/2, height=depth+2. Endpoints are 32 and 30-depth.
    plan = _plan(dict(origin=[3, -5, {"terms": {"a": -0.5}, "offset": 31}],
                      height={"terms": {"a": 1}, "offset": 2}, anchor="center"), a=8)
    assert bore_candidates(plan, _snap(_hole()), _change(depth=12)) == [{"a": 12}]


def test_two_separate_end_position_drivers_are_returned_for_host_disambiguation():
    plan = _plan(dict(origin=[3, -5, "$o"], height="$h", axis="-Z"), o=32, h=10)
    choices = bore_candidates(plan, _snap(_hole()), _change(depth=9))
    assert len(choices) == 2 and {"o": 31} in choices and {"h": 11} in choices
    # Translating the cutter down by 4 would no longer reach the opening.
    assert bore_candidates(plan, _snap(_hole()), _change(depth=12)) == [{"h": 14}]


def test_driver_names_and_other_unused_parameters_are_not_selection_signals():
    plan = _blind()
    plan["params"].update(depth=87, diameter=11, x=10)
    plan["nodes"][1]["radius"] = {"terms": {"x": -0.5}, "offset": 7}
    assert bore_candidates(plan, _snap(_hole()), _change(diameter=6)) == [{"x": 8}]


def test_nested_translations_use_the_measured_world_coordinates():
    plan = _blind()
    plan["nodes"].insert(2, dict(id="lift", op="translate", input="bit", offset=[10, -3, 0]))
    plan["nodes"][3]["right"] = "lift"
    plan["nodes"].append(dict(id="final", op="translate", input="cut", offset=[-2, 1, 6]))
    plan["output"] = "final"
    snapshot = _snap(_hole([11, -7, 32]))
    snapshot["bounds"] = {"X": [-32, 28], "Y": [-29, 31], "Z": [-24, 36]}
    assert bore_candidates(plan, snapshot, _change(depth=9)) == [{"alpha": 11}]


def test_exact_group_or_single_selector_must_account_for_every_moving_instance():
    snapshot = _snap(_through(9, -12), _through(3, -5))
    plan = _pair()
    assert bore_candidates(plan, snapshot, _change(diameter=6, through=True, count=2)) == [{"q": 3}]
    assert bore_candidates(plan, snapshot, _change(diameter=6, through=True)) == []
    assert bore_candidates(plan, snapshot, _change(diameter=6, axis="Z", positions=[{"X": 3, "Y": -5}])) == []
    snapshot["holes"][0]["center"][1] += 0.1
    assert bore_candidates(plan, snapshot, _change(diameter=6, count=2)) == []


@pytest.mark.parametrize("axis,sweep,xy", [
    ("Z", 360, [(7, -2), (2, 3), (-3, -2), (2, -7)]),
    ("-Z", 180, [(7, -2), (2, -7), (-3, -2)]),
    ("Z", -180, [(7, -2), (2, -7), (-3, -2)]),
])
def test_polar_world_centers_signed_partial_and_full_turns(axis, sweep, xy):
    plan = _pair()
    plan["nodes"][1].update(start=[7, -2, -32], end=[7, -2, 32])
    plan["nodes"][2] = dict(id="array", op="polar_pattern", input="bit", count=len(xy),
                            origin=[2, -2, 4], axis=axis, angle=sweep)
    snapshot = _snap(*[_through(*point) for point in xy])
    assert bore_candidates(plan, snapshot, _change(count=len(xy), diameter=7)) == [{"q": 3.5}]


def test_different_parameters_can_drive_a_single_equal_diameter_group():
    plan = _pair()
    plan["params"]["v"] = 4
    plan["nodes"][2] = dict(id="other", op="cylinder", radius={"terms": {"v": 0.5}},
                            origin=[9, -12, -31], height=62)
    plan["nodes"][3]["right"] = "bit"
    plan["nodes"].append(dict(id="allCuts", op="cut", left="cut", right="other"))
    plan["output"] = "allCuts"
    snapshot = _snap(_through(3, -5), _through(9, -12))
    assert bore_candidates(plan, snapshot, _change(diameter=6, count=2)) == [{"q": 3, "v": 6}]
    assert bore_candidates(plan, snapshot, _change(
        diameter=6, positions=[{"X": 9, "Y": -12}], axis="Z")) == [{"v": 6}]
    plan["params"]["v"] = 5
    snapshot["holes"][1] = _through(9, -12, 2.5)
    assert bore_candidates(plan, snapshot, _change(diameter=6, count=2)) == []


@pytest.mark.parametrize("fields", [
    dict(depth=0), dict(depth=8), dict(depth=60), dict(depth=61), dict(depth=True), dict(depth=math.inf),
    dict(depth=5, diameter=7), dict(axis="Y", depth=7), dict(through=True, depth=7), dict(depth=5, count=2),
    dict(depth=5, centered=True), dict(depth=7, uniform=True), dict(depth=7, count=True), dict(diameter=4),
    dict(diameter=6), dict(depth=6, axis="Z", positions=[{"X": 3, "Y": 5}]),
])
def test_invalid_ambiguous_and_constant_requests_are_not_candidates(fields):
    assert bore_candidates(_blind(), _snap(_hole()), _change(**fields)) == []


@pytest.mark.parametrize("fields", [
    dict(axis="X"), dict(center=[3, -5, -26]), dict(center=[3, -5, 25]), dict(center=[3.01, -5, 26]),
    dict(depth=9, steps=[[2, 9]]), dict(radius=3, steps=[[3, 8]]), dict(through=True), dict(through=None),
    dict(steps=[[3, 3], [2, 5]]), dict(center=[3, -5, math.nan]),
])
def test_unmatched_or_unsupported_physical_geometry_stays_unknown(fields):
    assert bore_candidates(_blind(), _snap(dict(_hole(), **fields)), _change(depth=9)) == []


def test_shared_driver_must_not_change_stock_pattern_pitch_or_other_dimensions():
    plan = _blind()
    plan["nodes"][0]["size"][0] = {"terms": {"alpha": 6}}
    assert bore_candidates(plan, _snap(_hole()), _change(depth=11)) == []
    plan = _pair()
    snapshot = _snap(_through(3, -5), _through(9, -12))
    plan["nodes"][2]["step"][0] = {"terms": {"q": 3}}
    assert bore_candidates(plan, snapshot, _change(diameter=6, count=2)) == []
    plan = _pair()
    plan["nodes"][1]["end"][2] = {"terms": {"q": 1}, "offset": 30}
    assert bore_candidates(plan, snapshot, _change(diameter=6, count=2)) == []
    plan = _blind()
    plan["nodes"][1]["origin"][0] = {"terms": {"alpha": 1e-8}, "offset": 3 - 1e-7}
    assert bore_candidates(plan, _snap(_hole()), _change(depth=9)) == []


def test_duplicate_cutters_and_wrong_operation_are_not_resolved_by_iteration_order():
    plan = _blind()
    plan["nodes"].append(dict(id="repeat", op="cut", left="cut", right="bit"))
    plan["output"] = "repeat"
    assert bore_candidates(plan, _snap(_hole()), _change(depth=10)) == []
    for op in ("union", "intersect"):
        plan = _blind()
        plan["nodes"][2]["op"] = op
        assert bore_candidates(plan, _snap(_hole()), _change(depth=10)) == []


@pytest.mark.parametrize("snapshot", [None, {}, dict(_snap(_hole()), unsupported=["unknown axial ends"]),
                                      dict(_snap(_hole()), solid_count=2), dict(_snap(_hole()), hole_count=2)])
def test_invalid_input_falls_back_without_editing(snapshot):
    assert bore_candidates(_blind(), snapshot, _change(depth=10)) == []
