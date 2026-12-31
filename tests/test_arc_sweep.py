"""Geometry of free arcs and support-relative spans, without a CAD kernel."""
from __future__ import annotations

import math

import pytest

from core.arc_sweep import Arc
from core.arch_feature import Arch
from core.feature_bindings import compile_submission
from core.feature_plan import FeatureError, compile_plan, impacted
from core.parameter_info import parameter_index
from core.plan_preflight import preflight
from core.witness_regions import Regions


def arc(**change):
    return {**dict(id="a", op="arc_sweep", start=[10, 0, 0], via=[0, 10, 0], end=[-10, 0, 0],
                   radius=1), **change}


def arch(**change):
    base = dict(id="a", op="box", size=[60, 40, 50], origin=[-30, 15, -10])
    node = dict(id="b", op="add_arch", input="a", side="+Z", axis="X", radius=2, span=30, gap=10)
    return dict(nodes=[base, {**node, **change}], output="b")


@pytest.mark.parametrize("change", [
    {"start": [0, 10, 0]}, {"via": [-10, 0, 0]}, {"via": [0, 0, 0]}, {"radius": 10},
    {"via": [1, 2]}, {"radius": 0}, {"end": [0, 0, math.inf]}, {"radius": True},
    {"via": [0, 0.00000001, 0]}, {"origin": [0, 0, 0]}, {"end": [0, 0, 1_000_001]},
])
def test_invalid_arc_is_rejected_before_any_kernel_call(change):
    with pytest.raises(FeatureError) as caught:
        compile_plan(dict(nodes=[arc(**change)], output="a"))
    assert caught.value.diagnostic["operation"] == "arc_sweep"


def test_minor_and_major_arcs_include_via_without_bleeding_across_end_planes():
    a = Arc.from_node(arc())
    assert a.angle == pytest.approx(math.pi)
    assert a.point(.5) == pytest.approx([0, 10, 0])
    assert a.margin([0, -10, 0]) < 0 < a.margin([0, 10, 0])
    assert a.margin([10, -.1, 0]) < 0 < a.margin([10, .1, 0])
    assert a.margin([0, 10, 1]) == pytest.approx(0)
    lo, hi = a.bounds()
    assert lo == pytest.approx([-11, 0, -1])
    assert hi == pytest.approx([11, 11, 1])
    b = Arc.from_node(arc(end=[0, -10, 0]))
    assert b.angle == pytest.approx(1.5*math.pi)
    assert b.margin([-10, 0, 0]) > 0
    assert b.margin([.1, -10, 0]) < 0
    assert b.margin([-.1, -10, 0]) > 0
    assert b.margin([10, -.1, 0]) < 0


def test_arbitrary_plane_analytic_bounds_contain_disk_and_are_attained():
    node = arc(start=[8, 0, -1], via=[-2, -4, 3], end=[10, -9, 6])
    a = Arc.from_node(node)
    lo, hi = a.bounds()
    samples = []
    for i in range(121):
        p = a.point(i/120)
        unit = [(x-y)/a.bend for x, y in zip(p, a.center)]
        for j in range(60):
            c, s = math.cos(math.tau*j/60), math.sin(math.tau*j/60)
            samples.append([x+a.radius*(u*c+n*s) for x, u, n in zip(p, unit, a.normal)])
    for k in range(3):
        values = [p[k] for p in samples]
        assert -1e-8 <= min(values)-lo[k] < .01
        assert -1e-8 <= hi[k]-max(values) < .01
    plan = dict(nodes=[node], output="a")
    at, _ = Regions(plan).resolve("@a", dict(kind="filled"), "at")
    assert a.margin(at) > .99


def test_via_supports_forward_links_parameter_edits_and_cycles():
    node = arc(via=["@base.center.X", "$height", 0], radius="$r")
    base = dict(id="base", op="box", size=["$width", 2, 1], anchor="center")
    plan = dict(nodes=[node, base], output="a", params=dict(width=20, height=15, r=2))
    assert compile_submission(plan)[-1]["via"] == [0, 15, 0]
    assert impacted(plan, ["width"]) == ["base", "a"]
    assert impacted(plan, ["height"]) == ["a"]
    info = parameter_index(plan["params"], plan)
    assert info["height"].fields == ("a.via[1]",)
    assert info["height"].dimension == "length"
    node["via"][0] = "@a.max.X"
    with pytest.raises(FeatureError, match="cycle"):
        compile_plan(plan)


