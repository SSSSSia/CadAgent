"""Compiler and graph regression tests for semantic face/edge references."""
from copy import deepcopy
import math

import pytest

from core.feature_plan import FeatureError, compile_plan, impacted


def _plan(**fields):
    return {
        "params": {"size": 7, "height": 8},
        "nodes": [
            {"id": "placed", "op": "attach", "input": "seed",
             "reference": {"node": "base", "kind": "plane", "direction": "Z"}, **fields},
            {"id": "base", "op": "box", "size": [10, 12, "$height"]},
            {"id": "seed", "op": "box", "size": ["$size", 2, 3]},
        ],
        "output": "placed",
    }


def _reject(plan, path, code="invalid_value"):
    with pytest.raises(FeatureError) as exc:
        compile_plan(plan)
    assert exc.value.diagnostic == {
        "code": code, "path": f"placed.{path}", "node": "placed", "operation": "attach",
    }


@pytest.mark.parametrize("kind", ["plane", "cylinder", "line", "circle"])
@pytest.mark.parametrize("direction", ["X", "Y", "Z", "-X", "-Y", "-Z"])
def test_reference_defaults_and_dependency_order(kind, direction):
    plan = _plan(reference={"node": "base", "kind": kind, "direction": direction,
                            "position": [5, 6, 8]})
    *before, placed = compile_plan(plan)
    assert {item["id"] for item in before} == {"base", "seed"}
    assert "anchor" not in placed and placed["offset"] == [0, 0, 0]
    assert placed["reference"] == {**plan["nodes"][0]["reference"], "distance": 1e-5}
    assert impacted(plan, "height") == ["base", "placed"]
    assert impacted(plan, "size") == ["seed", "placed"]


def test_all_numeric_filters_support_parameters_and_invalidate_consumers():
    plan = _plan(
        anchor=[0, "$y", 2], offset=[0, 0, {"terms": {"gap": -1}}],
        reference={
            "node": "base", "kind": "circle", "direction": "-Y", "radius": "$r",
            "position": [0, 1, {"terms": {"depth": 2, "unused": 0}, "offset": -1}],
            "distance": "$d", "adjacent": {"kind": "cylinder", "radius": "$near"},
        },
    )
    plan["params"].update(y=4, gap=3, r=5, depth=7, unused=4, d=0, near=5)
    plan["nodes"].append({"id": "out", "op": "cut", "left": "base", "right": "placed"})
    plan["output"] = "out"
    saved = deepcopy(plan)
    placed = compile_plan(plan)[-2]
    assert placed["anchor"] == [0, 4, 2] and placed["offset"] == [0, 0, -3]
    assert placed["reference"] == {
        "node": "base", "kind": "circle", "direction": "-Y", "radius": 5,
        "position": [0, 1, 13], "distance": 0, "adjacent": {"kind": "cylinder", "radius": 5},
    }
    placed["reference"]["position"][0] = -6
    placed["reference"]["adjacent"]["radius"] = 2
    assert plan == saved
    for key in ("y", "gap", "r", "depth", "d", "near"):
        assert impacted(plan, key) == ["placed", "out"]
    assert impacted(plan, "height") == ["base", "placed", "out"]
    assert impacted(plan, "unused") == []


@pytest.mark.parametrize("fields,path", [
    ({"reference": None}, "reference"), ({"reference": "Face1"}, "reference"),
    ({"reference": {}}, "reference.kind"), ({"reference": {"kind": "line"}}, "reference.node"),
    ({"input": 1}, "input"), ({"anchor": "center"}, "anchor"), ({"anchor": None}, "anchor"),
    ({"offset": [1, 2]}, "offset"), ({"anchor": [1, math.inf, 3]}, "anchor[1]"),
])
def test_bad_attach_fields(fields, path):
    _reject(_plan(**fields), path)


@pytest.mark.parametrize("fields,path,code", [
    ({"node": "base.Face1"}, "node", "invalid_value"),
    ({"node": "unknown"}, "node", "missing_node"),
    ({"kind": []}, "kind", "invalid_value"),
    ({"kind": "Face3"}, "kind", "invalid_value"),
    ({"index": 1}, "index", "unknown_field"),
    ({"direction": "U"}, "direction", "invalid_value"),
    ({"direction": [1, 0, 0]}, "direction", "invalid_value"),
    ({"radius": 3}, "radius", "invalid_value"),
    ({"kind": "circle", "radius": 0}, "radius", "invalid_value"),
    ({"kind": "cylinder", "radius": False}, "radius", "invalid_value"),
    ({"position": None}, "position", "invalid_value"),
    ({"position": [1, 2, "$x"]}, "position[2]", "missing_parameter"),
    ({"distance": 0}, "distance", "invalid_value"),
    ({"position": [0, 0, 0], "distance": -1}, "distance", "invalid_value"),
    ({"position": [0, 0, 0], "distance": math.nan}, "distance", "invalid_value"),
    ({"adjacent": []}, "adjacent", "invalid_value"),
    ({"adjacent": {"kind": "line", "node": "seed"}}, "adjacent.node", "unknown_field"),
    ({"adjacent": {"kind": "plane", "adjacent": {}}}, "adjacent.adjacent", "unknown_field"),
    ({"adjacent": {"kind": "line", "radius": 2}}, "adjacent.radius", "invalid_value"),
    ({"adjacent": {"kind": "circle", "radius": "$unknown"}}, "adjacent.radius", "missing_parameter"),
])
def test_bad_reference_paths(fields, path, code):
    _reject(_plan(reference={"node": "base", "kind": "plane", **fields}), f"reference.{path}", code)


@pytest.mark.parametrize("dependency", ["placed", "indirect"])
def test_reference_cycles_are_rejected_before_evaluation(dependency):
    plan = _plan(reference={"node": dependency, "kind": "plane"})
    if dependency == "indirect":
        plan["nodes"].append({"id": dependency, "op": "translate", "input": "placed", "offset": [0, 0, 1]})
    with pytest.raises(FeatureError) as exc:
        compile_plan(plan)
    assert exc.value.diagnostic["code"] == "cycle"


def test_input_may_reference_its_own_existing_shape():
    plan = _plan(input="base")
    plan["nodes"].pop()
    assert impacted(plan, "height") == ["base", "placed"]


def test_attachment_preserves_multi_solid_pattern_restriction():
    plan = _plan(input="row")
    plan["nodes"].extend([
        {"id": "row", "op": "linear_pattern", "input": "seed", "step": [10, 0, 0], "count": 2},
        {"id": "bad", "op": "polar_pattern", "input": "placed", "origin": [0, 0, 0], "count": 3},
    ])
    plan["output"] = "bad"
    with pytest.raises(FeatureError) as exc:
        compile_plan(plan)
    assert exc.value.diagnostic["code"] == "invalid_solid"
    assert exc.value.diagnostic["path"] == "bad.input"
