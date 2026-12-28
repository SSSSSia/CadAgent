"""Pattern parameter semantics and rejection paths without a FreeCAD process."""
from copy import deepcopy
import math
import sys
from types import SimpleNamespace

import pytest

from agent import feature_model
from core.feature_plan import FeatureError, compile_plan, impacted


def _plan(op="linear_pattern", **options):
    node = {"id": "copies", "op": op, "input": "seed", "count": 3}
    if op == "linear_pattern":
        node["step"] = [-6, 0, 2]
    else:
        node["origin"] = [0, -5, 2]
    node.update(options)
    return {
        "nodes": [
            node,
            {"id": "seed", "op": "box", "size": [2, 3, 4], "origin": [10, 0, 0]},
        ],
        "output": "copies",
    }


def _reject(plan, code, path):
    with pytest.raises(FeatureError) as exc:
        compile_plan(plan)
    assert exc.value.diagnostic == {
        "code": code, "path": f"copies.{path}", "node": "copies", "operation": plan["nodes"][0]["op"],
    }


@pytest.mark.parametrize("op", ["linear_pattern", "polar_pattern"])
@pytest.mark.parametrize("count", [2, 3.0, 64])
def test_counts_include_the_seed_and_compile_as_integers(op, count):
    plan = _plan(op, count=count)
    saved = deepcopy(plan)
    seed, copies = compile_plan(plan)
    assert seed["id"] == copies["input"] == "seed"
    assert copies["count"] == count and type(copies["count"]) is int
    if op == "polar_pattern":
        assert copies["axis"] == "Z" and copies["angle"] == 360
        assert copies["origin"] == [0, -5, 2]
        copies["origin"][0] = 9
    else:
        assert copies["step"] == [-6, 0, 2]
        copies["step"][0] = 9
    assert saved == plan


@pytest.mark.parametrize("axis", ["X", "Y", "Z", "-X", "-Y", "-Z"])
@pytest.mark.parametrize("angle", [-360, -120, 90, 360])
def test_polar_preserves_signed_axes_and_sweeps(axis, angle):
    _, copies = compile_plan(_plan("polar_pattern", axis=axis, angle=angle))
    assert (copies["axis"], copies["angle"]) == (axis, angle)


def test_transitive_impact_through_a_moved_pattern_and_a_cut():
    plan = _plan(
        "polar_pattern", count={"terms": {"pairs": 2}}, angle="$sweep",
        origin=["$pivot", {"terms": {"pivot": -1, "unused": 0}, "offset": -2}, 0],
    )
    plan["params"] = {"pairs": 3, "sweep": -150, "pivot": 4, "width": 1,
                      "unused": 9, "dz": 2, "stock": 40}
    plan["nodes"][1]["size"][0] = "$width"
    plan["nodes"] += [
        {"id": "base", "op": "box", "size": ["$stock", 40, 5]},
        {"id": "shifted", "op": "translate", "input": "copies", "offset": [0, 0, "$dz"]},
        {"id": "out", "op": "cut", "left": "base", "right": "shifted"},
    ]
    plan["output"] = "out"
    nodes = {node["id"]: node for node in compile_plan(plan)}
    assert nodes["copies"]["origin"] == [4, -6, 0]
    assert nodes["copies"]["count"] == 6 and nodes["copies"]["angle"] == -150
    for parameter in ("pairs", "sweep", "pivot"):
        assert impacted(plan, parameter) == ["copies", "shifted", "out"]
    assert impacted(plan, "width") == ["seed", "copies", "shifted", "out"]
    assert impacted(plan, "dz") == ["shifted", "out"]
    assert impacted(plan, "stock") == ["base", "out"]
    assert impacted(plan, "unused") == []
    plan["params"]["pairs"] = 1.75
    with pytest.raises(FeatureError) as exc:
        impacted(plan, "pairs")
    assert exc.value.diagnostic["path"] == "copies.count"


def test_zero_step_after_parameter_resolution_is_rejected():
    plan = _plan(count="$n", step=[{"terms": {"pitch": 2}, "offset": -8}, 0, 0])
    plan["params"] = {"pitch": 7, "n": 4}
    assert compile_plan(plan)[1]["step"] == [6, 0, 0]
    assert impacted(plan, ["n", "pitch"]) == ["copies"]
    plan["params"]["pitch"] = 4
    _reject(plan, "invalid_value", "step")


@pytest.mark.parametrize("count", [None, -1, 0, 1, 1.5, 2.2, True, False, "3", math.inf, math.nan])
def test_reject_invalid_count(count):
    _reject(_plan(count=count), "invalid_value", "count")


@pytest.mark.parametrize("op", ["linear_pattern", "polar_pattern"])
def test_instance_limit_and_seed_reference(op):
    _reject(_plan(op, count=65), "limit", "count")
    _reject(_plan(op, input="absent"), "missing_node", "input")
    _reject(_plan(op, count="$count"), "missing_parameter", "count")
    with pytest.raises(FeatureError) as exc:
        compile_plan(_plan(op, input="copies"))
    assert exc.value.diagnostic["code"] == "cycle"


@pytest.mark.parametrize("step", [[0, 0, 0], [1, 0], [1, 0, 0, 0], None, [1e308, 0, 0]])
def test_invalid_linear_step(step):
    _reject(_plan(step=step), "invalid_value", "step")


