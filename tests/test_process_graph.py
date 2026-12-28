from copy import deepcopy
from types import SimpleNamespace
import pytest

from ui.process_graph import descendants, failed_node, features, graph_key


def _plan():
    return dict(params={"width": 15, "n": 4}, output="out", nodes=[
        dict(id="out", op="cut", left="base", right="array"),
        dict(id="placed", op="attach", input="seed",
             reference={"node": "base", "kind": "plane", "direction": "Z"}),
        dict(id="seed", op="cylinder", radius=2, height=18),
        dict(id="base", op="box", size=["$width", 30, 10]),
        dict(id="array", op="linear_pattern", input="placed", count="$n", step=[0, 6, 0]),
    ])


def test_parents_drivers_and_all_downstream_in_compiler_order():
    plan = _plan()
    before = deepcopy(plan)
    graph = features(plan)
    assert plan == before
    assert graph["out"].parents == (("left", "base"), ("right", "array"))
    assert graph["placed"].parents == (("input", "seed"), ("reference", "base"))
    assert graph["array"].drivers == ("n",)
    assert graph["base"].drivers == ("width",)
    assert not graph["out"].drivers
    assert descendants(graph, "base") == ["placed", "array", "out"]
    assert not descendants(graph, "out")
    assert len({(f.layer, f.lane) for f in graph.values()}) == len(graph)
    assert all(graph[p].layer < f.layer for f in graph.values() for _, p in f.parents)


@pytest.mark.parametrize("bad", ["out", "missing"])
def test_graph_requires_a_valid_plan(bad):
    plan = _plan()
    plan["nodes"][0]["left"] = bad
    with pytest.raises(ValueError):
        features(plan)


def test_linkage_uses_current_plan_and_identity_and_host_node_only():
    state = {"identity": "a:1", "record": "version1"}
    assert graph_key(state) != graph_key(dict(state, identity="a:2"))
    assert graph_key(state) != graph_key(dict(state, record="version2"))
    assert graph_key(None) is None
    assert failed_node("node=body") == ""
    assert failed_node(SimpleNamespace(diagnostic={"node": "<body>"})) == ""
    assert failed_node(SimpleNamespace(diagnostic={"node": "body"})) == "body"
