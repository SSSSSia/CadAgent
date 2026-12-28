"""Properties of parameter metadata without loading a Qt or FreeCAD runtime."""
from __future__ import annotations

from copy import deepcopy

import pytest

from core.feature_plan import impacted
from ui.parameter_info import parameter_index, prior_sources


def graph():
    return dict(params=dict(a=18, b=7, c=3, d=90, e=2, f=6, g=0),
                nodes=[
                    dict(id="allParts", op="cut", left="block", right="copies"),
                    dict(id="block", op="box", size=["$a", "$b", "$f"]),
                    dict(id="seed", op="cylinder", height="$b",
                         radius=dict(terms={"e": 0.5, "g": 0})),
                    dict(id="copies", op="polar_pattern", input="seed", angle="$d",
                         count="$c", origin=["$a", 0, 0]),
                ], output="allParts")


def test_targets_and_impacts_across_shared_drivers_and_affine_fields():
    plan = graph()
    before = deepcopy(plan)
    info = parameter_index(plan["params"], plan)
    assert info["a"].fields == ("block.size[0]", "copies.origin[0]")
    assert info["b"].fields == ("block.size[1]", "seed.height")
    assert info["e"].fields == ("seed.radius",)
    assert info["g"].fields == ()  # zero coefficient
    assert {k: e.dimension for k, e in info.items()} == dict(
        a="length", b="length", c="count", d="angle", e="unknown", f="length", g="unknown")
    for key, entry in info.items():
        assert entry.affected == tuple(impacted(plan, [key]))
    assert plan == before


def test_mixed_units_and_python_replay_never_guess():
    plan = graph()
    plan["nodes"][-1]["angle"] = "$c"
    info = parameter_index(plan["params"], plan)
    assert info["c"].dimension == info["d"].dimension == "unknown"
    assert info["c"].matches("shared", "", changed=False)
    legacy = parameter_index({"angle": 30, "radius_mm": 10, "copies": 10}, None)
    assert all(i.dimension == "unknown" and i.affected == () for i in legacy.values())


def test_attachment_filters_and_profiles_are_included():
    plan = dict(params=dict(position=2, radius=3, depth=8, coord=5), output="place",
                nodes=[
                    dict(id="base", op="cylinder", height=10, radius=4),
                    dict(id="extrusion", op="extrude", profile=[[0, 0], ["$coord", 0], [0, 2]],
                         distance="$depth"),
                    dict(id="place", op="attach", input="extrusion", anchor=["$position", 0, 0],
                         reference=dict(kind="plane", node="base", adjacent=dict(kind="circle", radius="$radius"))),
                ])
    index = parameter_index(plan["params"], plan)
    assert all(i.dimension == "length" for i in index.values())
    assert index["radius"].fields == ("place.reference.adjacent.radius",)
    assert index["coord"].fields == ("extrusion.profile[1][0]",)
    assert index["depth"].affected == ("extrusion", "place")


@pytest.mark.parametrize("group,query,changed,want", [
    ("shared", "", False, True), ("all", " $A ", False, True),
    ("node:block", "BLoCk.size[0]", True, True),
    ("node:allParts", "", True, False), ("changed", "", False, False),
    ("changed", "origin", True, True), ("changed", "seed", True, False),
    ("length", "copies", False, True), ("angle", "", True, False),
])
def test_filter_intersection(group, query, changed, want):
    plan = graph()
    info = parameter_index(plan["params"], plan)["a"]
    assert info.matches(group, query, changed=changed) is want


@pytest.mark.parametrize("override", [{"target": "Other.Part"}, {"identity": "uid:2"}, {"identity": ""},
                                       {"constraints": None}, {"constraints": [dict(kind="bad", source="x")]}])
def test_reminders_reject_wrong_object_or_invalid_requirements(override):
    state = dict(target="Doc.Part", identity="uid:1")
    previous = dict(state, constraints=[dict(kind="extent", axis="X", value=12, source="X 12 mm")])
    assert prior_sources(state, previous) == ("X 12 mm",)
    assert not prior_sources(state, dict(previous, **override))
    assert not prior_sources(None, previous)