@pytest.mark.parametrize("side", ["+X", "-X", "+Y", "-Y", "+Z", "-Z"])
@pytest.mark.parametrize("gap", [4, 19])
def test_arch_datum_clearance_flat_caps_and_envelope(side, gap):
    axis = "Y" if side[-1] == "X" else "X"
    plan = arch(side=side, gap=gap, axis=axis)
    nodes = compile_plan(plan)
    boxes = preflight(nodes)
    a = Arch.from_node(nodes[-1])
    k = a.outward
    assert a.origin[k] == (boxes["a"].hi if a.sign == 1 else boxes["a"].lo)[k]
    assert (a.window[k]-a.origin[k])*a.sign == pytest.approx(gap/2)
    assert a.margin(a.window) < 0
    assert a.margin(a.point(0, gap)) == pytest.approx(0)
    assert a.margin(a.point(0, gap+a.radius)) == pytest.approx(a.radius)
    assert a.margin(a.point(a.half, -a.inset-.05)) < 0
    assert a.margin(a.point(-a.half, 0)) > 0
    assert a.rise-a.bend > 0
    assert (boxes["b"].hi[k]-boxes["b"].lo[k]) == pytest.approx(
        (boxes["a"].hi[k]-boxes["a"].lo[k]) + gap + 2*a.radius)
    path = list(a.path())
    assert all(p[-1] == q[0] for p, q in zip(path, path[1:]))
    assert all(a.margin(p) >= -1e-8 for segment in path for p in segment)
    assert Regions(plan).predicts_air(a.window)


@pytest.mark.parametrize("change", [
    {"axis": "Z"}, {"axis": "-X"}, {"side": "north"}, {"side": None}, {"radius": 15}, {"gap": 0},
    {"span": 60}, {"offset": [0, 0, 1]}, {"offset": [23, 0, 0]}, {"input": "missing"}, {"input": "b"},
    {"span": -2}, {"span": "$missing"}, {"inset": 20},
])
def test_bad_mounts_are_preflight_errors(change):
    with pytest.raises(FeatureError):
        compile_plan(arch(**change))


def test_mount_datum_tracks_the_parent_and_span_edits_stay_local():
    plan = arch(span="$pitch", gap="$space", offset=[0, 4, 0])
    plan["params"] = dict(pitch=28, space=11, depth=30)
    plan["nodes"][0]["size"][2] = "$depth"
    first = Arch.from_node(compile_submission(plan)[-1])
    assert first.origin == (0, 39, 20)
    assert impacted(plan, ["depth"]) == ["a", "b"]
    assert impacted(plan, ["pitch"]) == ["b"]
    plan["params"]["depth"] = 57
    assert Arch.from_node(compile_submission(plan)[-1]).origin == (0, 39, 47)
    assert all(v.dimension == "length" for v in parameter_index(plan["params"], plan).values())


@pytest.mark.parametrize("axis,offset,limit", [("X", [6, 0, 0], 48), ("Y", [0, -8, 0], 24)])
def test_span_bound_is_strict_about_the_offset_datum(axis, offset, limit):
    with pytest.raises(FeatureError) as error:
        compile_plan(arch(axis=axis, offset=offset, span=limit))
    info = error.value.diagnostic
    assert (info["conflict"], info["stage"], info["axis"]) == ("span_bounds", "preflight", axis)
    assert info["requested"] == info["limit"] == limit and "trims" not in info
    compile_plan(arch(axis=axis, offset=offset, span=limit - .1))
    with pytest.raises(FeatureError) as outside:
        compile_plan(arch(offset=[0, -20, 0]))
    assert outside.value.diagnostic["path"] == "b.offset"
    assert "limit" not in outside.value.diagnostic


def test_span_feedback_traces_only_planned_material_not_cutters_or_reference_inputs():
    from agent.feature_model import Rejection

    p = arch(input="stock", span=36)
    base, mount = p["nodes"]
    p["nodes"] = [base,
                  dict(id="mask", op="box", origin=[-7, 10, 0], size=[14, 55, 40]),
                  dict(id="trim", op="intersect", left="a", right="mask"),
                  dict(id="small", op="box", origin=[-4, 10, 0], size=[8, 55, 40]),
                  dict(id="tool", op="intersect", left="small", right="mask"),
                  dict(id="stock", op="cut", left="trim", right="tool"), mount]
    with pytest.raises(FeatureError) as error:
        compile_plan(p)
    result = Rejection(error.value, plan=p)
    assert result.diagnostic["limit"] == 14
    assert result.diagnostic["trims"] == [dict(node="trim", source="a", before=60, after=14)]
    assert "a 60 -> trim at most 14" in result and "No geometry measured" in result
    assert "14" in str(result) and "36" in str(result)
