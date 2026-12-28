"""Validate revolution plans and the arguments delivered to the CAD kernel."""

from copy import deepcopy
import math
import sys
from types import SimpleNamespace

import pytest

from agent import feature_model
from core.feature_plan import FeatureError, compile_plan, impacted


def _plan(**fields):
    node = {
        "id": "turned", "op": "revolve", "axis": "V",
        "profile": [[0, 0], [5, 0], [5, 3], [3, 3], [3, 7], [0, 7], [0, 0]],
    }
    return {"nodes": [{**node, **fields}], "output": "turned"}


def _reject(plan, code, field):
    with pytest.raises(FeatureError) as exc:
        compile_plan(plan)
    assert exc.value.diagnostic == {
        "node": "turned", "operation": "revolve", "code": code, "path": f"turned.{field}",
    }


def test_defaults_detachment_and_concave_profile_touching_the_axis():
    plan = _plan()
    original = deepcopy(plan)
    node, = compile_plan(plan)
    assert node == {
        "id": "turned", "op": "revolve", "axis": "V", "plane": "XY",
        "origin": [0, 0, 0], "angle": 360, "profile": plan["nodes"][0]["profile"][:-1],
    }
    node["profile"][1][0] = 100
    assert plan == original


@pytest.mark.parametrize("axis,points", [
    ("U", [[-3, 0], [2, 0], [2, 4], [-3, 4]]),
    ("V", [[0, -3], [0, 2], [4, 2], [4, -3]]),
    ("U", [[-3, -1], [2, -1], [2, -4], [-3, -4]]),
    ("V", [[-1, -3], [-1, 2], [-4, 2], [-4, -3]]),
])
def test_only_the_perpendicular_coordinate_is_restricted(axis, points):
    node, = compile_plan(_plan(axis=axis, profile=points, angle=-360))
    assert node["profile"] == points and node["angle"] == -360


@pytest.mark.parametrize("axis", ["U", "V"])
def test_axis_crossing_is_checked_locally_before_world_placement(axis):
    plan = _plan(axis=axis, plane="YZ", origin=[8, 9, 10],
                 profile=[[-2, -1], [3, -1], [3, 4], [-2, 4]])
    _reject(plan, "invalid_profile", "profile")


@pytest.mark.parametrize("angle", [0, -0.0, 360.01, -360.01, 720, math.inf, math.nan, True, "90", None])
def test_invalid_sweep_angles(angle):
    _reject(_plan(angle=angle), "invalid_value", "angle")


def test_revolution_axis_is_required():
    plan = _plan()
    del plan["nodes"][0]["axis"]
    _reject(plan, "invalid_value", "axis")


@pytest.mark.parametrize("fields,code,path", [
    ({"axis": "X"}, "invalid_value", "axis"),
    ({"axis": "-U"}, "invalid_value", "axis"),
    ({"axis": []}, "invalid_value", "axis"),
    ({"plane": "ZX"}, "invalid_value", "plane"),
    ({"angle": "$missing"}, "missing_parameter", "angle"),
    ({"distance": 4}, "unknown_field", "distance"),
    ({"origin": [1, 2]}, "invalid_value", "origin"),
    ({"origin": [0, 0, True]}, "invalid_value", "origin[2]"),
    ({"profile": None}, "invalid_profile", "profile"),
    ({"profile": [[1, 1], [1, 2, 3], [2, 3]]}, "invalid_profile", "profile[1]"),
    ({"profile": [[1, 1], [2, 2], [3, 3]]}, "invalid_profile", "profile"),
    ({"profile": [[1, 0], [4, 3], [2, 3], [4, 0]]}, "invalid_profile", "profile"),
    ({"profile": [[1, 0], ["$r", 4], [3, 0]]}, "missing_parameter", "profile[1][0]"),
    ({"profile": [[1, 0], [3, math.inf], [3, 0]]}, "invalid_value", "profile[1][1]"),
])
def test_invalid_feature_diagnostics(fields, code, path):
    _reject(_plan(**fields), code, path)


