"""Extrusions must resolve and validate before any kernel operation."""

from copy import deepcopy
import math

import pytest

from core.feature_plan import FeatureError, compile_plan, impacted


def _plan(**fields):
    node = {
        "id": "prism", "op": "extrude",
        "profile": [[0, 0], [8, 0], [8, 4], [3, 2], [0, 4]],
        "distance": 6,
    }
    return {"nodes": [{**node, **fields}], "output": "prism", "params": {"w": 8}}


def _reject(plan, code, field):
    with pytest.raises(FeatureError) as error:
        compile_plan(plan)
    assert error.value.diagnostic == {
        "code": code, "node": "prism", "operation": "extrude", "path": f"prism.{field}",
    }


def test_defaults_closure_and_detached_result():
    plan = _plan()
    profile = plan["nodes"][0]["profile"]
    profile.append([0, 0])
    original = deepcopy(plan)
    node, = compile_plan(plan)
    assert node == {
        "id": "prism", "op": "extrude", "profile": profile[:-1],
        "distance": 6, "plane": "XY", "origin": [0, 0, 0],
    }
    node["profile"][0][0] = 100
    node["origin"][1] = 33
    assert plan == original
    assert compile_plan(plan)[0]["origin"] == [0, 0, 0]


@pytest.mark.parametrize("plane", ["XY", "XZ", "YZ"])
@pytest.mark.parametrize("distance", [2.5, -2.5])
def test_world_origin_keeps_profile_local_and_distance_signed(plane, distance):
    profile = [[-4, -2], [-4, 3], [7, 0]]
    node, = compile_plan(_plan(plane=plane, distance=distance, origin=[9, -3, 14], profile=profile))
    assert node["plane"] == plane and node["origin"] == [9, -3, 14]
    assert node["profile"] == profile and node["distance"] == distance


def _parametric_plan():
    plan = _plan(
        plane="XZ",
        profile=[
            [0, 0], ["$w", 0], ["$w", "$h"],
            [{"terms": {"w": 0.5, "spare": 0}}, {"terms": {"h": 1, "notch": -1}}],
            [0, "$h"], [0, 0],
        ],
        origin=[{"terms": {"offset": 2}, "offset": 1}, -2, "$z"],
        distance={"terms": {"depth": -1}, "offset": -2},
    )
    plan["params"].update(h=6, notch=2, z=3, offset=5, depth=2, shift=4, radius=1, spare=42)
    plan["nodes"][:0] = [
        {"id": "part", "op": "cut", "left": "moved", "right": "cutter"},
        {"id": "moved", "op": "translate", "input": "prism", "offset": ["$shift", 0, 0]},
        {"id": "cutter", "op": "cylinder", "radius": "$radius", "height": 6,
         "origin": [17, -3, 5], "axis": "Y"},
    ]
    plan["output"] = "part"
    return plan


def test_expression_dependencies_and_transitive_impact():
    plan = _parametric_plan()
    nodes = {n["id"]: n for n in compile_plan(plan)}
    prism = nodes["prism"]
    assert prism["profile"] == [[0, 0], [8, 0], [8, 6], [4, 4], [0, 6]]
    assert prism["origin"] == [11, -2, 3] and prism["distance"] == -4
    for key in ("w", "h", "notch", "offset", "z", "depth"):
        assert impacted(plan, key) == ["prism", "moved", "part"]
    assert impacted(plan, ["shift"]) == ["moved", "part"]
    assert impacted(plan, ["radius"]) == ["cutter", "part"]
    assert impacted(plan, ["w", "radius", "depth"]) == list(nodes)
    assert impacted(plan, "spare") == []


def test_direct_parameter_distance_recompiles_with_the_new_sign():
    plan = _plan(distance="$w")
    assert compile_plan(plan)[0]["distance"] == 8
    plan["params"]["w"] = -3
    assert impacted(plan, ["w"]) == ["prism"]
    assert compile_plan(plan)[0]["distance"] == -3


@pytest.mark.parametrize("name,value,code,path", [
    ("w", 0, "invalid_profile", "profile"),
    ("notch", 6, "invalid_profile", "profile"),
    ("depth", -2, "invalid_value", "distance"),
])
def test_parameter_edit_revalidates_resolved_geometry(name, value, code, path):
    plan = _parametric_plan()
    compile_plan(plan)
    plan["params"][name] = value
    _reject(plan, code, path)
    with pytest.raises(FeatureError) as error:
        impacted(plan, name)
    assert error.value.diagnostic["code"] == code


@pytest.mark.parametrize("profile", [
    None, {}, "triangle", [], [[0, 0], [1, 0]], [[0, 0], [1, 0], [0, 0]],
    [[0, 0], [1, 1], [2, 2]],
    [[0, 0], [2, 0], [2, 0], [2, 1], [0, 1]],
    [[0, 0], [4, 3], [0, 3], [3, 0]],
    [[0, 0], [4, 0], [4, 4], [2, 0], [0, 4]],
    [[0, 0], [4, 0], [1, 0], [1, 1], [0, 1]],
])
def test_invalid_polygon_diagnostics(profile):
    _reject(_plan(profile=profile), "invalid_profile", "profile")


@pytest.mark.parametrize("point", [None, "xy", {"x": 1, "y": 2}, [1], [1, 2, 3]])
def test_malformed_vertex_identifies_its_index(point):
    _reject(_plan(profile=[[0, 0], [2, 0], point]), "invalid_profile", "profile[2]")


@pytest.mark.parametrize("coordinate,code", [
    ("$absent", "missing_parameter"), (False, "invalid_value"), ("3", "invalid_value"),
    (None, "invalid_value"), ("w/2", "invalid_value"), (math.inf, "invalid_value"),
    (math.nan, "invalid_value"), ({"terms": {"w": 1e308}}, "invalid_value"),
])
def test_coordinate_error_keeps_both_indices(coordinate, code):
    _reject(_plan(profile=[[0, 0], [2, coordinate], [0, 1]]), code, "profile[1][1]")


@pytest.mark.parametrize("plane", ["ZX", "-XY", "X", "xy", 1, None, [], {}])
def test_invalid_plane(plane):
    _reject(_plan(plane=plane), "invalid_value", "plane")


@pytest.mark.parametrize("distance", [0, -0.0, math.nan, -math.inf, None, True, "4", [1]])
def test_invalid_distance(distance):
    _reject(_plan(distance=distance), "invalid_value", "distance")


@pytest.mark.parametrize("field,code", [("profile", "invalid_profile"), ("distance", "invalid_value")])
def test_required_extrusion_fields(field, code):
    plan = _plan()
    del plan["nodes"][0][field]
    _reject(plan, code, field)


@pytest.mark.parametrize("fields,code,path", [
    ({"distance": "$missing"}, "missing_parameter", "distance"),
    ({"origin": [1, 2]}, "invalid_value", "origin"),
    ({"origin": [1, None, 3]}, "invalid_value", "origin[1]"),
    ({"origin": [1, 2, "$missing"]}, "missing_parameter", "origin[2]"),
    ({"axis": "Z"}, "unknown_field", "axis"),
    ({"height": 6}, "unknown_field", "height"),
])
def test_unsupported_fields_and_unknown_parameters(fields, code, path):
    _reject(_plan(**fields), code, path)


def test_vertex_limit_after_optional_closure():
    def ring(count):
        return [[math.cos(math.tau * i / count), math.sin(math.tau * i / count)]
                for i in range(count)]

    points = ring(128)
    node, = compile_plan(_plan(profile=points + [points[0]]))
    assert node["profile"] == points
    _reject(_plan(profile=ring(129)), "invalid_profile", "profile")
