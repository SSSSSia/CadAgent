"""Independent requirement checks on extracted BREP observations."""

import math
import sys
from types import SimpleNamespace

import pytest

from core.design_checks import measure_requirements
from core.geometry_analyzer import FaceInfo, ShapeInfo, SolidInfo


@pytest.fixture(autouse=True)
def adapter(monkeypatch):
    monkeypatch.setitem(
        sys.modules,
        "core.doc_analyzer",
        SimpleNamespace(_extract_shape_info=lambda shape: shape.info, _surface_type=lambda s: s),
    )


def _shape(*faces):
    box = SimpleNamespace(XMin=-18, XMax=42, YMin=-32, YMax=28, ZMin=-3, ZMax=9)
    return SimpleNamespace(
        BoundBox=None,
        optimalBoundingBox=lambda mesh, tol: box,
        Solids=[object()],
        Volume=7654.32,
        info=ShapeInfo(solids=[SolidInfo(list(faces))]),
    )


def _hole(x=12, y=-2, r=3, low=-3, high=9, ends=("open", "open")):
    return FaceInfo(
        "Cylinder",
        radius=r,
        center=(x, y, 0),
        axis=(0, 0, 1),
        cylinder_side="inner",
        axial_range=(low, high),
        ends=ends,
    )


def _ring(angles, radius=20, x=12, y=-2):
    return [
        _hole(x + radius * math.cos(math.radians(a)), y + radius * math.sin(math.radians(a)))
        for a in angles
    ]


def _spec(**fields):
    return dict(kind="bore_group", **fields)


def _statuses(shape, *specs):
    return [row["status"] for row in measure_requirements(shape, list(specs))]


def test_scalar_metrics_use_world_envelope_not_mass_center():
    shape = _shape()
    specs = [
        dict(kind=kind, axis=axis, value=value)
        for kind, axis, value in (
            ("min", "X", -18),
            ("min", "Y", 0),
            ("max", "Z", 9),
            ("center", "X", 12),
            ("extent", "Z", 12.00009),
            ("extent", "Z", 12.00011),
        )
    ]
    specs += [dict(kind="volume", value=7654.32), dict(kind="solid_count", value=2)]
    assert _statuses(shape, *specs) == [
        "pass",
        "fail",
        "pass",
        "pass",
        "pass",
        "fail",
        "pass",
        "fail",
    ]
    assert all(
        set(r) == {"status", "measured"} and r["measured"]
        for r in measure_requirements(shape, specs)
    )


def test_outer_diameter_requires_full_outer_wall():
    od = dict(kind="outer_diameter", value=60)
    wall = FaceInfo(
        "Cylinder", radius=30, center=(12, -2, 3), axis=(0, 0, -1), cylinder_side="outer"
    )
    assert _statuses(_shape(wall), od, dict(od, value=58), dict(od, axis="X")) == [
        "pass",
        "fail",
        "fail",
    ]
    assert _statuses(_shape(FaceInfo("Plane")), od) == ["fail"]
    assert _statuses(_shape(_hole()), od) == ["unknown"]
    wall.cylinder_side = None
    assert _statuses(_shape(wall), od) == ["unknown"]
    wall.cylinder_side = "outer"
    wall.radius = 6
    assert _statuses(_shape(wall), dict(od, value=12)) == ["unknown"]


def _face(point, normal, surface="Plane"):
    return SimpleNamespace(Surface=surface, CenterOfMass=point, normalAt=lambda u, v: normal)


