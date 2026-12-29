"""The graph solver changes one signed endpoint, never a component by name."""
from copy import deepcopy
from itertools import product
import math

import pytest

from agent.termination import _literal_exit
from core.coordinates import AXES, PLANE_NORMAL
from core.feature_plan import FeatureError, compile_plan
from core.termination import extend_endpoint


def _plan(**kwargs):
    return dict(nodes=[dict(id="a", op="box", size=[40]*3, origin=[-20]*3),
                       dict(id="b", **kwargs),
                       dict(id="c", op="cut", left="a", right="b")], output="c")


def _range(node, i):
    origin = node["origin"][i]
    if node["op"] == "box":
        return [origin, origin + node["size"][i]]
    if node["op"] == "extrude":
        step = PLANE_NORMAL[node["plane"]][i] * node["distance"]
    else:
        vector = node["direction"] if "direction" in node else AXES[node["axis"]]
        step = vector[i] * node["height"]
    return sorted((origin, origin + step))


def _assert_endpoint(plan, axis):
    initial = deepcopy(plan)
    result, events = extend_endpoint(plan, "b", axis, 3.25)
    i = "XYZ".index(axis[1])
    a, b = (next(n for n in compile_plan(p) if n["id"] == "b") for p in (plan, result))
    bounds = _range(a, i)
    bounds[int(axis[0] == "+")] += math.copysign(3.25, 1 if axis[0] == "+" else -1)
    assert _range(b, i) == pytest.approx(bounds)
    assert 1 <= len(events) <= 2 and all(e["node"] == "b" for e in events)
    assert initial == plan and result["nodes"][::2] == plan["nodes"][::2]
    assert all(x == y for j, (x, y) in enumerate(zip(a["origin"], b["origin"])) if j != i)
    return result, events


@pytest.mark.parametrize("sign,key", product("+-", "XYZ"))
def test_signed_endpoint_across_frames_and_profile_types(sign, key):
    i = "XYZ".index(key)
    axis = sign + key
    for anchor in ("base", "min", "center"):
        _assert_endpoint(_plan(op="box", anchor=anchor, origin=[-1, -2, -3], size=[9, 10, 11]), axis)
    for direct in ("", "-"):
        for anchor in ("base", "center"):
            _assert_endpoint(_plan(op="cylinder", anchor=anchor, axis=direct+key,
                                   origin=[-1, 4, 7], radius=3, height=8), axis)
        end = [-1, 4, 7]
        end[i] += (-12 if direct else 12)
        _assert_endpoint(_plan(op="cylinder", start=[-1, 4, 7], end=end, radius=1.5), axis)
        plane = ("YZ", "XZ", "XY")[i]
        _assert_endpoint(_plan(op="extrude", origin=[2, 1, 0], plane=plane,
                               profile=[[1, 0], [0, 4], [-2, -5]], distance=-6 if direct else 6), axis)


def test_local_drivers_preserve_formulas_and_are_isolated():
    plan = _plan(op="box", size=[8, dict(terms=dict(scale=2), offset=-2), 11],
                 origin=[0, "$place", 4])
    plan["params"] = dict(scale=4, place=-1)
    revised, events = _assert_endpoint(plan, "-Y")
    assert revised["nodes"] == plan["nodes"]
    assert revised["params"] == dict(scale=5.625, place=-4.25)
    assert {a["driver"] for a in events} == {"place", "scale"}
    for node in plan["nodes"][:2]:
        invalid = deepcopy(plan)
        invalid["nodes"][plan["nodes"].index(node)]["size"][0] = "$scale"
        with pytest.raises(FeatureError, match="also drives"):
            extend_endpoint(invalid, "b", "-Y", 1)


def test_single_local_driver_can_move_boundary_and_span_without_rewriting_expressions():
    plan = _plan(op="box", size=[8, "$length", 11], origin=[
        0, dict(terms={"@a.center.Y": 1, "length": -1}, offset=3), 4])
    plan["params"] = dict(length=11)
    revised, events = _assert_endpoint(plan, "-Y")
    assert revised["params"]["length"] == 14.25 and revised["nodes"] == plan["nodes"]
    assert [e["driver"] for e in events] == ["length", "length"]
    plan["nodes"][1]["origin"][1]["terms"]["length"] = -.5
    assert extend_endpoint(plan, "b", "-Y", 3.25) is None


def test_never_choose_arbitrarily_between_independent_drivers():
    plan = _plan(op="box", size=[8, dict(terms={"x": 1, "y": 1}), 11], origin=[0, -7, 4])
    plan["params"] = dict(x=2, y=11)
    assert extend_endpoint(plan, "b", "+Y", 1) is None


def test_reject_incompatible_graphs_and_invalid_gap():
    plan = _plan(op="box", size=[6, 8, 10])
    for gap in (-1, 0, math.inf, math.nan, 1e-8):
        assert extend_endpoint(plan, "b", "+X", gap) is None
    for key, axis in (("a", "+X"), ("c", "-X"), ("b", "-Z"), ("b", "X")):
        assert extend_endpoint(plan, key, axis, 3) is None
    oblique = _plan(op="cylinder", start=[1, 2, 3], end=[2, 2, 9], radius=3)
    assert not extend_endpoint(oblique, "b", "+X", 2)
    other = _plan(op="cylinder", axis="Z", radius=3, height=5)
    assert not extend_endpoint(other, "b", "-X", 1)
    plan["nodes"][-1]["op"] = "union"
    assert not extend_endpoint(plan, "b", "+X", 1)


@pytest.mark.parametrize("request_text", [
    "从 (1,2,3) 沿 +X 方向开口", "从 (1,2,4) 沿 -X 方向开口", "向 -X 方向开口",
    "从(1,2,3)沿-X开口，壁厚 2 mm", "从(1,2,3)沿-X开口。不要扩孔。", "不要从(1,2,3)沿-X开口",
    "从(1,2,3)沿-X开口，另从原点沿+Y开口", "从局部(1,2,3)沿-X开口",
])
def test_no_automatic_repair_authority_from_unmatched_text(request_text):
    probe = dict(kind="opening", axis="-X", at=[1, 2, 3])
    assert _literal_exit("从 (1,2,3) 沿 -X 方向开口", probe)
    assert not _literal_exit(request_text, probe)
