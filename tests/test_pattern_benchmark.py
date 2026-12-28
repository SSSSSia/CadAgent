"""Reference geometry for the pattern suite, independent of the feature executor."""

import cmath
import json
import math
import sys
from types import SimpleNamespace

import pytest

from scripts.cad_benchmark_cases import PATTERN_CASES, assess


ROW, ARC = (case["turns"] for case in PATTERN_CASES)


@pytest.fixture(autouse=True)
def _vector(monkeypatch):
    monkeypatch.setitem(sys.modules, "FreeCAD", SimpleNamespace(Vector=lambda *xyz: xyz))


def _plate(center, size, holes, r):
    w, h, t = size
    low = [c - s / 2 for c, s in zip(center, size)]
    high = [c + s / 2 for c, s in zip(center, size)]
    box = SimpleNamespace(**dict(zip(("XMin", "YMin", "ZMin", "XMax", "YMax", "ZMax"), low + high)))
    removed = len(holes) * math.pi * r**2

    def contains(point, _tol, _boundary):
        x, y, _ = point
        return (all(a < v < b for a, v, b in zip(low, point, high))
                and all(math.hypot(x - cx, y - cy) > r for cx, cy in holes))

    return SimpleNamespace(
        isNull=lambda: False, isValid=lambda: True, Solids=[object()],
        Volume=w * h * t - removed * t,
        Area=2 * (w * h + h * t + w * t) - 2 * removed + len(holes) * math.tau * r * t,
        optimalBoundingBox=lambda *_: box, isInside=contains,
    )


def test_controls_are_serializable_with_verbatim_sources_and_separate_answers():
    for turn in ROW + ARC:
        assert json.loads(json.dumps(turn, allow_nan=False)) == turn
        assert all(item["source"] and item["source"] in turn["prompt"] for item in turn["proposal"])
        assert set(turn["fixture"]) in ({"plan"}, {"changes"})
    linear, polar = (t["fixture"]["plan"]["nodes"][2] for t in (ROW[0], ARC[0]))
    assert linear["op"] == "linear_pattern" and linear["step"] == [-18, 6, 0]
    assert polar["op"] == "polar_pattern" and polar["origin"] == [10, 12, -3]
    assert polar["axis"] == "Z" and polar["angle"] == -180
    assert linear["count"] == polar["count"] == 4
    assert ROW[1]["fixture"] == {"changes": {"diameter": 8}}


@pytest.mark.parametrize("turn, radius", [(0, 3), (1, 4)])
def test_row_checks_diameter_and_every_preserved_location(turn, radius):
    expected = ROW[turn]["expected"]
    holes = [(39 - 18 * i, -17 + 6 * i) for i in range(4)]

    def sample(r):
        return _plate((12, -8, 7), (80, 48, 10), holes, r)

    assert assess(sample(radius), expected) == []
    wrong_size = assess(sample(4 if radius == 3 else 3), expected)
    assert all(any(label in e for e in wrong_size) for label in ("体积", "表面积", "世界坐标"))
    for i, (x, y) in enumerate(holes):
        holes[i] = (x, y + 1)
        errors = assess(sample(radius), expected)
        assert errors and all("世界坐标" in e for e in errors)
        holes[i] = (x, y)


@pytest.mark.parametrize("total, intervals, center", [
    (-180, 3, (10, 12)),   # four holes including both ends
    (180, 3, (10, 12)),    # mirrored arc
    (-180, 4, (10, 12)),   # last station excluded
    (-180, 3, (14, 9)),    # rotated around the plate center
])
def test_arc_sign_endpoints_and_pivot_with_equal_scalar_metrics(total, intervals, center):
    pivot = complex(*center)
    radial = complex(34, 12) - pivot
    points = [pivot + radial * cmath.exp(1j * math.radians(total * i / intervals))
              for i in range(4)]
    shape = _plate((14, 9, -3), (84, 76, 12), [(p.real, p.imag) for p in points], 4)
    errors = assess(shape, ARC[0]["expected"])
    if (total, intervals, center) == (-180, 3, (10, 12)):
        assert not errors
    else:
        assert errors and all("世界坐标" in e for e in errors)