def test_end_centers_use_world_plane_normals_and_area_centroids_in_either_order():
    shape = _shape()
    low = _face((8, -32, 4), (0, -1, 0))
    high = _face((8, 28, 4), (0, 1, 0))
    shoulder = _face((8, 0, 4), (0, 1, 0))
    shape.Solids = [SimpleNamespace(Faces=[high, shoulder, low])]
    target = dict(kind="end_centers", axis="Y", points=[[8, 28, 4], [8, -32, 4]])
    bbox_centers = dict(target, points=[[12, 28, 3], [12, -32, 3]])
    shifted = dict(target, points=[[8.001, 28, 4], [8.001, -32, 4]])
    wrong_axis = dict(target, axis="X", points=[[-18, -2, 4], [42, -2, 4]])
    assert _statuses(shape, target, bbox_centers, shifted, wrong_axis) == ["pass", "fail", "fail", "fail"]
    assert "(8, -32, 4)" in measure_requirements(shape, [bbox_centers])[0]["measured"]
    low.normalAt = lambda u, v: (0.0002, -1, 0)
    assert _statuses(shape, target) == ["fail"]


def test_end_centers_reject_wrong_surface_types_and_ambiguous_topology():
    shape = _shape()
    low = _face((3, -4, -3), (0, 0, -1))
    high = _face((3, -4, 9), (0, 0, 1))
    target = dict(kind="end_centers", axis="Z", points=[[3, -4, -3], [3, -4, 9]])
    shape.Solids = [SimpleNamespace(Faces=[low, high, high])]
    assert _statuses(shape, target) == ["unknown"]
    shape.Solids = [SimpleNamespace(Faces=[low]), SimpleNamespace(Faces=[high])]
    assert _statuses(shape, target) == ["unknown"]
    shape.Solids = [SimpleNamespace(Faces=[low, high])]
    high.Surface = "BSplineSurface"
    assert _statuses(shape, target) == ["unknown"]
    high.Surface = "Sphere"
    assert _statuses(shape, target) == ["fail"]
    high.Surface = "Plane"
    del high.CenterOfMass
    assert _statuses(shape, target) == ["unknown"]


def test_separate_groups_same_diameter_and_partial_targets_in_source_order():
    shape = _shape(_hole(), *_ring(range(11, 360, 72)))
    specs = [
        _spec(count=1, diameter=6, centered=True, source="中心孔"),
        _spec(diameter=6, count=5, pcd=40, uniform=True, through=True, axis="Z"),
        _spec(count=5, diameter=6),
    ]
    rows = measure_requirements(shape, specs)
    assert [r["status"] for r in rows] == ["pass", "pass", "fail"]
    assert "PCD 40 mm" in rows[1]["measured"] and "72°" in rows[1]["measured"]
    assert _statuses(shape, _spec(diameter=6)) == ["pass"]
    assert _statuses(shape, _spec(count=5)) == ["fail"]


def test_group_position_and_pitch_are_tested_independently():
    shape = _shape(*_ring([30, 100, 225, 291], x=11, y=1))
    base = dict(diameter=6, count=4, pcd=40)
    for fields, status in [
        ({"center": [11, 1, 3]}, "pass"),
        ({"center": [11, 1, 4]}, "fail"),
        ({"centered": True}, "fail"),
        ({"uniform": True}, "fail"),
        ({"uniform": False}, "pass"),
        ({"pcd": 44}, "fail"),
    ]:
        assert _statuses(shape, _spec(**(base | fields))) == [status]


def test_omitted_count_does_not_conflate_center_hole_and_empty_center_of_array():
    ring = _ring(range(0, 360, 90))
    request = _spec(diameter=6, centered=True)
    assert _statuses(_shape(*ring), request) == ["unknown"]
    assert _statuses(_shape(*ring), dict(request, count=1)) == ["fail"]
    assert _statuses(_shape(*ring, _hole()), request) == ["pass"]
    assert _statuses(_shape(*ring, _hole()), _spec(count=4, diameter=6, through=True), request) == [
        "pass",
        "pass",
    ]


def test_distinct_coplanar_pitch_circles_and_ambiguous_arrangement():
    shape = _shape(*_ring(range(0, 360, 90)), *_ring(range(20, 360, 90), radius=10))
    group = _spec(diameter=6, uniform=True, count=4)
    assert _statuses(shape, group) == ["unknown"]
    assert _statuses(shape, dict(group, pcd=20), dict(group, pcd=40)) == ["pass", "pass"]
    assert _statuses(shape, dict(group, pcd=20), dict(group, pcd=20)) == ["pass", "fail"]


