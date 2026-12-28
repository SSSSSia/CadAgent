"""Contract tests for new submissions, saved v1 data and protected resubmissions."""
from copy import deepcopy
import json

import pytest

from agent.feature_model import Rejection
from agent.design_state import adding_features
from core.design_requirements import classify_revision, ground_requirements
from core.feature_bindings import compile_submission
from core.feature_plan import FeatureError, compile_plan
from core.feature_request import decode_request


def graph():
    return {
        "params": {"宽": 9, "d": 4},
        "nodes": [
            {"id": "b", "op": "translate", "input": "a",
             "offset": [{"terms": {"宽": -0.5, "d": 1}}, 0, 3]},
            {"id": "a", "op": "box", "size": ["$宽", "$d", 7]},
        ],
        "output": "b",
    }


@pytest.mark.parametrize("form", ["plan", "flat_graph", "encoded_plan", "sibling_params"])
def test_envelopes_are_lossless_and_keep_document(form):
    plan = graph()
    meta = {"document": "Other", "description": "test"}
    body = {"plan": deepcopy(plan)}
    if form == "flat_graph":
        body = deepcopy(plan)
    elif form == "encoded_plan":
        body = {"plan": json.dumps(plan)}
    elif form == "sibling_params":
        body["params"] = body["plan"].pop("params")
    args, detected = decode_request(json.dumps({**body, **meta}))
    assert detected == form
    assert compile_submission(args["plan"]) == compile_plan(plan)
    assert args == {"plan": graph(), **meta}


def test_patch_form_is_unchanged():
    payload = {"changes": {"宽": 5}, "document": "Other"}
    assert decode_request(json.dumps(payload)) == (payload, "changes")


@pytest.mark.parametrize("raw,form", [
    ('{"plan":{},"plan":{}}', "duplicate_key"),
    ('{"plan":{"params":{"p":2,"p":3}}}', "duplicate_key"),
    (json.dumps({"plan": '{"nodes":[{"id":"a","id":"b"}]}'}), "duplicate_key"),
    ('{"changes":{"x":4,"x":7}}', "duplicate_key"),
    ('{"plan":{},"changes":{"a":2}}', "mixed"),
    ('{"changes":{},"code":"x"}', "mixed"),
    ('{"changes":{}}', "invalid_patch"),
    ('{"plan":{"params":{}},"params":{}}', "extra_fields"),
    ('{"plan":{},"output":"a"}', "extra_fields"),
    ('{"nodes":[],"output":"a","code":"x"}', "missing_plan"),
    ('{"plan":{},"document":false}', "invalid_metadata"),
    ('{"plan":[]}', "invalid_plan_type"),
    ('{"nodes":[]}', "missing_plan"),
    ('[]', "invalid_root"),
    ('{', "invalid_json"),
])
def test_ambiguous_or_invalid_input_never_guesses_geometry(raw, form):
    with pytest.raises(FeatureError) as error:
        decode_request(raw)
    assert error.value.diagnostic["request_form"] == form
    assert error.value.diagnostic["code"] == "invalid_request"


def test_canonicalization_never_bypasses_the_compiler():
    plan = graph()
    plan["nodes"][1]["extra"] = 1
    args, _ = decode_request(json.dumps(plan))
    with pytest.raises(FeatureError) as error:
        compile_submission(args["plan"])
    assert error.value.diagnostic["code"] == "unknown_field"


@pytest.mark.parametrize("zero", [False, True])
def test_spare_and_zero_weight_drivers_rejected_only_for_new_graphs(zero):
    plan = graph()
    plan["params"]["free"] = 3
    if zero:
        plan["nodes"][0]["offset"][0]["terms"]["free"] = 0
    saved = deepcopy(plan)
    with pytest.raises(FeatureError) as error:
        compile_submission(plan)
    assert error.value.diagnostic["code"] == "unused_parameter"
    assert compile_submission(plan, preserve=saved) == compile_plan(plan)
    assert saved == plan
    plan["params"]["more"] = 1
    with pytest.raises(FeatureError, match="more"):
        compile_submission(plan, preserve=saved)


@pytest.mark.parametrize("lost", ["constant", "node", "term", "field"])
def test_numerically_equal_revision_must_retain_every_binding(lost):
    old, proposed = graph(), graph()
    shift, block = proposed["nodes"]
    if lost == "constant":
        block["size"][0] = 9
    elif lost == "node":
        block["id"] = shift["input"] = "replacement"
    elif lost == "term":
        shift["offset"][0] = {"terms": {"宽": -0.5}, "offset": 4}
    else:
        block["size"] = [{"terms": {"d": 1}, "offset": 5}, {"terms": {"宽": 1}, "offset": -5}, 7]
    assert compile_plan(proposed)[0]["size"] == compile_plan(old)[0]["size"]
    assert compile_plan(proposed)[1]["offset"] == compile_plan(old)[1]["offset"]
    with pytest.raises(FeatureError) as error:
        compile_submission(proposed, preserve=old)
    assert error.value.diagnostic["code"] == "lost_binding"
    assert old == graph()


