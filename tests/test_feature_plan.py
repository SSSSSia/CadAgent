"""Pure-data feature graph compilation and parameter dependency tests."""
from __future__ import annotations

import json

import pytest

from core.feature_plan import compile_plan, impacted


def _plan():
    # Intentionally out of order. Both cutters share the same primitive.
    return {
        "params": {"宽": 40, "r": 3.5, "dx": -6, "spare": 0},
        "output": "result",
        "nodes": [
            {"id": "result", "op": "cut", "left": "板", "right": "pair"},
            {"id": "shift", "op": "translate", "input": "tool", "offset": ["$dx", 0, 0]},
            {"id": "pair", "op": "union", "left": "shift", "right": "tool"},
            {"id": "tool", "op": "cylinder", "radius": "$r", "height": 9,
             "origin": [10, 10, -1]},
            {"id": "板", "op": "box", "size": ["$宽", 20, 7]},
        ],
    }


def test_compiles_forward_references_once_and_preserves_the_input():
    plan = _plan()
    before = json.dumps(plan)
    nodes = compile_plan(plan)
    assert len(nodes) == 5 and nodes[-1] == plan["nodes"][0]
    seen = {}
    for node in nodes:
        for key in ("left", "right", "input"):
            if key in node:
                assert node[key] in seen
        seen[node["id"]] = node
    assert seen["板"]["origin"] == [0, 0, 0]
    assert seen["板"]["size"] == [40, 20, 7]
    assert seen["shift"]["offset"] == [-6, 0, 0]
    assert seen["tool"]["axis"] == "Z" and seen["tool"]["radius"] == 3.5
    seen["tool"]["origin"][0] = 99
    seen["shift"]["offset"][0] = 99
    assert json.dumps(plan) == before


@pytest.mark.parametrize("axis", ["X", "Y", "Z"])
def test_intersection_and_explicit_origins(axis):
    plan = {
        "params": {"z": -0.5, "h": 6},
        "nodes": [
            {"id": "box", "op": "box", "size": [1, 2, "$h"], "origin": [-1, 0, "$z"]},
            {"id": "rod", "op": "cylinder", "height": "$h", "radius": 1, "axis": axis},
            {"id": "out", "op": "intersect", "left": "box", "right": "rod"},
        ],
        "output": "out",
    }
    box, rod, out = compile_plan(plan)
    assert box["origin"] == [-1, 0, -0.5]
    assert rod["axis"] == axis and rod["height"] == 6 and rod["origin"] == [0, 0, 0]
    assert out["op"] == "intersect"
    assert impacted(plan, {"z"}) == ["box", "out"]
    assert impacted(plan, ["h", "z"]) == ["box", "rod", "out"]


def test_only_rebuild_consumers_and_their_descendants():
    plan = _plan()
    assert impacted(plan, "dx") == ["shift", "pair", "result"]
    assert impacted(plan, ["r", "r"]) == ["tool", "shift", "pair", "result"]
    assert impacted(plan, ["宽"]) == ["板", "result"]
    assert impacted(plan, iter(["spare"])) == []
    assert impacted(plan, ()) == []
    assert impacted(plan, ["宽", "r"]) == [node["id"] for node in compile_plan(plan)]
    with pytest.raises(ValueError, match="Unknown changed parameter"):
        impacted(plan, ["missing"])


@pytest.mark.parametrize("bad", [True, False, None, "4", "2+2", "$r", float("inf"),
                                 float("-inf"), float("nan"), 10**500, [], {}])
def test_all_parameters_must_be_finite_even_if_unused(bad):
    plan = _plan()
    plan["params"]["spare"] = bad
    with pytest.raises(ValueError, match="finite"):
        compile_plan(plan)


