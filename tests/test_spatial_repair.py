"""Pure DAG repair tests. Kernel equivalence is checked by verify_spatial.py."""
from copy import deepcopy

import pytest

from agent.feature_drafts import DraftStore, Evaluation
from core.feature_plan import FeatureError
from core.spatial_repair import check_patch, propose, repair_focus


def plan():
    return dict(params={"h": 8.0, "w": 12}, nodes=[
        dict(id="stock", op="box", size=["$w", 12, 12]),
        dict(id="tool", op="cylinder", height="$h", radius=2, origin=[4, 4, 2]),
        dict(id="diff", op="cut", left="stock", right="tool")], output="diff")


def failure(axis="+Z"):
    return dict(spec=dict(kind="opening", at=[4, 4, 5], radius=2, axis=axis),
                measured=dict(path_clearance=0, missing_walls=[]), status="fail")


BOX = ([0, 0, 0], [12, 12, 12])


def test_unambiguous_driver_only_and_immutable_inputs():
    draft, miss = plan(), failure()
    assert repair_focus(draft, [miss]) == ("tool",)
    new, detail = propose(draft, miss, ("tool",), BOX)
    assert new["params"] == {"w": 12, "h": 10}
    assert detail == dict(node="tool", path="height", driver="h", before=8, after=10)
    assert draft == plan() and new["nodes"] == draft["nodes"]


@pytest.mark.parametrize("axis", ["+X", "-Y", "-Z"])
def test_direction_is_world_signed(axis):
    draft = plan()
    i = "XYZ".index(axis[1])
    draft["nodes"][1]["axis"] = axis.lstrip("+")
    draft["nodes"][1]["origin"][i] = 2 if axis.startswith("+") else 10
    revised, _ = propose(draft, failure(axis), ("tool",), BOX)
    assert revised["params"]["h"] == 10
    opposite = ("-" if axis.startswith("+") else "+") + axis[1]
    assert propose(draft, failure(opposite), ("tool",), BOX) is None


def test_no_auto_edit_if_incomplete_multicausal_or_not_a_clear_path():
    miss = failure()
    assert not repair_focus(plan(), [{**miss, "status": "unknown"}])
    assert not repair_focus(plan(), [miss, {"spec": {"kind": "solids"}, "status": "fail"}])
    assert not propose(plan(), miss, ("stock", "tool"), BOX)
    assert not propose(plan(), miss, ("stock",), BOX)
    point_only = failure()
    del point_only["spec"]["radius"]
    assert not propose(plan(), point_only, ("tool",), BOX)
    for measured in ({}, {"missing_walls": ["-Y"], "path_clearance": 0},
                     {"missing_walls": [], "path_clearance": 1}):
        assert not propose(plan(), {**miss, "measured": measured}, ("tool",), BOX)
    draft = plan()
    draft["nodes"][1]["anchor"] = "center"
    assert not propose(draft, miss, ("tool",), BOX)
    shared = plan()
    shared["nodes"][0]["size"][1] = "$h"
    with pytest.raises(FeatureError, match="also drives"):
        propose(shared, miss, ("tool",), BOX)


def test_secondary_diagnostics_never_allow_execution_of_invalid_input_or_supplant_primary_error(monkeypatch):
    from agent import spatial_repair
    from agent.intent_review import IntentReview
    from agent.feature_model import Rejection

    draft = plan()
    review = IntentReview("Create an opening along +Z")
    review.bind({"intent": dict(solids=1, assumptions=[], checks=[failure()["spec"]])}, None)
    called = []

    def unavailable(*args, **kwargs):
        called.append(True)
        raise ValueError("no preview")

    monkeypatch.setattr(spatial_repair.feature_model, "_build", unavailable)
    for code in ("invalid_value", "missing_parameter", "invalid_intent", "unused_parameter", "unused_parameter"):
        error = FeatureError(code, "original")
        spatial_repair.diagnose_unbound(review, error, draft, Evaluation(), None)
        assert "original" in Rejection(error) and "preview_failures" not in error.diagnostic
    assert called == [True] and not review.readings and not review.live and not review.trial_used


