"""Measurement validation without a running FreeCAD process."""
import sys
from types import SimpleNamespace

import pytest

from core.geometry_analyzer import FaceInfo, ShapeInfo, SolidInfo
from core.geometry_checks import check_geometry


def _shape(*walls):
    return SimpleNamespace(
        BoundBox=SimpleNamespace(XMin=-1, XMax=9, YMin=-5, YMax=7, ZMin=0, ZMax=8),
        isNull=lambda: False, Solids=[object()],
        info=ShapeInfo(solids=[SolidInfo(faces=list(walls))]),
    )


def _wall(x, radius, ends=("open", "open"), lo=0, hi=8):
    return FaceInfo("Cylinder", center=(x, 0, 0), radius=radius, axis=(0, 0, 1),
                    cylinder_side="inner", axial_range=(lo, hi), ends=ends)


@pytest.fixture(autouse=True)
def _mock_adapter(monkeypatch):
    monkeypatch.setitem(sys.modules, "core.doc_analyzer",
                        SimpleNamespace(_extract_shape_info=lambda shape: shape.info))


def test_checks_global_box_and_preserves_workplane_compounds():
    shape = _shape()
    shape.Solids.append(object())
    wp = SimpleNamespace(val=lambda: shape, solid=lambda: _shape())
    msg = check_geometry(wp, size=[10, 12, 8], center=(4, 1, 4), solid_count=2, holes=[])
    assert "passed" in msg and "holes=0" in msg
    assert "No geometry checks" in check_geometry(shape)


def test_exact_bounds_and_absolute_tolerance():
    shape = _shape()
    shape.optimalBoundingBox = lambda mesh, tol: SimpleNamespace(
        XMin=0, XMax=100000, YMin=0, YMax=1, ZMin=0, ZMax=1)
    assert "size" in check_geometry(shape, size=(100000.00009, 1, 1))
    with pytest.raises(ValueError, match="size.*measured"):
        check_geometry(shape, size=(100000.00011, 1, 1))
    with pytest.raises(ValueError, match="center.*measured"):
        check_geometry(shape, center=(50, 1, 1))
    with pytest.raises(ValueError, match="solid_count=2.*measured 1"):
        check_geometry(shape, solid_count=2)


def test_unordered_all_bores_with_steps_and_blind_hole():
    shape = _shape(_wall(3, 2, ("closed", "open"), lo=4),
                   _wall(0, 1, ("open", "unknown"), hi=6),
                   _wall(0, 2, ("unknown", "open"), lo=6))
    holes = [
        dict(center=[0, 0, 4], diameter=2.00009, axis="Z", through=True, depth=8),
        dict(center=(3, 0, 6), diameter=4, axis="Z", through=False, depth=4),
    ]
    assert "holes=2" in check_geometry(shape, holes=holes)
    with pytest.raises(ValueError, match="Hole count: expected 1, measured 2"):
        check_geometry(shape, holes=holes[:1])


@pytest.mark.parametrize("change", [
    {"center": (0, 0, 4.00011)}, {"diameter": 2.00011}, {"axis": "X"},
    {"through": False}, {"depth": 7.9998},
])
def test_each_explicit_hole_constraint_matters(change):
    with pytest.raises(ValueError, match="holes.*measured"):
        check_geometry(_shape(_wall(0, 1)), holes=[change])


def test_unknown_passage_is_neither_blind_nor_through():
    shape = _shape(_wall(2, 1, ("unknown", "open")))
    assert "holes=1" in check_geometry(shape, holes=[{"diameter": 2}])
    for passage in (True, False):
        with pytest.raises(ValueError, match="unverified"):
            check_geometry(shape, holes=[{"through": passage}])


def test_unmeasurable_inner_wall_does_not_pass_zero_holes():
    wall = _wall(0, 1)
    wall.axial_range = None
    with pytest.raises(ValueError, match="Cannot verify"):
        check_geometry(_shape(wall), holes=[])
    wall.cylinder_side = None
    with pytest.raises(ValueError, match="Cannot verify"):
        check_geometry(_shape(wall), holes=[])


def test_rejects_null_shape_and_wrong_type():
    for item in (None, SimpleNamespace(isNull=lambda: True)):
        with pytest.raises(ValueError, match="non-empty"):
            check_geometry(item, solid_count=1)


def test_ambiguous_partial_matches_reassign_without_reusing_a_bore():
    shape = _shape(_wall(0, 1), _wall(2, 1), _wall(5, 2))
    assert "passed" in check_geometry(shape, holes=[{"axis": "Z"}, {"diameter": 2},
                                                   {"center": (0, 0, 4)}])
    with pytest.raises(ValueError, match="distinct match"):
        check_geometry(shape, holes=[{"center": (0, 0, 4)}] * 2 + [{"diameter": 4}])

    # All three specs have two choices. Greedy first-fit would exhaust the
    # two diameter-2 bores even though the first spec can use a different one.
    shape = _shape(_wall(0, 1), _wall(2, 1, ("closed", "open")), _wall(5, 2))
    assert "passed" in check_geometry(shape, holes=[{"through": True}, {"diameter": 2},
                                                   {"diameter": 2}])


@pytest.mark.parametrize("bad", [
    {"center": (1, 2)}, {"size": (1, float("nan"), 3)}, {"solid_count": True},
    {"holes": {}}, {"holes": [{"radius": 1}]}, {"holes": [{"axis": "XY"}]},
    {"holes": [{"through": 0}]}, {"holes": [{"center": "XYZ"}]}, {"holes": [{"depth": -1}]},
])
def test_invalid_inputs_give_value_error(bad):
    with pytest.raises(ValueError):
        check_geometry(_shape(_wall(0, 1)), **bad)