def test_parameter_changes_and_reordering_keep_dependencies():
    new = graph()
    new["nodes"].reverse()
    new["params"]["宽"] = 11
    assert compile_submission(new, preserve=graph()) == compile_plan(new)


@pytest.mark.parametrize("coefficients,offset", [({"宽": -1}, 18), ({"宽": 1, "d": 1}, -4)])
def test_formula_change_at_unchanged_numeric_value_is_a_lost_binding(coefficients, offset):
    new = graph()
    new["nodes"][1]["size"][0] = {"terms": coefficients, "offset": offset}
    assert compile_plan(new) == compile_plan(graph())
    with pytest.raises(FeatureError) as error:
        compile_submission(new, preserve=graph())
    assert error.value.diagnostic["code"] == "lost_binding"


def test_equivalent_syntax_and_new_independent_fields_remain_allowed():
    new = graph()
    new["nodes"][1]["size"][0] = {"terms": {"宽": 1.0, "d": 0}, "offset": 0}
    new["nodes"][1]["size"][2] = "$h"
    new["params"]["h"] = 7
    assert compile_submission(new, preserve=graph()) == compile_plan(graph())
    new["nodes"][1]["size"][2] = {"terms": {"h": 1, "宽": 1}, "offset": -9}
    with pytest.raises(FeatureError) as error:
        compile_submission(new, preserve=graph())
    assert error.value.diagnostic["code"] == "lost_binding"


@pytest.mark.parametrize("text,expected", [
    ("将宽改为18，不要增加其他孔", False), ("Change width to 18, do not add features.", False),
    ("增加一个凸台，不要打孔", True), ("Add a feature without drilling holes", True),
])
def test_only_active_clauses_authorize_additions(text, expected):
    assert adding_features(text) is expected


@pytest.mark.parametrize("text", [
    "单位为毫米。创建一个实体，宽设为可修改的参数。", "按厘米，做一个实体，长度设为8。",
    "Units: mm. Create a model and set the width to 20.",
])
def test_introductory_units_do_not_bind_a_new_design_to_the_previous_output(text):
    assert classify_revision(text) == "replace"
    assert classify_revision("单位为毫米。将当前宽度改为5") == "edit"


@pytest.mark.parametrize("axis", list("XYZ"))
def test_explicit_passage_and_axis_survive_missing_or_weaker_extraction(axis):
    others = [a for a in "XYZ" if a != axis]
    phrase = f"沿{axis}轴钻直径0.8cm的贯穿孔"
    text = phrase + f"，孔轴位于 {others[0]}=-7、{others[1]}=19。"
    weaker = json.dumps([dict(kind="bore_group", diameter=8, source=phrase, axis=axis)])
    for reply in ("", "[]", weaker):
        row, = ground_requirements(text, reply).rows
        assert row["positions"] == [{others[0]: -7, others[1]: 19}]
        assert row["axis"] == axis and row["through"] and row["diameter"] == 8
        assert row["count"] == 1


@pytest.mark.parametrize("text", [
    "不要沿X轴钻直径4的通孔", "沿Y轴打直径6深5的通孔", "沿Z轴打直径4的盲孔",
    "沿X轴打直径6的通孔或盲孔", "沿Z轴开直径5的通孔，孔轴位于 X=1、Z=2。",
])
def test_unresolved_or_conflicting_phrases_cannot_confirm_completion(text):
    assert ground_requirements(text).incomplete


def test_directed_blind_depth_is_not_interpreted_as_passage():
    row, = ground_requirements("沿Z方向钻直径6深8的盲孔").rows
    assert row["through"] is False and row["depth"] == 8 and row["diameter"] == 6


def test_repair_exposes_independent_references_without_overwriting_first_error():
    plan = graph()
    plan["params"] = {}
    with pytest.raises(FeatureError) as error:
        compile_submission(plan)
    response = Rejection(error.value, plan=plan)
    assert response.diagnostic == error.value.diagnostic
    assert response.diagnostic["code"] == "missing_parameter"
    assert {row["reference"] for row in response.reference_issues} == {"宽", "d"}
    assert json.loads(response.splitlines()[-1]) == response.reference_issues