def test_profile_origin_and_angle_dependencies_propagate_and_revalidate():
    plan = _plan(
        profile=[["$inner", 0], ["$outer", 0], ["$outer", "$length"], ["$inner", "$length"]],
        angle={"terms": {"sweep": -2, "unused": 0}, "offset": 15},
        origin=[1, {"terms": {"pivot": 0.5}}, -2],
    )
    plan["params"] = dict(inner=1, outer=5, length=8, sweep=60, pivot=4, shift=7, unused=100)
    plan["nodes"].insert(0, {"id": "moved", "op": "translate", "input": "turned",
                             "offset": ["$shift", 0, 0]})
    plan["output"] = "moved"
    turned, moved = compile_plan(plan)
    assert turned["angle"] == -105 and turned["origin"] == [1, 2, -2]
    assert turned["profile"] == [[1, 0], [5, 0], [5, 8], [1, 8]]
    assert moved["offset"] == [7, 0, 0]
    for key in ("inner", "outer", "length", "sweep", "pivot"):
        assert impacted(plan, key) == ["turned", "moved"]
    assert impacted(plan, "unused") == []
    assert impacted(plan, "shift") == ["moved"]
    for key, value, code in (("sweep", 7.5, "invalid_value"), ("sweep", 200, "invalid_value"),
                             ("inner", -1, "invalid_profile"), ("length", 0, "invalid_profile")):
        edited = deepcopy(plan)
        edited["params"][key] = value
        with pytest.raises(FeatureError) as error:
            impacted(edited, key)
        assert error.value.diagnostic["code"] == code


class _Vector(tuple):
    def __new__(cls, x, y, z):
        return super().__new__(cls, (x, y, z))

    def __add__(self, other):
        return _Vector(*(a + b for a, b in zip(self, other)))


@pytest.mark.parametrize("plane,u,v", [
    ("XY", (1, 0, 0), (0, 1, 0)),
    ("XZ", (1, 0, 0), (0, 0, 1)),
    ("YZ", (0, 1, 0), (0, 0, 1)),
])
@pytest.mark.parametrize("axis", ["U", "V"])
@pytest.mark.parametrize("sweep", [-360, -60, 90, 360])
def test_kernel_face_and_signed_world_axis(monkeypatch, plane, u, v, axis, sweep):
    class Face:
        def __init__(self, points):
            self.points = points

        def revolve(self, origin, direction, angle):
            return self.points, origin, direction, angle

    monkeypatch.setitem(sys.modules, "FreeCAD", SimpleNamespace(Vector=_Vector))
    monkeypatch.setitem(sys.modules, "Part", SimpleNamespace(Face=Face, makePolygon=list))
    origin = (7, -3, 11)
    plan = _plan(axis=axis, plane=plane, origin=list(origin), angle="$sweep")
    plan["params"] = {"sweep": sweep}
    node, = compile_plan(plan)
    points, pivot, direction, angle = feature_model._evaluate(node, {})
    assert pivot == origin and angle == abs(sweep)
    local_axis = u if axis == "U" else v
    assert direction == tuple(k if sweep > 0 else -k for k in local_axis)
    expected = [
        tuple(o + x * a + y * b for o, a, b in zip(origin, u, v))
        for x, y in plan["nodes"][0]["profile"]
    ]
    assert points == expected


def test_invalid_kernel_result_retains_node_diagnostics(monkeypatch):
    invalid = SimpleNamespace(isNull=lambda: False, ShapeType="Solid",
                              Solids=[object()], isValid=lambda: False)
    monkeypatch.setattr(feature_model, "_evaluate", lambda *_: invalid)
    with pytest.raises(FeatureError) as exc:
        feature_model._build(_plan())
    assert exc.value.diagnostic == {
        "code": "invalid_solid", "node": "turned", "operation": "revolve", "path": "turned",
    }
