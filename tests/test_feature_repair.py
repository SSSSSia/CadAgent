"""Turn-scoped draft repairs and dependency reuse, independent of Part."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from agent.completion import VerificationProgress
from agent.controller import AgentController
from agent.document_edit import current_drafts, reviewing
from agent.feature_drafts import DraftStore, Evaluation
from agent.feature_model import Rejection
from agent.loop import AgentLoop, ToolExecution
from agent.request_context import wire_tools
from core.feature_plan import FeatureError, compile_plan
from core.feature_repair import candidate_json, changed_nodes, repair_plan
from core.feature_request import decode_request
from core.session import ChatSession


def graph():
    return {"output": "result", "params": {"d": 8}, "nodes": [
        {"id": "body", "op": "box", "size": [24, 20, 12]},
        {"id": "tool", "op": "cylinder", "radius": {"terms": {"d": 0.5}}, "height": 14},
        {"id": "hole", "op": "translate", "input": "tool", "offset": [6, 8, -1]},
        {"id": "result", "op": "cut", "left": "body", "right": "hole"},
    ]}


def edit(path, value, node="tool"):
    return dict(node=node, path=path, value=value)


def error():
    return FeatureError("target_mismatch", "Wrong diameter", "tool.radius", node="tool", operation="cylinder")


def fail(drafts, plan):
    drafts.reject(plan, None, Evaluation(), error().diagnostic)
    return Rejection(error(), plan=plan, drafts=drafts)


def test_numeric_path_nested_terms_and_metadata_are_distinct():
    source = graph()
    raw = candidate_json(source)
    patch = {"base": "draft", "edits": [edit("radius.terms.d", .75), edit("size[1]", 22, "body")],
             "params": {"d": 10}}
    data = json.dumps({"repair": patch, "description": "short correction"})
    request, form = decode_request(data)
    assert form == "repair" and request["description"] == "short correction"
    new = repair_plan(raw, request["repair"])
    assert source == graph()
    result = {n["id"]: n for n in compile_plan(new)}
    assert result["tool"]["radius"] == 7.5 and result["body"]["size"] == [24, 22, 12]


def test_remove_invalid_field_missing_parameter_and_output_repair_together():
    original = graph()
    original["nodes"][1]["bad"] = 4
    del original["params"]["d"]
    original["params"]["unbound"] = 0
    fixed = repair_plan(candidate_json(dict(original, output="unknown")),
                        dict(output="result", edits=[edit("bad", None)], params={"d": 8, "unbound": None}))
    assert fixed == graph()


@pytest.mark.parametrize("extra", [{"plan": {}}, {"nodes": []}, {"document": ""}, {"changes": {"d": 1}},
                                    {"params": {}}, {"code": "value"}])
def test_repair_cannot_switch_documents_or_mix_interfaces(extra):
    with pytest.raises(FeatureError):
        decode_request(json.dumps({"repair": {"base": "old"}, **extra}))


@pytest.mark.parametrize("patch", [
    {}, {"plan": graph()}, {"edits": "not a list"}, {"params": {"wrong": None}},
    {"params": {"d": True}}, {"params": {"d": 8}}, {"params": {"d": 1e999}},
    {"edits": [edit("id", "renamed")]}, {"edits": [edit("op", "box")]},
    {"edits": [edit("height", 18, "doesnt_exist")]}, {"edits": [edit("size", 5)]},
    {"edits": [edit("radius", 6), edit("radius.terms.d", 1)]},
    {"edits": [edit("height", 6), edit("height", 9)]},
    {"edits": [edit("origin[0]", 1)]}, {"edits": [edit("size[-1]", 1, "body")]},
    {"edits": [edit("size[1]", None, "body")]}, {"edits": [edit("size[3]", 5, "body")]},
    {"edits": [edit("size[1٢]", [1, 2, 3], "body")]},
    {"edits": [edit("__class__.id", "bad")]}, {"edits": [edit("radius.terms[0]", 0)]},
    {"edits": [edit("radius.terms.d", 1), edit("bad", 4)]},
    {"edits": [edit("height", i) for i in range(33)]},
])
def test_malformed_or_overlapping_patch_is_atomic(patch):
    unchanged = graph()
    with pytest.raises(FeatureError):
        repair_plan(candidate_json(unchanged), patch)
    assert unchanged == graph()


def test_no_ticket_for_duplicate_ids_or_opaque_inputs():
    nodes = graph()["nodes"]
    for plan in (None, {}, {"nodes": nodes + nodes}, {"nodes": [None]}, {"nodes": [{"op": "unknown"}]},
                 {"nodes": nodes, "extra": 1}, dict(graph(), output="x" * 65536)):
        assert not candidate_json(plan)


def test_incremental_evaluation_reuses_only_numeric_subgraphs_with_clean_dependencies():
    a = compile_plan(graph())
    b = compile_plan(repair_plan(candidate_json(graph()), {"params": {"d": 6}}))
    assert changed_nodes(a, b) == {"tool", "hole", "result"}
    cache = Evaluation()
    shapes = cache.start(a)
    shapes.update({node["id"]: object() for node in a})
    assert cache.start(b) == {"body": shapes["body"]}
    assert cache.start(b) == {"body": shapes["body"]}
    plan = graph()
    plan["nodes"][2] = dict(id="hole", op="attach", input="tool",
                            reference=dict(node="body", kind="plane", direction="Z"))
    old = compile_plan(plan)
    plan["nodes"][0]["size"][1] = 28
    assert changed_nodes(old, compile_plan(plan)) == {"body", "hole", "result"}


def test_latest_ticket_only_and_private_cache_context_lifetime():
    store = DraftStore()
    first = fail(store, graph())
    second = fail(store, graph())
    assert first.repair_base != second.repair_base and second.draft_signature == first.draft_signature
    with pytest.raises(FeatureError, match="latest"):
        store.resume({"base": first.repair_base, "params": {"d": 9}}, None)
    with reviewing(None, store):
        with reviewing(None):
            assert current_drafts() is None
        assert current_drafts() is store
        result, _ = store.resume(dict(base=second.repair_base, params={"d": 6}), None)
        assert result["params"] == {"d": 6}
    assert current_drafts() is None
    with pytest.raises(FeatureError, match="changed"):
        store.resume({"base": store.base}, SimpleNamespace(Uid="Other"))
    assert not store.base


@pytest.mark.parametrize("mode", ["react", "auto"])
def test_loop_advertises_repair_only_until_a_new_instruction(mode):
    loop = AgentLoop(AgentController(ChatSession()), "", mode)
    first = loop.start("创建长24宽20高12的实体")
    assert "repair.base" not in first.messages[0]["content"]
    result = fail(loop.drafts, graph())
    action = loop.handle_tool_results([
        ToolExecution("apply_features", json.dumps({"plan": graph()}), "call", "", result, True)])
    assert result.repair_base in action.messages[0]["content"]
    if mode == "auto":
        params = next(t["function"]["parameters"] for t in action.tools if t["function"]["name"] == "apply_features")
        assert "repair" in params["properties"] and "changes" not in params["properties"]
        assert "plan" not in params["required"]
    loop.queue_steering("长度改为26")
    loop.prepare_llm_call()
    assert not loop.drafts.base
    bounded = wire_tools({"apply_features"}, bounded=True, repair=True)[0]["function"]["parameters"]
    assert "repair" not in bounded["properties"]


def test_changing_only_the_repair_ticket_is_not_progress():
    store, checks = DraftStore(), VerificationProgress()
    for _ in range(3):
        result = fail(store, graph())
        ex = ToolExecution("apply_features", json.dumps({"plan": graph()}), "call", "", result, True)
        checks.observe([ex])
    assert checks.repeats >= 2
