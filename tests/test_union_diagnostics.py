"""Disconnected booleans stay rejected and expose only measured placement evidence."""
from types import SimpleNamespace
import sys
from unittest.mock import Mock

import pytest

from tests.helpers import load_module


@pytest.fixture
def helpers(monkeypatch):
    for module in ("FreeCAD", "Part"):
        monkeypatch.setitem(sys.modules, module, SimpleNamespace())
    return load_module("union_diagnostics", "agent", "cad_helpers.py")


def operand(lo, hi):
    box = SimpleNamespace(**{axis + end: coordinate for end, point in (("Min", lo), ("Max", hi))
                             for axis, coordinate in zip("XYZ", point)})
    result = SimpleNamespace(isNull=lambda: False, ShapeType="Compound", Solids=[object(), object()])
    return SimpleNamespace(optimalBoundingBox=Mock(return_value=box), fuse=Mock(return_value=result),
                           distToShape=Mock(return_value=(0., [], [])))


def failure(helpers, left, right):
    with pytest.raises(ValueError, match="Expected 1 solid, got 2") as error:
        helpers.safe_fuse(left, right)
    left.fuse.assert_called_once_with(right)
    return str(error.value)


def test_axis_gaps_with_reversed_and_fractional_coordinates(helpers):
    left = operand((0, -5, 0), (2, 4, 7))
    right = operand((-4, 5, 7.125), (-3, 6, 10))
    message = failure(helpers, left, right)
    assert "A X[0,2] Y[-5,4] Z[0,7]" in message
    assert "B X[-4,-3] Y[5,6] Z[7.125,10]" in message
    assert "gaps (mm): X=3, Y=1, Z=0.125" in message
    left.optimalBoundingBox.assert_called_once_with(False, False)
    left.distToShape.assert_not_called()


def test_intersecting_projections_can_hide_real_separation(helpers):
    left = operand((-5, -5, -5), (5, 5, 5))
    right = operand((4, 4, -5), (14, 14, 5))
    left.distToShape.return_value = (2.7279220613790756, [], [])
    message = failure(helpers, left, right)
    assert "does not prove material overlap" in message
    assert "Minimum shape distance: 2.72792206138 mm" in message
    assert "only touch" not in message


def test_touching_bounds_do_not_count_as_fused_geometry(helpers):
    left = operand((0, 0, 0), (1, 1, 1))
    right = operand((1 + 1e-12, 1, 0), (2, 2, 1))
    left.distToShape.return_value = (1e-12, [], [])
    message = failure(helpers, left, right)
    assert "only touch within tolerance along X, Y" in message
    assert "point or edge contact" in message


@pytest.mark.parametrize("step", ["bbox", "invalid", "distance"])
def test_optional_measurements_never_replace_the_failure(helpers, step):
    left = operand((0, 0, 0), (1, 1, 1))
    right = operand((1, 1, 0), (2, 2, 1))
    if step == "bbox":
        left.optimalBoundingBox.side_effect = RuntimeError("failure")
    elif step == "invalid":
        left.optimalBoundingBox.return_value.XMin = float("nan")
    else:
        left.distToShape.side_effect = RuntimeError("failure")
    message = failure(helpers, left, right)
    assert ("Union inputs" in message) == (step == "distance")
    assert "shape distance" not in message and "failure" not in message


def test_success_and_null_results_do_not_run_diagnostics(helpers):
    left = operand((0, 0, 0), (2, 2, 2))
    right = operand((1, 1, 1), (3, 3, 3))
    merged = SimpleNamespace(isNull=lambda: False, ShapeType="Solid")
    left.fuse.return_value = merged
    assert helpers.safe_fuse(left, right) is merged
    left.fuse.return_value = None
    with pytest.raises(ValueError, match="Null shape"):
        helpers.safe_fuse(left, right)
    left.optimalBoundingBox.assert_not_called()
    left.distToShape.assert_not_called()