def test_measurement_translation_not_resize():
    draft = dict(params={"s": -4}, nodes=[dict(id="a", op="box", size=[10, 12, 14]),
                                          dict(id="b", op="translate", input="a", offset=["$s", 2, 3])],
                 output="b")
    row = dict(status="fail", spec=dict(kind="bounds", min=[5, 2, 3], max=[15, 14, 17]),
               measured=dict(min=[-4, 2, 3], max=[6, 14, 17]))
    assert repair_focus(draft, [row]) == ("b",)
    new, info = propose(draft, row, ("b",), BOX)
    assert new["params"]["s"] == 5 and info["path"] == "offset[0]"
    row["spec"]["max"][0] = 16
    assert not propose(draft, row, ("b",), BOX)


@pytest.mark.parametrize("edit", [
    lambda p: p["params"].update(w=18),
    lambda p: p["params"].update(spare=1),
    lambda p: p["nodes"][0].update(size=[20, 12, 12]),
    lambda p: p["nodes"][1].update(height=10),
    lambda p: p["nodes"][1].update(height={"terms": {"h": 1}, "offset": 2}),
    lambda p: p["nodes"][1].update(axis="-Z"),
    lambda p: p["nodes"][2].update(right="stock"),
    lambda p: p.update(output="stock"),
])
def test_forbid_escape_from_failed_node(edit):
    draft = plan()
    new = deepcopy(draft)
    edit(new)
    with pytest.raises(FeatureError):
        check_patch(draft, new, ("tool",))


def test_private_draft_scope_survives_illegal_patch(monkeypatch):
    monkeypatch.setattr("agent.feature_drafts._scope", lambda doc: 1)
    store = DraftStore()
    evaluation = Evaluation()
    store.reject(plan(), None, evaluation, {"node": "tool", "focus": ["tool"]})
    assert store.focus == ("tool",) and "tool" in store.hint()
    ticket = store.base
    with pytest.raises(FeatureError, match="local"):
        store.resume({"base": ticket, "params": {"w": 20}}, None)
    accepted, cache = store.resume({"base": ticket, "params": {"h": 10}}, None)
    assert accepted["params"] == {"w": 12, "h": 10} and cache is not evaluation
    cache.shapes["tool"] = object()
    store.reject(accepted, None, cache, {"code": "kernel_error", "node": "stock"})
    assert store.base == ticket and store.focus == ("tool",) and not evaluation.shapes
    assert next(r["value"] for r in store.local_fields() if r["path"] == "height") == 8
    store.clear()
    assert not store.base and not store.focus


def test_local_schema_only_offers_the_retained_ticket_and_editable_numeric_inputs():
    from agent.request_context import wire_tools
    draft = plan()
    draft["nodes"][1]["height"] = dict(terms=dict(h=.5), offset=1)
    draft["nodes"][1]["origin"][0] = "$w"
    store = DraftStore()
    store.reject(draft, None, Evaluation(), {"node": "tool", "focus": ["tool"]})
    fields = store.local_fields()
    height, = (r for r in fields if r["path"] == "height")
    assert height["driver"] == "h" and height["parameter"] == 8 and height["value"] == 5
    assert height["coefficient"] == .5 and height["offset"] == 1
    assert not any(r["path"] == "origin[0]" for r in fields)
    ordinary = wire_tools({"apply_features"}, repair=True)
    schema = wire_tools({"apply_features"}, repair=True, scoped=True, local_fields=fields,
                        ticket_id=store.base)[0]["function"]["parameters"]["properties"]["repair"]
    assert schema["minProperties"] == 2 and not schema["additionalProperties"]
    props = schema["properties"]
    assert set(props) == {"base", "params", "edits"} and props["base"]["enum"] == [store.base]
    assert props["params"]["properties"] == {"h": {"type": "number"}}
    assert not props["params"]["additionalProperties"]
    literal = props["edits"]["items"]["properties"]
    assert literal["node"]["enum"] == ["tool"] and literal["value"]["type"] == "number"
    assert set(literal["path"]["enum"]) == {"radius", "origin[1]", "origin[2]"}
    assert wire_tools({"apply_features"}, repair=True) == ordinary
    with pytest.raises(FeatureError) as err:
        store.resume({"base": store.base, "edits": [dict(node="tool", path="height", value=9)]}, None)
    assert err.value.diagnostic["scope_issue"] == "structure"
    accepted, _ = store.resume({"base": store.base, "params": {"h": 16}}, None)
    assert accepted["nodes"] == draft["nodes"] and accepted["params"]["h"] == 16


