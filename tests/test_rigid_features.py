"""Rigid feature composition, coordinate convention and conservative envelope diagnostics."""
from __future__ import annotations

from copy import deepcopy
from itertools import product
import math

import pytest

from core.coordinates import AXES, turn
from core.feature_bindings import compile_submission
from core.feature_plan import FeatureError, compile_plan, impacted
from core.plan_diagnostics import invalid_inputs, placement_issues
from core.plan_preflight import preflight
from core.witness_regions import Regions


def graph(axis="Z", angle=90):
    return dict(params={"tilt": angle}, output="b", nodes=[
        dict(id="a", op="box", origin=[3, -4, 10], size=[4, 7, 9]),
        dict(id="b", op="rotate", input="a", angle="$tilt", origin=[3, 2, 8], axis=axis),
    ])


@pytest.mark.parametrize("axis", AXES)
def test_signed_axes_are_right_handed_and_right_angles_are_exact(axis):
    p, pivot = (6, 7, 10), (3, 2, 8)
    a, b = ("XYZ".index(axis[-1])+1) % 3, ("XYZ".index(axis[-1])+2) % 3
    u, v = p[a]-pivot[a], p[b]-pivot[b]
    sign = -1 if axis.startswith("-") else 1
    target = list(p)
    target[a], target[b] = pivot[a]-sign*v, pivot[b]+sign*u
    assert turn(p, pivot, axis, 90) == tuple(target)
    assert turn(target, pivot, axis, -90) == p
    assert math.dist(turn(p, pivot, axis, -37), pivot) == pytest.approx(math.dist(p, pivot))
    assert all(isinstance(x, int) for x in turn(p, pivot, axis, -270))


@pytest.mark.parametrize("axis,angle", product(AXES, [90, -90, 180, 37, -71]))
def test_rotated_stock_reprojects_corners_and_inverse_maps_a_world_probe(axis, angle):
    p = graph(axis, angle)
    pristine = deepcopy(p)
    nodes = compile_submission(p)
    assert p == pristine and impacted(p, ["tilt"]) == ["b"]
    region = Regions(p)
    stock = preflight(nodes)["b"]
    assert stock == region.bounds["b"]
    pivot = [3, 2, 8]
    corners = [turn(point, pivot, axis, angle) for point in product((3, 7), (-4, 3), (10, 19))]
    assert stock.lo == pytest.approx(tuple(map(min, zip(*corners))))
    assert stock.hi == pytest.approx(tuple(map(max, zip(*corners))))
    assert stock.tight == tuple(angle % 90 == 0 or k == axis[-1] for k in "XYZ")
    assert region.predicts_material(turn([5, 0, 15], pivot, axis, angle))
    assert region.predicts_air(turn([5, 7, 15], pivot, axis, angle))


def test_unproven_extremum_cannot_supply_a_dimension_link():
    graph_ = graph("Y", 45)
    graph_["nodes"].append(dict(id="next", op="box", size=["@b.size.X", 7, 2]))
    graph_["output"] = "next"
    with pytest.raises(FeatureError) as err:
        compile_plan(graph_)
    assert err.value.diagnostic["code"] == "unresolved_dimension"
    graph_["nodes"][-1]["size"][0] = "@b.size.Y"
    assert compile_plan(graph_)[-1]["size"] == [7, 7, 2]
    assert impacted(graph_, ["tilt"]) == ["b", "next"]


@pytest.mark.parametrize("angle", [0, -360, 360, 361, float("nan"), True, "45", None])
def test_invalid_or_redundant_turn_does_not_reach_the_kernel(angle):
    with pytest.raises((FeatureError, ValueError)):
        compile_plan(graph(angle=angle))


def test_a_rotated_pattern_keeps_the_single_seed_rule_and_spacing():
    p = graph()
    p["nodes"].insert(1, dict(id="row", op="linear_pattern", input="a", count=3, step=[12, 0, 0]))
    p["nodes"][-1]["input"] = "row"
    box = preflight(compile_plan(p))["b"]
    assert len(box.members) == 3
    assert [member.lo[1] for member in box.members] == [2, 14, 26]
    p["nodes"].append(dict(id="many", op="linear_pattern", input="b", count=2, step=[0, 0, 40]))
    p["output"] = "many"
    with pytest.raises(FeatureError, match="single solid"):
        compile_plan(p)


def test_bounds_anchor_shorthand_tracks_the_input_and_stays_distinct_from_world_coordinates():
    attachment = dict(id="c", op="attach", input="b", anchor=["min", "center", "max"],
                      reference=dict(kind="bounds", node="a", at=["max", "center", "min"]))
    p = dict(nodes=[dict(id="a", op="box", size=[7, 8, 2]),
                    dict(id="b", op="box", size=[2, 4, 1], origin=[-40, 30, 12]), attachment], output="c")
    before = deepcopy(p)
    short = compile_submission(p)
    assert p == before and not invalid_inputs(p) and not placement_issues(p)
    assert preflight(short)["c"].lo == (7, 2, -1)
    original = attachment.pop("anchor")
    attachment["source"] = dict(kind="bounds", at=original)
    assert compile_submission(p) == short
    attachment["anchor"] = [0, 0, 0]
    with pytest.raises(FeatureError):
        compile_plan(p)
    assert "anchor OR source" in placement_issues(p)[0]
    attachment.pop("source")
    assert preflight(compile_plan(p))["c"].lo == (-33, 34, 12)
    attachment.update(anchor=original, gap=1, align="mate")
    assert "remove align and gap" in placement_issues(p)[0]
    with pytest.raises(FeatureError):
        compile_plan(p)


def test_displacement_diagnostics_are_limited_and_do_not_echo_opaque_values():
    bad = dict(op="attach", align="mate", gap=1, anchor=["min"]*3, id="<not an id>", reference={"value": "PRIVATE"})
    issues = placement_issues({"nodes": [bad]*20})
    assert len(issues) == 8 and "PRIVATE" not in repr(issues) and "<" not in repr(issues)
    assert not placement_issues({"nodes": [bad]*129})
