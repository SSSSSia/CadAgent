"""Two-ended placements are typed graph operations, never indexed subshapes."""
from copy import deepcopy

import pytest

from agent.request_context import wire_tools
from core.design_intent import DesignBrief
from core.feature_bindings import compile_submission
from core.feature_plan import FeatureError, compile_plan, impacted
from core.feature_repair import candidate_json, changed_nodes, repair_plan
from core.plan_diagnostics import reference_issues
from core.plan_preflight import preflight
from ui.parameter_info import parameter_index
from ui.process_graph import features


def _graph(**change):
    spec = dict(id="s", op="attach", input="b", source=dict(kind="bounds", at=["min", "center", "min"]),
                reference=dict(node="a", kind="bounds", at=["max", "center", "min"]))
    spec.update(change)
    return dict(output="s", params={"w": 20}, nodes=[
        spec, dict(id="a", op="box", size=["$w", 30, 10], origin=[6, -22, 3]),
        dict(id="b", op="box", size=[4, 6, 5], origin=[-50, 70, -16])])


def test_bounds_translations_drive_later_coordinates_and_invalidate_derived_nodes():
    graph = _graph()
    graph["nodes"].append(dict(id="derived", op="box", origin=["@s.max.X", 0, "@s.center.Z"], size=[1]*3))
    graph["output"] = "derived"
    pristine = deepcopy(graph)
    nodes = compile_submission(graph)
    assert graph == pristine
    assert nodes[-1]["origin"] == [30, 0, 5.5]
    assert impacted(graph, "w") == ["a", "s", "derived"]
    assert preflight(nodes)["s"].lo == (26, -10, 3)
    assert tuple(features(graph)["s"].parents) == (("input", "b"), ("reference", "a"))
    new = repair_plan(candidate_json(graph), dict(params={"w": 42}))
    rebuilt = compile_plan(new)
    assert changed_nodes(nodes, rebuilt) == {"a", "s", "derived"}
    assert rebuilt[-1]["origin"] == [52, 0, 5.5]


def test_analytic_bounds_attachment_is_available_to_prebuild_sampling():
    graph = _graph(offset=[0, 0, 1])
    graph["nodes"].append(dict(id="all", op="union", left="a", right="s"))
    graph["output"] = "all"
    spec = dict(kind="connected")
    brief = DesignBrief.freeze("连成一体", [], dict(assumptions=[], solids=1, checks=[spec]), plan=graph)
    check, = brief.data["checks"]
    assert check["at"] == [16, -7, 8] and check["to"] == [28, -7, 6.5]
    assert spec == {"kind": "connected"}


@pytest.mark.parametrize("change,field", [
    (dict(source=None), "source"),
    (dict(anchor=[1, 2, 3]), "anchor"),
    (dict(source=dict(kind="plane", node="a")), "source.node"),
    (dict(source=dict(kind="bounds", at=["min", "max"])), "source.at"),
    (dict(source=dict(kind="bounds", at=["min", "max", 0])), "source.at"),
    (dict(source=dict(kind="bounds", position=[0, 0, 0])), "source.position"),
    (dict(reference=dict(kind="bounds", node="a", direction="X")), "reference.direction"),
    (dict(reference=dict(node="a", kind="plane", at=["min"]*3)), "reference.at"),
    (dict(source=dict(kind="circle", radius=-1)), "source.radius"),
    (dict(source=dict(kind="plane", adjacent=dict(kind="line", index=0))), "source.adjacent.index"),
    (dict(align="rotate"), "align"), (dict(align="mate"), "source.kind"), (dict(gap=0), "gap"),
    (dict(align="coaxial", source=dict(kind="line")), "source.direction"),
    (dict(align="mate", gap=-.1, source=dict(kind="plane"),
          reference=dict(kind="plane", node="a")), "gap"),
])
def test_bad_placement_never_reaches_the_kernel(change, field):
    with pytest.raises(FeatureError) as raised:
        compile_plan(_graph(**change))
    assert raised.value.diagnostic["path"] == "s." + field


def test_face_filters_resolve_both_numeric_drivers_and_dimensions_without_inverting_them():
    graph = _graph(align="mate", gap="$g",
                   source=dict(kind="plane", direction="Z", position=["@b.center.X", "$y", -11],
                               adjacent=dict(kind="circle", radius="$r")),
                   reference=dict(node="a", kind="plane", direction="X"))
    graph["params"].update(g=.25, y=73, r=3)
    nodes = compile_submission(graph)
    assert nodes[-1]["source"]["position"] == [-48, 73, -11]
    assert preflight(nodes)["s"] is None
    info = parameter_index(graph["params"], graph)
    for key in ("g", "y", "r"):
        assert info[key].dimension == "length" and impacted(graph, key) == ["s"]
    graph["nodes"][0]["source"]["position"][0] = "@missing.center.X"
    assert any(e["reference"] == "missing" for e in reference_issues(graph))


def test_static_bounds_are_not_invented_for_geometrically_solved_attachments():
    graph = _graph(source=dict(kind="plane", direction="X"))
    graph["nodes"].append(dict(id="result", op="cylinder", height="@s.size.Z", radius=1))
    graph["output"] = "result"
    with pytest.raises(FeatureError) as raised:
        compile_plan(graph)
    assert raised.value.diagnostic["code"] == "unresolved_dimension"


def test_protected_replacement_cannot_turn_a_placement_into_a_translation():
    original = _graph()
    plan = deepcopy(original)
    plan["nodes"][0] = dict(id="s", op="translate", input="b", offset=["@a.max.X", 0, 0])
    with pytest.raises(FeatureError) as raised:
        compile_submission(plan, preserve=original)
    assert raised.value.diagnostic["code"] == "lost_binding"
    changed = deepcopy(original)
    changed["params"]["w"] = 35
    assert compile_submission(changed, preserve=original)[-1]["op"] == "attach"


def test_extended_placement_schema_is_consistent_across_modes():
    for detail in (False, True):
        entry, = wire_tools({"apply_features"}, creating=True, detailed=detail)
        ops = entry["function"]["parameters"]["properties"]["plan"]["properties"]["nodes"]["items"]["anyOf"]
        fields = next(o["properties"] for o in ops if "attach" in o["properties"]["op"]["enum"])
        assert "node" not in fields["source"]["properties"]
        assert "node" in fields["reference"]["required"]
        assert fields["align"]["enum"] == ["mate", "coaxial"]
        assert "bounds" in fields["source"]["properties"]["kind"]["enum"]
