"""Placement and diagnostic contracts shared by the UI, kernel and tool API."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from agent.feature_model import Rejection
from agent.loop import _error_signature
from agent.tool_defs import TOOL_DEFINITIONS
from core.coordinates import AXES, PLANE_NORMAL, rotate_vec, to_local
from core.feature_plan import FeatureError, compile_plan, impacted


def model(**node):
    return {"nodes": [{"id": "body", "op": "cylinder", "radius": 3, **node}], "output": "body"}


def test_pure_coordinate_import_does_not_load_provider_settings():
    root = Path(__file__).resolve().parents[1]
    subprocess.run([sys.executable, "-I", "-B", "-c",
                    f"import sys; sys.path.insert(0, {str(root)!r}); "
                    "from core import coordinates, feature_plan; assert 'core.config' not in sys.modules"],
                   check=True)


@pytest.mark.parametrize("plane,normal", [("XY", (0, 0, 1)), ("XZ", (0, -1, 0)), ("YZ", (1, 0, 0))])
def test_frame_roundtrip(plane, normal):
    assert PLANE_NORMAL[plane] == normal
    assert rotate_vec(0, 0, 1, plane) == normal
    pt, origin = (-13, 6, 2.75), (12, -5.5, 1)
    world = [a+b for a, b in zip(rotate_vec(*pt, plane), origin)]
    assert to_local(*world, plane, origin) == pt


@pytest.mark.parametrize("anchor,minimum", [
    ("min", [-4, 6, 2]), ("base", [-9, -1, 2]), ("center", [-9, -1, -1]),
])
def test_anchor_resolves_to_corner(anchor, minimum):
    p = {"nodes": [dict(id="a", op="box", origin=[-4, 6, 2], anchor=anchor, size=[10, 14, 6])],
         "output": "a"}
    assert compile_plan(p)[0]["origin"] == minimum


@pytest.mark.parametrize("axis", list(AXES))
def test_equivalent_signed_placement(axis):
    center = [-1, 9, 4]
    sign = -1 if axis.startswith("-") else 1
    index = "XYZ".index(axis[-1])
    start, end = center.copy(), center.copy()
    start[index] -= sign * 16
    end[index] += sign * 16
    [from_center] = compile_plan(model(height=32, origin=center, anchor="center", axis=axis))
    [from_base] = compile_plan(model(height=32, origin=start, axis=axis))
    [two_points] = compile_plan(model(start=start, end=end))
    assert from_base == from_center
    assert from_center["origin"] == two_points["origin"] == start
    assert tuple(two_points["direction"]) == AXES[axis]
    assert two_points["height"] == 32


def test_endpoint_parameters_and_oblique_span():
    p = model(start=[1, 2, "$z"], end=[4, 6, "$z"])
    p["params"] = {"z": -8}
    assert impacted(p, {"z"}) == ["body"]
    [node] = compile_plan(p)
    assert node["direction"] == pytest.approx([.6, .8, 0])
    assert node["height"] == 5


@pytest.mark.parametrize("patch,code,path", [
    (dict(start=[0]*3, end=[0]*3), "invalid_value", "body.end"),
    (dict(start=[1]*3, end=[0]*3, height=3), "invalid_value", "body.start"),
    (dict(start=[1]*3), "invalid_value", "body.end"),
    (dict(height=9, axis="XZ"), "invalid_value", "body.axis"),
    (dict(height=9, anchor=[]), "invalid_value", "body.anchor"),
    (dict(height=9, origin=[0, "$a", 1]), "missing_parameter", "body.origin[1]"),
    (dict(height=9, formula="ignored"), "unknown_field", "body.formula"),
    (dict(height=1.6e308, axis="X", origin=[-1.7e308, 0, 0], anchor="center"), "invalid_value", "body.origin"),
    (dict(start=[-1.7e308, 0, 0], end=[1.7e308, 0, 0]), "invalid_value", "body.end"),
])
def test_no_silent_conflicting_or_invalid_input(patch, code, path):
    with pytest.raises(FeatureError) as caught:
        compile_plan(model(**patch))
    result = Rejection(caught.value)
    assert result.startswith("ERROR:") and path in result
    assert result.diagnostic == dict(code=code, path=path, operation="cylinder", node="body")


def test_distinct_node_or_index_diagnostics_are_not_retries():
    signatures = []
    for i in range(3):
        origin = [0, 0, 0]
        origin[i] = "$missing"
        with pytest.raises(FeatureError) as caught:
            compile_plan(model(height=2, origin=origin))
        result = Rejection(caught.value)
        signatures.append(_error_signature(result))
    assert len(set(signatures)) == 3


def test_schema_has_explicit_exclusive_endpoint_form_and_signed_axes():
    fn = next(t["function"] for t in TOOL_DEFINITIONS if t["function"]["name"] == "apply_features")
    forms = fn["parameters"]["properties"]["plan"]["properties"]["nodes"]["items"]["anyOf"]
    endpoint = next(s for s in forms if "end" in s["properties"])
    assert set(endpoint["required"]) == {"id", "op", "radius", "start", "end"}
    assert not {"origin", "height", "anchor", "axis"} & endpoint["properties"].keys()
    axial = next(s for s in forms if "axis" in s["properties"])
    assert set(axial["properties"]["axis"]["enum"]) == set(AXES)
    assert json.loads(json.dumps(forms)) == forms