@pytest.mark.parametrize("fields,code,path", [
    ({"axis": "U"}, "invalid_value", "axis"), ({"axis": []}, "invalid_value", "axis"),
    ({"angle": 0}, "invalid_value", "angle"), ({"angle": 360.01}, "invalid_value", "angle"),
    ({"angle": -361}, "invalid_value", "angle"), ({"angle": True}, "invalid_value", "angle"),
    ({"origin": [1, 2]}, "invalid_value", "origin"),
    ({"origin": [1, "$missing", 2]}, "missing_parameter", "origin[1]"),
    ({"step": [1, 2, 3]}, "unknown_field", "step"),
])
def test_invalid_polar_fields(fields, code, path):
    _reject(_plan("polar_pattern", **fields), code, path)


def test_required_pattern_fields():
    for op, vector in (("linear_pattern", "step"), ("polar_pattern", "origin")):
        for field in ("count", "input", vector):
            plan = _plan(op)
            del plan["nodes"][0][field]
            _reject(plan, "invalid_value", field)
    _reject(_plan(step=[0, False, 2]), "invalid_value", "step[1]")
    _reject(_plan(step=["$unknown", 1, 1]), "missing_parameter", "step[0]")


@pytest.mark.parametrize("move", [False, True])
def test_nested_patterns_rejected_even_through_a_translation(move):
    plan = _plan("polar_pattern", input="shift" if move else "array")
    plan["nodes"].append(dict(_plan()["nodes"][0], id="array"))
    if move:
        plan["nodes"].append({"id": "shift", "op": "translate", "input": "array", "offset": [7, 0, 0]})
    _reject(plan, "invalid_solid", "input")


def test_total_instance_limit_is_checked_before_kernel_work():
    plan = _plan(count=64)
    for i in range(1, 5):
        branch, result = f"row{i}", f"sum{i}"
        plan["nodes"].append(dict(plan["nodes"][0], id=branch, step=[6, i, 0]))
        plan["nodes"].append(dict(id=result, op="union", left=plan["output"], right=branch))
        plan["output"] = result
    with pytest.raises(FeatureError) as exc:
        compile_plan(plan)
    assert exc.value.diagnostic["code"] == "limit"
    assert exc.value.diagnostic["path"] == "row4.count"


def test_cached_portion_still_counts_toward_the_full_rebuild_budget():
    plan = _plan(count=64)
    plan["nodes"].append({"id": "stock", "op": "box", "size": [400, 400, 4]})
    previous = "stock"
    for i in range(5):
        row, result = f"row{i}", f"cut{i}"
        plan["nodes"].extend([
            dict(id=row, op="translate", input="copies", offset=[0, i * 10, 0]),
            dict(id=result, op="cut", left=previous, right=row),
        ])
        previous = result
    plan["output"] = previous
    cached = SimpleNamespace(shapes={f"row{i}": SimpleNamespace(Solids=[object()] * 64)
                                     for i in range(5)})
    with pytest.raises(FeatureError) as error:
        feature_model._build(plan, cached, {"cut4"})
    assert error.value.diagnostic == dict(code="limit", path="cut4.right", node="cut4", operation="cut")


class _Seed:
    ShapeType = "Solid"
    Solids = [object()]
    Faces = [object()] * 6
    location = None

    def getTolerance(self, mode):
        return 1e-7

    def copy(self):
        return _Seed()

    def translate(self, vector):
        self.location = vector

    def rotate(self, origin, axis, angle):
        self.location = (origin, axis, angle)

    def distToShape(self, other):
        return (10.0, [], [])


@pytest.fixture
def seed(monkeypatch):
    monkeypatch.setitem(sys.modules, "FreeCAD", SimpleNamespace(Vector=lambda *xyz: xyz))
    monkeypatch.setitem(sys.modules, "Part", SimpleNamespace(makeCompound=list))
    return _Seed()


@pytest.mark.parametrize("angle,angles", [
    (360, [90, 180, 270]), (-360, [-90, -180, -270]),
    (180, [60, 120, 180]), (-120, [-40, -80, -120]),
])
def test_rotation_uses_original_seed_and_correct_endpoint_policy(seed, angle, angles):
    _, node = compile_plan(_plan("polar_pattern", count=4, axis="-X", angle=angle))
    copies = feature_model._evaluate(node, {"seed": seed})
    assert seed.location is None and copies[0] is not seed and copies[0].location is None
    assert [s.location for s in copies[1:]] == [((0, -5, 2), (-1, 0, 0), a) for a in angles]


def test_linear_step_is_per_instance_and_does_not_move_original(seed):
    _, node = compile_plan(_plan(count=4, step=[-3.5, 8, -2]))
    copies = feature_model._evaluate(node, {"seed": seed})
    assert seed.location is None
    assert [s.location for s in copies] == [None, (-3.5, 8, -2), (-7, 16, -4), (-10.5, 24, -6)]


def test_limit_before_making_many_complex_copies(seed):
    seed.Faces = [None] * 33
    _, node = compile_plan(_plan(count=64))
    with pytest.raises(FeatureError) as exc:
        feature_model._evaluate(node, {"seed": seed})
    assert exc.value.diagnostic["code"] == "limit"


def test_cut_rejects_an_empty_later_instance_even_when_total_volume_decreased():
    class Stock:
        ShapeType = "Solid"
        Solids = [object()]
        Faces = []

        def __init__(self, volume):
            self.Volume = volume

        def isNull(self):
            return False

        def cut(self, tool):
            return Stock(self.Volume - tool)

    node = dict(id="holes", left="stock", right="tools")
    assert feature_model._cut(node, Stock(100), SimpleNamespace(Solids=[3, 4, 5])).Volume == 88
    with pytest.raises(FeatureError) as exc:
        feature_model._cut(node, Stock(100), SimpleNamespace(Solids=[3, 0, 5]))
    assert exc.value.diagnostic["code"] == "empty_cut"
    assert "instance 2" in str(exc.value)