def test_one_invalid_target_does_not_hide_other_measurements():
    shape = _shape(_hole())
    assert _statuses(shape, {"kind": "unknown"}, None, _spec(), _spec(count=1)) == [
        "unknown",
        "unknown",
        "unknown",
        "pass",
    ]


@pytest.mark.parametrize("axis", "XYZ")
def test_positions_check_only_the_two_named_world_axes(axis):
    i = "XYZ".index(axis)
    face = _hole(r=2, low=1, high=7, ends=("closed", "open"))
    face.axis = tuple(-int(k == i) for k in range(3))
    face.center = (8, -5, 2)
    coords = {a: value for a, value in zip("XYZ", face.center) if a != axis}
    target = _spec(axis=axis, count=1, positions=[coords], diameter=4, depth=6, through=False)
    row, = measure_requirements(_shape(face), [target])
    assert row["status"] == "pass" and "".join(coords) in row["measured"]
    face.axial_range = (-5, 1)  # Different midpoint, same requested location and depth.
    assert _statuses(_shape(face), target) == ["pass"]
    key = next(iter(coords))
    coords[key] += 0.00009
    assert _statuses(_shape(face), target) == ["pass"]
    coords[key] += 0.00002
    assert _statuses(_shape(face), target) == ["fail"]


def test_same_hole_must_satisfy_position_diameter_and_passage():
    target = _spec(axis="Z", through=True, diameter=6, count=1, positions=[{"X": 11, "Y": 1}])
    correct = _hole(11, 1)
    wrong_place = _hole(-11, 1)
    wrong_size = _hole(11, 1, r=2)
    blind = _hole(11, 1, ends=("closed", "open"))
    for extra in (wrong_size, blind):
        assert _statuses(_shape(wrong_place, extra), target) == ["fail"]
    assert _statuses(_shape(correct, wrong_place), target) == ["fail"]
    assert _statuses(_shape(correct, wrong_place), target, _spec(count=1)) == ["pass", "pass"]
    assert _statuses(_shape(correct), target, target) == ["pass", "fail"]
    axis_x = _hole(11, 1)
    axis_x.axis = (1, 0, 0)
    assert _statuses(_shape(axis_x), target) == ["fail"]


def test_two_opposing_blind_bores_do_not_prove_a_unique_position():
    lower = _hole(4, 5, low=-3, high=0, ends=("open", "closed"))
    upper = _hole(4, 5, low=4, high=9, ends=("closed", "open"))
    target = _spec(axis="Z", through=False, positions=[{"X": 4, "Y": 5}])
    assert _statuses(_shape(lower, upper), target) == ["unknown"]
    assert _statuses(_shape(lower, upper), dict(target, depth=5)) == ["pass"]


def test_positions_are_distinct_and_order_independent():
    shape = _shape(_hole(-6, -9), _hole(15, -9))
    first = {"X": 15, "Y": -9}
    second = {"X": -6, "Y": -9}
    target = _spec(axis="Z", count=2, positions=[first, second])
    assert _statuses(shape, target) == ["pass"]
    assert _statuses(shape, dict(target, positions=[second, first])) == ["pass"]
    assert _statuses(shape, dict(target, positions=[first, first])) == ["unknown"]
    assert _statuses(shape, dict(target, positions=[first, {"X": -5, "Y": -9}])) == ["fail"]
    for points in ([], [first], [{"X": 15}, second], [first, {"Y": -9, "Z": -6}]):
        assert _statuses(shape, dict(target, positions=points)) == ["unknown"]


def test_non_circular_points_cannot_satisfy_a_pitch_circle():
    walls = _ring([0, 90, 180, 270])
    walls[-1] = _hole(x=12, y=-20)
    assert _statuses(_shape(*walls), _spec(count=4, pcd=40)) == ["fail"]
    line = _shape(_hole(0), _hole(10), _hole(20))
    assert _statuses(line, _spec(pcd=20, count=3)) == ["fail"]


