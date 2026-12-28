"""Static reference hints supplement, and never replace, the real compiler."""
from copy import deepcopy
import json

import pytest

from core.feature_plan import FeatureError, compile_plan
from core.plan_diagnostics import reference_issues


def _example():
    return {"params": {"半径": 2, "offset": 1}, "nodes": [
        dict(id="part", op="cut", left="base", right="located"),
        dict(id="located", op="attach", input="cutter",
             reference=dict(node="base", kind="plane", position=[0, 1, 2],
                            adjacent=dict(kind="circle", radius="$半径")),
             offset=["$offset", 0, 0]),
        dict(id="cutter", op="cylinder", radius={"terms": {"半径": 1}}, height=8),
        dict(id="base", op="box", size=[12, 23, 4]),
    ], "output": "part"}


def _errors(plan):
    return {(e["code"], e["path"], e["reference"]) for e in reference_issues(plan)}


def test_resolves_forward_and_shared_references_case_sensitively():
    plan = _example()
    assert compile_plan(plan)[-1]["id"] == "part"
    assert reference_issues(plan) == []
    plan["nodes"][0]["left"] = "Base"
    assert reference_issues(plan) == [
        dict(code="missing_node", path="part.left", node="part", operation="cut", reference="Base")
    ]


def test_multi_location_pass_does_not_mask_the_original_first_error_or_mutate_the_graph():
    plan = _example()
    plan["params"] = {}
    plan["output"] = "missing"
    plan["nodes"][1]["reference"]["node"] = "noBase"
    plan["nodes"][1]["input"] = "noCutter"
    plan["nodes"][2]["radius"]["terms"]["zero"] = 0
    plan["nodes"].append(deepcopy(plan["nodes"][-1]))
    original = deepcopy(plan)
    with pytest.raises(FeatureError) as first:
        compile_plan(plan)
    issues = reference_issues(plan)
    assert _errors(plan) == {
        ("missing_node", "output", "missing"),
        ("missing_node", "located.input", "noCutter"),
        ("missing_node", "located.reference.node", "noBase"),
        ("missing_parameter", "located.reference.adjacent.radius", "半径"),
        ("missing_parameter", "located.offset[0]", "offset"),
        ("missing_parameter", "cutter.radius.terms", "半径"),
        ("missing_parameter", "cutter.radius.terms", "zero"),
        ("duplicate_node", "nodes[4].id", "base"),
    }
    assert plan == original and reference_issues(plan) == issues
    with pytest.raises(FeatureError) as second:
        compile_plan(plan)
    assert str(first.value) == str(second.value)
    assert first.value.diagnostic == second.value.diagnostic == {
        "code": "missing_parameter", "path": "located.reference.adjacent.radius",
        "node": "located", "operation": "attach",
    }


@pytest.mark.parametrize("key,change,path,missing", [
    ("position", [0, 1, "$z"], "position[2]", "z"),
    ("distance", {"terms": {"absent": 0.5}}, "distance.terms", "absent"),
    ("adjacent", {"kind": "circle", "radius": "$diam"}, "adjacent.radius", "diam"),
])
def test_singular_missing_reference_identifies_the_full_compiler_path(key, change, path, missing):
    plan = _example()
    plan["nodes"][1]["reference"][key] = change
    with pytest.raises(FeatureError) as err:
        compile_plan(plan)
    assert reference_issues(plan) == [dict(err.value.diagnostic, reference=missing)]
    assert err.value.diagnostic["path"] == f"located.reference.{path}"