def test_scoped_repair_can_fall_back_to_numbers_bound_to_the_retained_draft():
    from agent.request_context import wire_tools
    store = DraftStore()
    source = plan()
    source["nodes"][1]["origin"][0] = "$w"  # also drives the stock and must not be advertised
    source["nodes"][1]["height"] = dict(terms={"h": 2}, offset=1)
    store.reject(source, None, Evaluation(), {"focus": ["tool"], "passed_checks": [0]})
    ticket = store.base
    assert not store.numbered
    with pytest.raises(FeatureError, match="existing node"):
        store.resume(dict(base=ticket, edits=[dict(node="wrong", path="height", value=4)]), None)
    assert store.numbered and "repair.values" in store.hint()
    fields = store.local_fields()
    slots = {r["path"]: r["slot"] for r in fields}
    assert set(slots) == {"height", "radius", "origin[1]", "origin[2]"}
    schema = wire_tools({"apply_features"}, repair=True, scoped=True, ticket_id=ticket,
                        local_fields=fields)[0]["function"]["parameters"]["properties"]["repair"]
    assert schema["required"] == ["base", "values"] and not schema["additionalProperties"]
    allowed = schema["properties"]["values"]
    assert set(allowed["properties"]) == set(slots.values()) and not allowed["additionalProperties"]
    for changes in [dict(values={}), dict(values={"v99": 7}), dict(values=[]),
                    dict(values={slots["height"]: "5"}), dict(values={slots["height"]: True}),
                    dict(values={slots["height"]: 5}, params={"h": 5})]:
        with pytest.raises(FeatureError):
            store.resume(dict(base=ticket, **changes), None)
        assert store.local_fields() == fields and store.base == ticket
    patch = {slots["height"]: 4.5, slots["origin[2]"]: -3}
    revised, _ = store.resume(dict(base=ticket, values=patch), None)
    assert revised["params"] == dict(h=4.5, w=12) and revised["nodes"][1]["origin"][2] == -3
    assert revised["nodes"][1]["height"] == source["nodes"][1]["height"]
    store.clear()
    assert not store.numbered
    with pytest.raises(FeatureError, match="latest"):
        store.resume(dict(base=ticket, values=patch), None)


def test_preserve_passing_indices_but_accept_progress_and_expire_on_document_change(monkeypatch):
    version = [1]
    monkeypatch.setattr("agent.feature_drafts._scope", lambda doc: version[0])
    store = DraftStore()
    evaluation = Evaluation()
    original = {"code": "spatial_mismatch", "passed_checks": [0, 2]}
    store.reject(plan(), None, evaluation, original)
    ticket = store.base
    assert ticket and store.protects(None) and not store.focus
    patch = {"base": ticket, "params": {"h": 9}}
    changed, cache = store.resume(patch, None)
    assert cache is not evaluation
    cache.shapes["tool"] = object()
    for failed in ({"code": "kernel_error"}, {"code": "unused_parameter"},
                   {"code": "target_mismatch", "stage": "preflight"},
                   {"code": "spatial_mismatch", "passed_checks": [0, 1]}):
        store.reject(changed, None, cache, failed)
        assert failed.get("kept_measured_draft") or failed.get("lost_checks") == [2]
        assert store.base == ticket and not evaluation.shapes
    store.reject(changed, None, cache, {"code": "spatial_mismatch", "passed_checks": [0, 1, 2]})
    assert store.base != ticket and store.passed == {0, 1, 2}
    version[0] += 1
    assert not store.protects(None)
    with pytest.raises(FeatureError, match="changed"):
        store.resume({**patch, "base": store.base}, None)
    assert not store.base and not store.passed


def test_hidden_shared_parameter_change_cannot_escape_scope():
    draft = plan()
    # Both values can change together without changing the other branch's resolved size.
    draft["nodes"][0]["size"][0] = {"terms": {"w": 1, "h": -1}, "offset": 10}
    changed = {**draft, "params": {"w": 14, "h": 10}}
    with pytest.raises(FeatureError, match="local"):
        check_patch(draft, changed, ("tool",))