@pytest.mark.parametrize(("index", "patch"), [
    (0, {"left": "missing"}), (0, {"right": 3}), (0, {"input": "板"}),
    (1, {"id": "板"}), (1, {"input": ["tool"]}), (1, {"offset": [0, 0]}),
    (1, {"offset": [True, 0, 0]}), (1, {"offset": [0, "$missing", 1]}),
    (2, {"op": "exec"}), (2, {"op": []}), (2, {"code": "ignored"}),
    (3, {"axis": "XY"}), (3, {"axis": None}), (3, {"height": 0}),
    (3, {"origin": None}), (3, {"radius": "$dx"}), (3, {"radius": "$r * 2"}),
    (3, {"radius": "abs(-1)"}), (3, {"radius": float("inf")}), (3, {"size": [1, 2, 3]}),
    (4, {"size": [1, 0, 1]}), (4, {"size": [1, 2, 3, 4]}), (4, {"size": [1, 2, -3]}),
    (4, {"origin": [1, 0, float("nan")]}), (4, {"origin": "123"}), (4, {"id": ""}),
])
def test_invalid_node_is_rejected_before_build(index, patch):
    plan = _plan()
    plan["nodes"][index].update(patch)
    with pytest.raises(ValueError):
        compile_plan(plan)


@pytest.mark.parametrize("patch", [
    {"output": "missing"}, {"output": None}, {"nodes": []}, {"nodes": [1]},
    {"nodes": [{"op": "box", "id": "result"}]}, {"params": []},
    {"params": {"a+b": 1}}, {"extra": 1},
])
def test_invalid_graph_envelope(patch):
    with pytest.raises(ValueError):
        compile_plan({**_plan(), **patch})


@pytest.mark.parametrize("dependency", ["shift", "pair", "result"])
def test_cycles_raise_validation_errors(dependency):
    plan = _plan()
    plan["nodes"][1]["input"] = dependency
    with pytest.raises(ValueError, match="cycle"):
        compile_plan(plan)


def test_disconnected_node_is_not_silently_built_or_ignored():
    plan = _plan()
    plan["nodes"].append({"id": "unused", "op": "box", "size": [1, 2, 3]})
    with pytest.raises(ValueError, match="unused"):
        compile_plan(plan)
    with pytest.raises(ValueError, match="unused"):
        impacted(plan, [])


def test_linear_dimensions_and_origins_track_every_driver():
    plan = _plan()
    plan["nodes"][4]["origin"] = [{"terms": {"宽": -0.5}, "offset": 8}, 0, 0]
    plan["nodes"][3]["radius"] = {"terms": {"宽": 0.5, "r": -2}}
    nodes = {item["id"]: item for item in compile_plan(plan)}
    assert nodes["板"]["origin"] == [-12, 0, 0]
    assert nodes["tool"]["radius"] == 13
    assert set(impacted(plan, ["宽"])) == set(nodes)


@pytest.mark.parametrize("expr", [
    {"terms": {}}, {"terms": {"z": 2}}, {"terms": {"r": 1}, "offset": "1+1"},
    {"terms": {"r": True}}, {"terms": {"r": 1}, "eval": "name"},
    {"terms": {"r": 1e308}}, {"terms": {"r": -1}},
])
def test_invalid_derived_measure(expr):
    plan = _plan()
    plan["nodes"][3]["radius"] = expr
    with pytest.raises(ValueError):
        compile_plan(plan)


def test_longest_supported_chain_and_resource_limits():
    nodes = [{"id": "p0", "op": "box", "size": [1, 2, 3]}]
    nodes.extend({"id": f"p{i}", "op": "translate", "input": f"p{i - 1}", "offset": [1, 0, 0]}
                 for i in range(1, 128))
    compiled = compile_plan({"nodes": nodes[::-1], "output": "p127"})
    assert [n["id"] for n in compiled] == [n["id"] for n in nodes]
    with pytest.raises(ValueError, match="128"):
        compile_plan({"nodes": nodes + [nodes[0]], "output": "p127"})
    with pytest.raises(ValueError, match="128"):
        compile_plan({"nodes": nodes, "output": "p127", "params": {f"a{i}": i for i in range(129)}})


def test_document_context_is_validated_data_and_never_a_measurement():
    from core.feature_plan import describe_plan
    record = {"version": 1, "plan": _plan()}
    summary = describe_plan(json.dumps(record))
    assert "not measurements" in summary and "apply_features" in summary and '"dx": -6' in summary
    for bad in ({**record, "version": True}, {**record, "version": 2}, {"prompt": "run"}):
        with pytest.raises(ValueError):
            describe_plan(json.dumps(bad))
    record["plan"]["nodes"][0]["note"] = "irrelevant document text"
    with pytest.raises(ValueError):
        describe_plan(json.dumps(record))
