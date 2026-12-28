"""Polygon validation needs no CAD runtime, GUI or local configuration."""
import math

import pytest

from core.planar_profile import validate_profile


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("closed", [False, True])
def test_concave_profile_preserves_origin_order_and_winding(reverse, closed):
    points = [[-2, 1], [5, 1], [5, 3], [0, 3], [0, 8], [-2, 8]]
    if reverse:
        points.reverse()
    original = [p.copy() for p in points]
    if closed:
        points.append(points[0].copy())
    result = validate_profile(points)
    assert result == original
    assert all(isinstance(p, list) and all(type(x) is float for x in p) for p in result)
    result[0][0] += 1
    assert points == original + ([original[0]] if closed else [])


def test_straight_continuation_and_non_touching_collinear_edges_are_valid():
    polygon = ((0, 0), (1, 0), (6, 0), (6, 5), (4, 5), (4, 2), (2, 2), (2, 5), (0, 5))
    assert validate_profile(polygon) == list(map(list, polygon))


def test_large_common_offset_does_not_cancel_a_small_nonzero_area():
    x, y = 1e14, -1e14
    points = [[x, y], [x + 0.25, y], [x + 0.25, y + 0.5], [x, y + 0.5]]
    assert validate_profile(points) == points


@pytest.mark.parametrize("points", [
    None, {}, "abc", [], [[0, 0]], [(0, 0), (1, 0)], [(0, 0), (1, 0), (0, 0)],
    [(0, 0), (2, 0), (1, 0)],
    [(0, 0), (3, 0), (3, 0), (0, 1)],
    [(0, 0), (1, 0), (1, 1), (1, 0), (0, 1)],
    [(0, 0), (1, 0), (0, 1), (0, 0), (0, 0)],
])
def test_too_few_repeated_or_degenerate_vertices(points):
    with pytest.raises(ValueError):
        validate_profile(points)


@pytest.mark.parametrize("bad", [
    None, "xy", {"x": 0, "y": 1}, [2], [2, 1, 0], [True, 1], ["0", 1],
    [0, None], [1j, 1], [math.inf, 2], [1, -math.inf], [math.nan, 3], [10**500, 1],
])
def test_bad_coordinates_always_raise_value_error(bad):
    with pytest.raises(ValueError):
        validate_profile([[0, 0], [1, 0], bad])


@pytest.mark.parametrize("points", [
    [(0, 0), (4, 3), (0, 3), (4, 0)],  # bow tie
    [(0, 0), (6, 4), (0, 4), (3, 0)],  # crossing, nonzero signed area
    [(4, 3), (0, 3), (4, 0), (0, 0)],  # closing edge crosses a prior edge
    [(0, 0), (4, 0), (4, 4), (2, 0), (0, 4)],  # vertex on an edge
    [(0, 0), (4, 0), (1, 0), (1, 2), (0, 2)],  # adjacent backtrack
    [(0, 0), (4, 0), (4, 2), (1, 2), (1, 0)],  # closing edge backtracks
    [(0, 0), (5, 0), (5, 3), (4, 3), (4, 0), (1, 0), (1, 3), (0, 3)],
])
def test_self_intersections_touches_and_overlaps(points):
    with pytest.raises(ValueError):
        validate_profile(points)


@pytest.mark.parametrize("closed", [False, True])
def test_vertex_budget_excludes_only_an_explicit_closure(closed):
    def ring(count):
        vertices = [[math.cos(math.tau * i / count), math.sin(math.tau * i / count)]
                    for i in range(count)]
        return vertices + vertices[:int(closed)]

    assert len(validate_profile(ring(128))) == 128
    with pytest.raises(ValueError, match="128"):
        validate_profile(ring(129))
