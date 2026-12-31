"""Bounds are one-sided rejection evidence. Only the kernel establishes a pass."""
from itertools import product
import math

import pytest

from agent import feature_model
from core.feature_plan import FeatureError, compile_plan
from core.plan_preflight import preflight


def check(*items, targets=()):
    return preflight(compile_plan(dict(nodes=list(items), output=items[-1]["id"])), targets)[items[-1]["id"]]


def primitive(op, **kwargs):
    return dict(id="a", op=op, **kwargs)


def test_mismatched_parameterized_span_never_touches_the_kernel(monkeypatch):
    monkeypatch.setattr(feature_model, "_evaluate", lambda *args: pytest.fail("kernel reached"))
    plan = dict(params={"u": 9}, nodes=[primitive("cylinder", axis="-Y", height="$u", radius=2,
                                                anchor="center", origin=[8, -3, 2])], output="a")
    with pytest.raises(FeatureError) as err:
        feature_model._build(plan, submitted=True, requirements=[
            dict(kind="face_span", point=[8, -3, 2], distance=-9, axis="Y", circular=True)])
    assert err.value.diagnostic == dict(code="target_mismatch", path="a", operation="cylinder",
                                        node="a", stage="preflight", conflict="bounds")
    assert "Y max" in str(err.value)


@pytest.mark.parametrize("kind, value", [("max", 3), ("min", -6), ("extent", 3), ("center", 2)])
def test_target_mismatch_rejects_proven_extrema(kind, value):
    box = primitive("box", size=[8, 5, 2], anchor="center")
    with pytest.raises(FeatureError, match="Expected X"):
        check(box, targets=[dict(kind=kind, axis="X", value=value)])
    check(box, targets=[dict(kind="max", axis="X", value=4.00009), dict(kind="unknown")])


def test_tilted_cylinder_projection_and_workplane_signs():
    box = check(primitive("cylinder", start=[2, 9, 0], end=[5, 13, 0], radius=5))
    assert box.lo == pytest.approx([-2, 6, -5])
    assert box.hi == pytest.approx([9, 16, 5])
    box = check(primitive("extrude", plane="XZ", distance=-4, origin=[2, 3, 5],
                          profile=[[-4, 0], [5, 0], [6, 9]]))
    assert box.lo == (-2, 3, 5) and box.hi == (8, 7, 14)


@pytest.mark.parametrize("axis,angle", tuple(product(["U", "V"], [60, -90, -170, 255, 360])))
def test_swept_bounds_contain_every_angle(axis, angle):
    profile = [[2, 3], [5, 3], [5, 6], [2, 6]]
    box = check(primitive("revolve", axis=axis, angle=angle, profile=profile))
    for j in range(101):
        t = math.radians(angle*j/100)
        for u, v in profile:
            p = (u, v*math.cos(t), v*math.sin(t)) if axis == "U" else (u*math.cos(t), v, -u*math.sin(t))
            assert all(a - 1e-8 <= x <= b + 1e-8 for a, x, b in zip(box.lo, p, box.hi))


@pytest.mark.parametrize("op,code", [("cut", "empty_cut"), ("intersect", "invalid_solid"),
                                     ("union", "target_mismatch")])
def test_boolean_constraints_and_disconnected_multi_solid_union(op, code):
    items = [primitive("box", size=[4, 6, 7]),
             dict(id="b", op="translate", input="a", offset=[2, -9, 0]),
             dict(id="out", op=op, left="a", right="b")]
    with pytest.raises(FeatureError) as err:
        check(*items, targets=[dict(kind="solid_count", value=1)])
    assert err.value.diagnostic["code"] == code
    assert err.value.diagnostic["node"] == "out"
    if op == "union":
        assert check(*items).lo == (0, -9, 0)
    # Contact and nearly touching operands must still reach the kernel.
    items[1]["offset"] = [2, -6, 0]
    check(*items, targets=[dict(kind="solid_count", value=1)])


def test_reduction_never_assumes_the_stock_envelope_is_still_tight():
    items = [primitive("box", size=[10, 2, 8]),
             dict(id="b", op="box", origin=[5, -1, -1], size=[8, 4, 10]),
             dict(id="out", op="cut", left="a", right="b")]
    assert not check(*items, targets=[dict(kind="extent", axis="X", value=5)]).tight[0]
    with pytest.raises(FeatureError):
        check(*items, targets=[dict(kind="extent", axis="X", value=11)])


def test_transformed_cutters_checked_individually_and_attachment_deferred():
    nodes = [primitive("box", size=[20, 10, 6], anchor="center"),
             dict(id="seed", op="cylinder", origin=[-7, 0, -5], radius=1, height=10),
             dict(id="copies", op="linear_pattern", input="seed", count=3, step=[8, 0, 0]),
             dict(id="moved", op="translate", input="copies", offset=[3, 0, 0]),
             dict(id="final", op="cut", left="a", right="moved")]
    with pytest.raises(FeatureError, match="instance 3 of 3"):
        check(*nodes)
    nodes[3].update(op="attach", reference=dict(node="a", kind="plane", direction="Z"))
    assert not any(check(*nodes).tight)


def test_polar_envelope_is_conservative_for_non_rectangular_seeds():
    nodes = [primitive("cylinder", origin=[4, 1, -2], radius=1, height=5),
             dict(id="p", op="polar_pattern", input="a", count=4, angle=-135, origin=[0, 0, 0], axis="-Z")]
    bounds = check(*nodes)
    assert bounds.tight == (False, False, True)
    for i in range(4):
        a = math.radians(i*45)
        assert bounds.members[i].midpoint(0) == pytest.approx(4*math.cos(a) - math.sin(a))


@pytest.mark.parametrize("axis", ["X", "Y", "Z", "-X", "-Y", "-Z"])
def test_constant_section_requires_the_actual_drilling_span(axis):
    items = [primitive("box", size=[14, 14, 14], anchor="center"),
             dict(id="b", op="cylinder", radius=2, height=11, axis=axis, anchor="center"),
             dict(id="out", op="cut", left="a", right="b")]
    with pytest.raises(FeatureError, match="overlap is 11"):
        check(*items, targets=[dict(kind="bore_group", through=True)])
    items[1]["height"] = 18
    check(*items, targets=[dict(kind="bore_group", through=True)])
    with pytest.raises(FeatureError, match="overlap is 14"):
        check(*items, targets=[dict(kind="bore_group", through=False)])


def test_one_axial_footprint_does_not_generalize_to_a_step_or_edge():
    tool = dict(id="tool", op="cylinder", radius=2, start=[0, 0, -2], end=[0, 0, 9])
    cut = dict(id="part", op="cut", left="a", right="tool")
    req = [dict(kind="bore_group", through=True)]
    stock = primitive("cylinder", height=12, radius=7)
    with pytest.raises(FeatureError, match="overlap is 9"):
        check(stock, tool, cut, targets=req)
    check(dict(stock, origin=[6, 0, 0]), tool, cut, targets=req)
    check(primitive("box", size=[12, 12, 8], anchor="base"),
          dict(id="ledge", op="box", size=[2, 2, 10], origin=[3, -1, 8]),
          dict(id="step", op="union", left="a", right="ledge"), tool,
          dict(cut, left="step"), targets=req)


def test_unsupported_reference_never_raises_a_false_dimension_conflict():
    assert check(primitive("box", size=[1, 2, 3]),
                 dict(id="b", op="attach", input="a", reference=dict(node="a", kind="plane")),
                 targets=[dict(kind="center", axis="Z", value=-30)]) is None
