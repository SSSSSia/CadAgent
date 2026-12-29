"""Dimensions are host-evaluated dependencies, not extra document expressions."""
from __future__ import annotations

from copy import deepcopy
import json

import pytest

from agent.feature_drafts import Evaluation
from core.feature_bindings import binding_summary, bindings, compile_submission, solve_binding
from core.feature_plan import FeatureError, compile_plan, decode, impacted
from core.feature_repair import changed_nodes
from core.native_plan import native_steps
from core.plan_diagnostics import invalid_inputs, reference_issues
from core.spatial_repair import check_patch
from ui.parameter_info import parameter_index
from ui.process_graph import descendants, features


def plan():
    # Declared out of order. A location and a size are both independently linked.
    return dict(params={"幅": 40, "h": 9, "t": 3}, output="end", nodes=[
        dict(id="end", op="cut", left="上游", right="probe"),
        dict(id="probe", op="cylinder", radius={"terms": {"@上游.size.Y": .25}},
             origin=["@上游.center.X", "@上游.center.Y", {"terms": {"@上游.min.Z": 1, "t": 1}}],
             height={"terms": {"@上游.max.Z": 1, "@上游.min.Z": -1, "t": -1}, "offset": 2}),
        dict(id="上游", op="box", origin=[-4, 12, 4], size=["$幅", 20, "$h"])])


def test_dimension_solver_keeps_the_symbolic_graph_and_recomputes_after_an_edit():
    raw = plan()
    old = deepcopy(raw)
    nodes = compile_submission(raw)
    assert raw == old
    assert [n["id"] for n in nodes] == ["上游", "probe", "end"]
    assert nodes[1]["origin"] == [16, 22, 7] and nodes[1]["height"] == 8 and nodes[1]["radius"] == 5
    assert nodes[1]["dimensions"]["@上游.max.Z"] == 13
    restored = decode(json.dumps({"version": 1, "plan": raw}))
    restored["params"].update(幅=60, h=12, t=1)
    next_nodes = compile_submission(restored, preserve=raw)
    assert next_nodes[1]["origin"] == [26, 22, 5] and next_nodes[1]["height"] == 13
    assert impacted(raw, "幅") == ["上游", "probe", "end"]
    assert impacted(raw, ["t"]) == ["probe", "end"]
    assert not reference_issues(raw) and not invalid_inputs(raw)


@pytest.mark.parametrize("axis", list("XYZ"))
@pytest.mark.parametrize("sign", ["", "-"])
def test_signed_cylinder_extrema_and_reference_only_parent(axis, sign):
    k = "XYZ".index(axis)
    a = dict(id="tube", op="cylinder", radius=3, height=8, axis=sign + axis, origin=[-2, 5, 10])
    b = dict(id="mark", op="box", size=[1, 2, "@tube.size." + axis],
             origin=["@tube.min." + axis, "@tube.center." + axis, "@tube.max." + axis])
    raw = dict(nodes=[b, a], output="mark")
    part = compile_plan(raw)[-1]
    start = a["origin"][k]
    assert part["size"] == [1, 2, 8]
    assert part["origin"] == [start + d for d in ([-8, -4, 0] if sign else [0, 4, 8])]
    assert "@tube.min." in binding_summary(raw) and "Fields are constant" not in binding_summary(raw)


def test_multi_source_with_profile_translation_union_and_pattern():
    raw = dict(nodes=[
        dict(id="a", op="extrude", plane="XZ", profile=[[0, 0], [3, 0], [0, 2]], distance=6),
        dict(id="b", op="translate", input="a", offset=[0, "@a.size.Y", 0]),
        dict(id="both", op="union", left="b", right="a"),
        dict(id="step", op="box", size=[1, 2, "@both.size.Z"]),
        dict(id="array", op="linear_pattern", input="step", count=4,
             step=[{"terms": {"@both.size.Y": 1, "@step.size.Y": -1}}, 0, 0]),
        dict(id="last", op="box", origin=["@array.max.X", "@a.min.Y", "@both.max.Z"], size=[1]*3),
    ], output="last")
    nodes = compile_plan(raw)
    assert nodes[-2]["step"] == [10, 0, 0]
    assert nodes[-1]["origin"] == [31, -6, 2]
    assert len(features(raw)["last"].parents) == 3


