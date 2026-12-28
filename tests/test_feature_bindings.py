"""Scalar binding and inverse changes on pure, synthetic feature graphs."""
from copy import deepcopy
import json
import math

import pytest

from core.feature_bindings import bindings, solve_binding
from core.feature_plan import FeatureError, compile_plan, describe_plan, impacted


def _plan():
    return {
        "params": {"a7": 12, "偏心": -3, "长": 40, "未知量": 2, "n": 3, "unused": 99},
        "nodes": [
            dict(id="cut", op="cut", left="base", right="row"),
            dict(id="row", op="linear_pattern", input="drill", count="$n",
                 step=[{"terms": {"长": -0.5, "unused": 0}, "offset": 2}, 0, 0]),
            dict(id="base", op="box", anchor="center", size=["$长", 30, "$a7"],
                 origin=[0, "$偏心", 2]),
            dict(id="drill", op="cylinder", anchor="center", axis="-Z",
                 origin=[11, "$偏心", 2], radius={"terms": {"未知量": 0.5}},
                 height={"terms": {"a7": 1}, "offset": 2}),
        ], "output": "cut",
    }


def _fields(plan):
    rows = bindings(plan)
    fields = {(r["node"], r["path"]): r for r in rows}
    assert len(fields) == len(rows) and rows == json.loads(json.dumps(rows, allow_nan=False))
    return fields


def _summary(plan):
    return describe_plan(json.dumps({"version": 1, "plan": plan}, ensure_ascii=False))


def test_original_anchor_fields_and_shared_drivers_cover_all_dependent_branches():
    plan = _plan()
    original = deepcopy(plan)
    fields = _fields(plan)
    assert fields["base", "origin[1]"]["value"] == -3
    assert fields["drill", "origin[2]"]["value"] == 2
    assert fields["drill", "radius"] == dict(
        node="drill", op="cylinder", path="radius", value=1, driver="未知量",
        coefficient=0.5, offset=0, affected=["drill", "row", "cut"],
    )
    assert fields["row", "step[0]"]["value"] == -18
    assert fields["row", "step[0]"]["coefficient"] == -0.5
    assert fields["row", "step[0]"]["affected"] == impacted(plan, "长") == ["base", "row", "cut"]
    for field in fields.values():
        if field["driver"]:
            assert field["affected"] == impacted(plan, field["driver"])
    fields["drill", "height"]["affected"].clear()
    assert fields["base", "size[2]"]["affected"]
    assert plan == original


@pytest.mark.parametrize("node,path,value,expected", [
    ("base", "size[0]", 42, {"长": 42}),
    ("drill", "origin[1]", 0, {"偏心": 0}),
    ("drill", "radius", 2.25, {"未知量": 4.5}),
    ("drill", "height", 12, {"a7": 10}),
    ("row", "step[0]", -22, {"长": 48}),
    ("row", "count", 6, {"n": 6}),
])
def test_solve_returns_only_the_driver_change(node, path, value, expected):
    plan = _plan()
    original = deepcopy(plan)
    patch = solve_binding(plan, node, path, value)
    assert patch == expected and plan == original
    plan["params"].update(patch)
    assert _fields(plan)[node, path]["value"] == value


def test_zero_terms_are_constants_and_multiple_effective_drivers_have_no_unique_inverse():
    plan = _plan()
    plan["nodes"][-1]["height"] = {"terms": {"a7": 2, "长": 1}, "offset": 5}
    plan["nodes"][-1]["origin"][0] = {"terms": {"unused": 0}, "offset": 4}
    fields = _fields(plan)
    height = fields["drill", "height"]
    assert height["value"] == 69 and height["driver"] is height["coefficient"] is height["offset"] is None
    assert height["affected"] == impacted(plan, ["a7", "长"])
    for path in ("origin[0]", "origin[2]"):
        constant = fields["drill", path]
        assert constant["driver"] is None and constant["affected"] == []
        assert constant["coefficient"] == 0 and constant["offset"] == constant["value"]
        with pytest.raises(FeatureError, match="constant"):
            solve_binding(plan, "drill", path, 5)
    with pytest.raises(FeatureError, match="Multiple"):
        solve_binding(plan, "drill", "height", 10)
    assert "multiple drivers" in _summary(plan)


