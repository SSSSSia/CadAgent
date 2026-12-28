"""Pure tests for local edit validation and failures of the B-rep kernel."""
import json
import math
from types import SimpleNamespace

import pytest

from core.feature_plan import FeatureError
from core.local_changes import compare_changes, infer_regions, validate_regions


BOX = {"min": [-2, 0, 3], "max": [1, 4, 9]}


@pytest.mark.parametrize("regions", [
    [], BOX, [BOX] * 65, [None], [{**BOX, "extra": 1}], [{"min": BOX["min"]}],
    [{**BOX, "min": [-1, 0]}], [{**BOX, "min": (-1, 0, 3)}],
    [{**BOX, "max": [1, 0, 9]}], [{**BOX, "max": [1, 4, 2]}],
    *[[{**BOX, "max": [1, v, 9]}] for v in (True, "2", None, math.nan, math.inf, 10**500)],
    [{"min": [-1e308, 0, 0], "max": [1e308, 1, 1]}],
])
def test_invalid_region_rejected_before_any_geometry_access(regions):
    with pytest.raises(FeatureError) as info:
        compare_changes(None, None, regions)
    assert info.value.diagnostic["code"] == "invalid_regions"
    assert info.value.diagnostic["path"].startswith("regions")


def test_signed_coordinates_and_overlapping_boxes_allowed():
    validate_regions([BOX] * 64)


def _solid(volume=1.0):
    return SimpleNamespace(
        ShapeType="Solid", isNull=lambda: False, isValid=lambda: True,
        Volume=volume, Solids=[SimpleNamespace(Volume=volume)], check=lambda strict: None,
    )


def _empty():
    return SimpleNamespace(
        ShapeType="Compound", isNull=lambda: False, isValid=lambda: True,
        childShapes=lambda: [], Volume=0.0, Solids=[],
    )


@pytest.mark.parametrize("bad", [None, _empty(), _solid(-1), _solid(math.nan), _solid(math.inf)])
def test_missing_or_invalid_input_is_not_an_empty_edit(bad):
    with pytest.raises(FeatureError) as info:
        compare_changes(_solid(), bad)
    assert info.value.diagnostic["code"] == "invalid_solid"
    assert info.value.diagnostic["path"] == "after"


def test_empty_compounds_are_valid_only_as_differences():
    shape = _solid()
    shape.common = lambda _: _solid()
    shape.cut = lambda _: _empty()
    assert compare_changes(shape, shape) == {
        "added": None, "removed": None, "added_volume": 0.0, "removed_volume": 0.0,
    }


@pytest.mark.parametrize("failure", ["invalid", "null", "raised", "non_solid", "lost_material"])
def test_unreliable_boolean_is_not_treated_as_preservation(failure):
    before, after = _solid(), _solid()
    before.common = lambda _: _empty() if failure == "lost_material" else _solid()
    after.cut = lambda _: _empty()

    def defective(_):
        result = _empty()
        if failure == "invalid":
            result.isValid = lambda: False
        elif failure == "null":
            result.isNull = lambda: True
        elif failure == "raised":
            raise RuntimeError("Kernel failed")
        elif failure == "non_solid":
            result.ShapeType = "Face"
        return result

    before.cut = defective
    with pytest.raises(FeatureError) as info:
        compare_changes(before, after)
    assert info.value.diagnostic["code"] == "comparison_failed"


def _box_model(x, *, size=2):
    def shape(low, high):
        bounds = SimpleNamespace(XMin=low, XMax=high, YMin=0, YMax=2, ZMin=0, ZMax=2)
        part = SimpleNamespace(optimalBoundingBox=lambda *_: bounds)
        part.Solids = [part]
        return part

    plan = {"params": {"x": x}, "nodes": [
        {"id": "plate", "op": "box", "size": [30, 2, 2]},
        {"id": "slot", "op": "box", "size": [size, 2, 2], "origin": ["$x", 0, 0]},
        {"id": "result", "op": "cut", "left": "plate", "right": "slot"},
    ], "output": "result"}
    return SimpleNamespace(record=json.dumps({"version": 1, "plan": plan}), shape=shape(0, 30),
                           shapes={"slot": shape(x, x + size)})


def test_inference_does_not_authorize_the_path_of_a_displaced_feature():
    assert infer_regions(_box_model(1), _box_model(25)) == [
        {"min": [1, 0, 0], "max": [3, 2, 2]},
        {"min": [25, 0, 0], "max": [27, 2, 2]},
    ]


def test_no_inference_for_unchanged_or_replaced_graph_or_whole_target():
    assert infer_regions(_box_model(1), _box_model(1)) is None
    assert infer_regions(_box_model(1), _box_model(2, size=3)) is None
    assert infer_regions(_box_model(0, size=30), _box_model(1, size=30)) is None