@pytest.mark.parametrize("bad", ["@foo.bar.X", "@a.min", "@a.min.Q", "@上游.min.X + 3", "@.min.X",
                                 "@上游.min.X.__class__", "@上游.min.x", {"terms": {"@上游.min.X": 0}},
                                 {"terms": {"@上游.size.X": float("inf")}}])
def test_dimension_formula_is_never_executable(bad):
    raw = plan()
    raw["nodes"][1]["radius"] = bad
    with pytest.raises(FeatureError) as exc:
        compile_plan(raw)
    assert exc.value.diagnostic["path"] == "probe.radius"


@pytest.mark.parametrize("field,op", [("count", "linear_pattern"), ("angle", "polar_pattern")])
def test_units_exclude_angles_and_counts(field, op):
    raw = plan()
    node = dict(id="replicas", op=op, input="end", count=2)
    node[field] = {"terms": {"@上游.size.Y": 1}}
    raw["nodes"].append(node)
    raw["output"] = node["id"]
    with pytest.raises(FeatureError, match="only for lengths"):
        compile_plan(raw)


@pytest.mark.parametrize("token,error", [("@missing.center.X", "missing_node"),
                                         ("@probe.size.Y", "cycle"), ("@end.max.Z", "cycle")])
def test_topology_includes_all_length_expressions(token, error):
    raw = plan()
    raw["nodes"][1]["height"] = {"terms": {token: 2}}
    with pytest.raises(FeatureError) as exc:
        compile_plan(raw)
    assert exc.value.diagnostic["code"] == error
    assert reference_issues(raw)[0]["code"] == error


def test_ambiguous_cut_cannot_drive_a_placement_but_proved_axis_can():
    raw = plan()
    raw["nodes"].append(dict(id="next", op="box", origin=[0, 0, "@end.max.Z"], size=[1]*3))
    raw["output"] = "next"
    with pytest.raises(FeatureError) as exc:
        compile_plan(raw)
    assert exc.value.diagnostic["code"] == "unresolved_dimension"
    raw["nodes"][-1]["origin"] = ["@end.max.X", 0, 0]
    assert compile_plan(raw)[-1]["origin"][0] == 36


def test_no_silent_override_inversion_or_native_flattening():
    raw = plan()
    changed = deepcopy(raw)
    changed["nodes"][1]["origin"][0] = 16
    with pytest.raises(FeatureError, match="Protected edit"):
        compile_submission(changed, preserve=raw)
    with pytest.raises(FeatureError):
        check_patch(raw, changed, ["probe"])
    with pytest.raises(FeatureError, match="cannot be inverted"):
        solve_binding(raw, "probe", "height", 20)
    with pytest.raises(FeatureError, match="Other inputs"):
        solve_binding(raw, "上游", "size[0]", 54, isolated=True)
    with pytest.raises(FeatureError, match="cannot preserve"):
        native_steps(raw)
    with pytest.raises(FeatureError, match="no effect"):
        compile_submission(dict(raw, params={**raw["params"], "dormant": 6}))


def test_process_map_edit_preview_and_repair_cache_share_the_dependency_order():
    raw = plan()
    info = parameter_index(raw["params"], raw)
    assert info["幅"].affected == ("上游", "probe", "end")
    assert info["t"].fields == ("probe.origin[2]", "probe.height")
    graph = features(raw)
    assert graph["probe"].parents == (("dimension", "上游"),)
    assert descendants(graph, "上游") == ["probe", "end"]
    assert graph["probe"].drivers == ("t",)
    assert "origin[2] ← @上游.min.Z + $t = 7" in graph["probe"].links
    assert "height ← @上游.max.Z − @上游.min.Z − $t + 2 = 8" in graph["probe"].links
    driven = next(r for r in bindings(raw) if r["path"] == "height")
    assert driven["coefficient"] is None and driven["driver"] is None and driven["value"] == 8
    old = compile_plan(raw)
    cache = Evaluation(nodes=old, shapes={n["id"]: object() for n in old})
    raw["nodes"][2]["origin"][0] -= 10
    raw["params"]["幅"] += 20
    current = compile_plan(raw)
    assert current[1] == old[1]  # equal center, changed input
    assert changed_nodes(old, current) == set(cache.shapes)
    assert not cache.start(current)