def test_span_cylinder_retains_world_endpoints_without_an_invented_height_driver():
    plan = {"params": {"p": 8}, "nodes": [
        dict(id="span", op="cylinder", start=[1, 2, 3], end=[1, 2, "$p"], radius=4),
    ], "output": "span"}
    fields = _fields(plan)
    assert fields["span", "end[2]"]["value"] == 8 and ("span", "height") not in fields
    assert solve_binding(plan, "span", "end[2]", -7) == {"p": -7}
    with pytest.raises(ValueError):
        solve_binding(plan, "span", "height", 12)
    with pytest.raises(ValueError):
        solve_binding(plan, "span", "end[2]", 3)


def test_profile_array_sweep_and_nested_attachment_reference_paths():
    plan = {"params": {"q": 2, "spin": -90, "locator": 1}, "nodes": [
        dict(id="prism", op="extrude", profile=[[0, "$q"], [5, 0], [0, 0]], distance=3),
        dict(id="ring", op="polar_pattern", input="prism", count=3, angle="$spin", origin=[9, 0, 0]),
        dict(id="tool", op="cylinder", radius=2, height=8),
        dict(id="attached", op="attach", input="tool", offset=[0, 1, "$locator"],
             reference=dict(node="ring", kind="plane", position=["$locator", 1, 2],
                            adjacent={"kind": "circle", "radius": "$locator"})),
    ], "output": "attached"}
    fields = _fields(plan)
    assert fields["prism", "profile[0][1]"]["affected"] == ["prism", "ring", "attached"]
    assert fields["attached", "reference.position[0]"]["driver"] == "locator"
    assert fields["attached", "reference.adjacent.radius"]["affected"] == ["attached"]
    assert solve_binding(plan, "prism", "profile[0][1]", 4) == {"q": 4}
    assert solve_binding(plan, "ring", "angle", 120) == {"spin": 120}
    with pytest.raises(ValueError):
        solve_binding(plan, "prism", "profile[0][1]", 0)
    with pytest.raises(ValueError):
        solve_binding(plan, "ring", "angle", 361)


@pytest.mark.parametrize("node,path,target", [
    ("drill", "height", 1),  # its shared parameter would invalidate the box
    ("base", "size[0]", 4),  # zero pitch on the other branch
    ("row", "count", 2.5), ("row", "count", 65), ("drill", "radius", -2),
    ("unknown", "radius", 3), ("drill", "radius.terms", 4),
    ("base", "size[-1]", 1), ("drill", "radius", True), ("drill", "radius", "6"),
    ("drill", "height", math.nan), ("base", "size[0]", math.inf), ("row", "count", 10**500),
])
def test_illegal_targets_and_collateral_damage_leave_the_plan_unchanged(node, path, target):
    plan = _plan()
    original = deepcopy(plan)
    with pytest.raises(ValueError):
        solve_binding(plan, node, path, target)
    assert original == plan


def test_inverse_must_survive_floating_point_round_trip():
    plan = _plan()
    plan["nodes"][-1]["origin"][0] = {"terms": {"a7": 1}, "offset": 1e20}
    with pytest.raises(ValueError):
        solve_binding(plan, "drill", "origin[0]", 1)


def test_prompt_context_exposes_verified_formulas_and_no_arbitrary_strings():
    plan = _plan()
    summary = _summary(plan)
    assert "drill (cylinder) radius=0.5*$未知量" in summary
    assert "row (linear_pattern) step[0]=-0.5*$长+2.0" in summary
    assert "not measurements" in summary and "apply_features" in summary
    plan["nodes"][-1]["radius"] = "$unknown\nprivate request"
    with pytest.raises(ValueError):
        bindings(plan)
    assert "Unknown parameter" in _summary(plan) and "private request" not in _summary(plan)
    fixed = {"nodes": [dict(id="body", op="box", size=[2, 3, 4])], "output": "body"}
    assert "No named parameters" in _summary(fixed)
    assert "No fields use" in _summary(dict(fixed, params={"unused": 1}))
    with pytest.raises(ValueError):
        _summary(dict(fixed, comment="arbitrary free text"))


def test_large_summary_omits_complete_lines_instead_of_truncating_an_expression():
    plan = _plan()
    for i in range(70):
        name = f"moved{i}"
        plan["nodes"].append(dict(id=name, op="translate", input=plan["output"], offset=["$长", 0, 0]))
        plan["output"] = name
    assert compile_plan(plan)[-1]["op"] == "translate"
    text = _summary(plan)
    assert len(text) <= 1800 and text.endswith("Further bindings omitted.")
    assert text.splitlines()[-2].endswith("=$长")