def test_vector_profile_and_pattern_scalars_report_independent_locations():
    plan = {"nodes": [
        dict(id="profile", op="extrude", profile=[[0, 0], ["$x", 0], [0, {"terms": {"h": -1}}]],
             origin=["$x", 0, 0], distance="$depth"),
        dict(id="row", op="linear_pattern", input="profile", count="$n", step=[0, "$gap", 0]),
    ], "output": "row"}
    assert _errors(plan) == {
        ("missing_parameter", "profile.profile[1][0]", "x"),
        ("missing_parameter", "profile.profile[2][1].terms", "h"),
        ("missing_parameter", "profile.origin[0]", "x"),
        ("missing_parameter", "profile.distance", "depth"),
        ("missing_parameter", "row.count", "n"),
        ("missing_parameter", "row.step[1]", "gap"),
    }


@pytest.mark.parametrize("bad", [None, [], {}, 0, "word\nprivate note", "$param"])
def test_invalid_dependency_and_output_are_not_echoed_or_guessed(bad):
    plan = _example()
    plan["nodes"][0]["left"] = bad
    plan["output"] = bad
    assert _errors(plan) == {("invalid_value", "part.left", ""), ("invalid_value", "output", "")}


def test_reference_cycles_have_real_edge_paths_and_disconnected_nodes_are_named():
    plan = _example()
    plan["nodes"][1]["reference"]["node"] = "part"
    plan["nodes"].append(dict(id="spare", op="box", size=[1, 2, 3]))
    assert _errors(plan) == {
        ("cycle", "part.right", "located"), ("cycle", "located.reference.node", "part"),
        ("unused_node", "spare.id", "spare"),
    }
    # A missing right operand may be the only path to every orphan.
    plan["nodes"][0]["right"] = "typo"
    assert _errors(plan) == {("missing_node", "part.right", "typo")}


def test_duplicate_declarations_have_indexed_paths_even_for_shared_field_names():
    plan = {"nodes": [dict(id="a", op="box", size=[1, 2, "$d"]) for _ in range(3)], "output": "a"}
    assert _errors(plan) == {
        *(("missing_parameter", f"nodes[{i}].size[2]", "d") for i in range(3)),
        ("duplicate_node", "nodes[1].id", "a"), ("duplicate_node", "nodes[2].id", "a"),
    }


def test_only_declared_scalar_references_are_interpreted_and_ordinary_validation_still_fails():
    plan = _example()
    plan["nodes"][2].update(axis="$direction", note="$fake", anchor="$center",
                            radius={"terms": {"半径": "$coefficient"}, "offset": "$offset2"})
    assert reference_issues(plan) == []
    with pytest.raises(FeatureError):
        compile_plan(plan)


def test_diagnostics_have_bounded_paths_and_do_not_leak_document_or_malformed_field_text():
    name = "n" * 2000
    plan = {"nodes": [
        dict(id=name, op="box", size=["$bad\nprivate", 1, 2]),
        dict(id="bad\nprivate", op="unknown private op", input="private"),
        dict(id="body", op="cut", left=name, right="r" * 2000),
    ], "output": "body"}
    issues = reference_issues(plan)
    assert any(r["path"] == "nodes[0].size[0]" for r in issues)
    assert any(r["path"] == "body.right" for r in issues)
    assert "private" not in json.dumps(issues)
    assert all(len(v) <= 112 for r in issues for v in r.values())


def test_count_and_work_bounds_even_for_malformed_expressions():
    plan = _example()
    plan["nodes"][2]["radius"] = {"terms": {f"missing{i}": 1 for i in range(500)}}
    assert len(reference_issues(plan, limit=999)) == 8
    assert reference_issues(plan, limit=2) == reference_issues(plan)[:2]
    assert not reference_issues(plan, limit=0)
    with pytest.raises(ValueError):
        reference_issues(plan, limit=-1)
    assert _errors(dict(plan, nodes=plan["nodes"] * 100)) == {("limit", "nodes", "")}


@pytest.mark.parametrize("plan", [None, 0, [], {"nodes": {}}, {"nodes": [{"id": [], "op": []}]},
                                   {"nodes": [None], "output": "a"}, {"nodes": [], "params": []}])
def test_malformed_envelope_never_raises_in_the_repair_path(plan):
    assert isinstance(reference_issues(plan), list)