def test_two_points_need_independent_center_to_establish_pitch():
    shape = _shape(*_ring([0, 180]))
    assert _statuses(shape, _spec(count=2, pcd=40)) == ["unknown"]
    assert _statuses(shape, _spec(count=2, pcd=40, centered=True, uniform=True)) == ["pass"]
    shape = _shape(*_ring([0]))
    assert _statuses(shape, _spec(count=1, centered=True, pcd=40)) == ["pass"]
    assert _statuses(shape, _spec(count=1, centered=True, pcd=40, uniform=True)) == ["unknown"]


def test_stepped_blind_hole_and_unknown_passage():
    shape = _shape(
        _hole(r=3, low=2, high=7, ends=("closed", "unknown")),
        _hole(r=5, low=7, ends=("unknown", "open")),
    )
    request = _spec(diameter=6, depth=7, count=1, through=False, center=[12, -2, 5.5])
    assert _statuses(shape, request) == ["pass"]
    assert _statuses(shape, dict(request, through=True)) == ["fail"]
    assert _statuses(shape, dict(request, count=2)) == ["fail"]
    shape = _shape(_hole(ends=("unknown", "open")))
    assert _statuses(shape, _spec(diameter=6, through=False)) == ["unknown"]
    assert _statuses(shape, _spec(diameter=6)) == ["pass"]


@pytest.mark.parametrize("reverse_faces", [True, False])
@pytest.mark.parametrize("reverse_specs", [True, False])
def test_bore_groups_do_not_depend_on_kernel_or_request_order(reverse_faces, reverse_specs):
    faces = [_hole(1, low=5, ends=("closed", "open")), _hole(20)]
    specs = [_spec(diameter=6), _spec(depth=4)]
    if reverse_faces:
        faces.reverse()
    if reverse_specs:
        specs.reverse()
    rows = measure_requirements(_shape(*faces), specs)
    assert [r["status"] for r in rows] == ["pass", "pass"]
    assert "通孔" in rows[reverse_specs]["measured"]
    assert "盲孔" in rows[not reverse_specs]["measured"]


def test_matching_reassigns_overlap_without_relaxing_counts():
    shape = _shape(_hole(0, r=3), _hole(10, r=4), _hole(20, r=4, low=5, ends=("closed", "open")))
    # All three have two candidates. The first must release its initial match.
    specs = [_spec(diameter=8), _spec(depth=12), _spec(through=True)]
    assert _statuses(shape, *specs) == ["pass", "pass", "pass"]
    assert _statuses(shape, _spec(diameter=8, count=2), _spec(diameter=8)) == ["pass", "fail"]
    assert _statuses(shape, _spec(diameter=8, count=1)) == ["fail"]


def test_x_axis_pattern_and_centered_ignores_axial_offset():
    ring = _ring([0, 120, 240], x=-2, y=3, radius=3)
    for f in ring:
        f.axis = (-1, 0, 0)
        f.center = (0, *f.center[:2])
    shape = _shape(*ring)
    spec = _spec(count=3, axis="X", pcd=6, uniform=True, centered=True)
    assert _statuses(shape, spec) == ["pass"]
    assert _statuses(shape, dict(spec, axis="Z")) == ["fail"]


def test_incomplete_oblique_and_unreadable_surfaces_are_unknown():
    wall = _hole()
    spec = _spec(diameter=6, count=1)
    wall.axis = (0, 0.6, 0.8)
    assert _statuses(_shape(wall), spec) == ["unknown"]
    wall.axis = (0, 0, 1)
    wall.axial_range = None
    assert _statuses(_shape(wall), spec) == ["unknown"]
    wall.cylinder_side = None
    assert _statuses(_shape(wall), spec) == ["unknown"]
    assert _statuses(_shape(FaceInfo("BSplineSurface")), spec) == ["unknown"]
    shape = _shape()
    del shape.info
    assert _statuses(shape, spec, dict(kind="solid_count", value=1)) == ["unknown", "pass"]
