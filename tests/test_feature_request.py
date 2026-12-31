"""Only fresh submissions and detached draft edits accept $name in affine terms."""
import json

import pytest

from core.feature_bindings import compile_submission
from core.feature_plan import FeatureError, compile_plan, impacted
from core.feature_request import decode_request, load_unique


def _graph():
    return {
        "params": {"宽": 8, "h": 4},
        "nodes": [
            {"id": "a", "op": "extrude", "distance": {"terms": {"$h": 2}},
             "profile": [[0, 0], [{"terms": {"$宽": 1, "h": -0.5}, "offset": 1}, 0], [0, "$h"]]},
            {"id": "b", "op": "translate", "input": "a",
             "offset": [{"terms": {"$宽": -1, "@a.size.X": 1}}, 0, 0]},
        ],
        "output": "b",
    }


@pytest.mark.parametrize("form", ["plan", "flat_graph", "encoded_plan", "sibling_params"])
def test_declared_term_aliases_keep_order_dimensions_and_editable_dependencies(form):
    graph = _graph()
    body = {"plan": graph}
    if form == "flat_graph":
        body = graph
    elif form == "encoded_plan":
        body = {"plan": json.dumps(graph)}
    elif form == "sibling_params":
        body["params"] = graph.pop("params")
    meta = {"description": "$宽", "document": "Part", "intent": {"terms": {"$宽": 1}}}
    args, detected = decode_request(json.dumps({**body, **meta}))
    assert detected == form
    plan = args.pop("plan")
    assert args == meta
    a, b = plan["nodes"]
    assert a["distance"] == {"terms": {"h": 2}}
    assert list(a["profile"][1][0]["terms"].items()) == [("宽", 1), ("h", -0.5)]
    assert a["profile"][2][1] == "$h"
    assert b["offset"][0]["terms"] == {"宽": -1, "@a.size.X": 1}
    first, second = compile_submission(plan)
    assert first["distance"] == 8 and first["profile"][1] == [7, 0]
    assert second["offset"] == [-1, 0, 0]
    assert impacted(plan, ["宽"]) == ["a", "b"]
    plan["params"]["宽"] = 12
    assert compile_submission(plan)[0]["profile"][1] == [11, 0]


@pytest.mark.parametrize("terms", [{"$h": 1, "h": 2}, {"h": 1, "$h": 1}])
def test_alias_collision_is_rejected_in_either_order(terms):
    graph = _graph()
    graph["nodes"][0]["profile"][1][0]["terms"] = terms
    with pytest.raises(FeatureError) as error:
        decode_request(json.dumps(graph))
    assert error.value.diagnostic["request_form"] == "conflicting_terms"
    assert error.value.diagnostic["path"] == "plan.nodes[0].profile[1][0].terms"


@pytest.mark.parametrize("key", ["$missing", "$$h", "$h * 2", "h+1", "$H"])
def test_unknown_or_expression_keys_stay_invalid(key):
    graph = _graph()
    graph["nodes"][0]["distance"] = {"terms": {key: 1}}
    args, _ = decode_request(json.dumps(graph))
    assert args["plan"]["nodes"][0]["distance"] == {"terms": {key: 1}}
    with pytest.raises(FeatureError) as error:
        compile_submission(args["plan"])
    assert error.value.diagnostic["code"] == "missing_parameter"


def test_only_declared_scalar_slots_of_new_graphs_are_eligible():
    expr = {"terms": {"$h": 1}}
    graph = _graph()
    graph["nodes"][0].update(metadata=expr, distance={**expr, "expression": "$h"})
    graph["nodes"].append({"op": "unknown", "size": [expr, 2, 3]})
    args, _ = decode_request(json.dumps(graph))
    first, _, last = args["plan"]["nodes"]
    assert first["metadata"] == expr
    assert first["distance"] == graph["nodes"][0]["distance"]
    assert last == graph["nodes"][-1]
    for patch in ({"changes": {"h": expr}}, {"repair": {"base": "draft", "nodes": [first]}}):
        assert decode_request(json.dumps(patch))[0] == patch


def test_saved_graph_loader_and_compiler_remain_strict():
    saved = load_unique(json.dumps(_graph()))
    assert saved == _graph()
    with pytest.raises(FeatureError) as error:
        compile_plan(saved)
    assert error.value.diagnostic["code"] == "missing_parameter"


def test_repair_can_define_and_reference_a_parameter_in_one_detached_edit():
    from core.feature_repair import candidate_json, repair_plan

    plan = dict(nodes=[dict(id="a", op="box", size=[2, 3, 4])], output="a")
    ticket = candidate_json(plan)
    patch = dict(params=dict(pitch=7), edits=[dict(node="a", path="size[1]", value=dict(terms={"$pitch": 2}))])
    result = repair_plan(ticket, patch)
    assert result["nodes"][0]["size"][1] == {"terms": {"pitch": 2}}
    assert compile_submission(result)[0]["size"] == [2, 14, 4]
    assert candidate_json(plan) == ticket
    patch["edits"][0]["value"] = dict(terms={"$pitch": 2, "pitch": 3})
    with pytest.raises(FeatureError) as error:
        repair_plan(ticket, patch)
    assert error.value.diagnostic["request_form"] == "conflicting_terms"
    assert candidate_json(plan) == ticket
