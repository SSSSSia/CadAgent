"""Tests for core/geometry_analyzer.py — pure geometry analysis without FreeCAD."""
from __future__ import annotations

from core.geometry_analyzer import (
    ShapeInfo, SolidInfo, FaceInfo,
    infer_shape_type, detect_planar_faces, describe_shape,
    detect_conical_faces, detect_spherical_faces,
    detect_helical_faces, detect_hole_patterns, extract_holes, describe_shape_concise,
    detect_symmetry, detect_wall_thickness,
    detect_topology_issues,
)


def _box_shape():
    return ShapeInfo(
        bound_box={"XMin": 0, "XMax": 10, "YMin": 0, "YMax": 10, "ZMin": 0, "ZMax": 10},
        volume=1000.0,
        faces=6, edges=12, vertices=8,
        center_of_mass=(5, 5, 5),
        solids=[SolidInfo(faces=[
            FaceInfo(geom_type="Plane", area=100.0, normal=(1, 0, 0), center=(10, 5, 5)),
            FaceInfo(geom_type="Plane", area=100.0, normal=(-1, 0, 0), center=(0, 5, 5)),
            FaceInfo(geom_type="Plane", area=100.0, normal=(0, 1, 0), center=(5, 10, 5)),
            FaceInfo(geom_type="Plane", area=100.0, normal=(0, -1, 0), center=(5, 0, 5)),
            FaceInfo(geom_type="Plane", area=100.0, normal=(0, 0, 1), center=(5, 5, 10)),
            FaceInfo(geom_type="Plane", area=100.0, normal=(0, 0, -1), center=(5, 5, 0)),
        ])],
    )


def _cylinder_shape():
    return ShapeInfo(
        bound_box={"XMin": -5, "XMax": 5, "YMin": -5, "YMax": 5, "ZMin": 0, "ZMax": 20},
        volume=1570.8,
        faces=3, edges=2, vertices=0,
        center_of_mass=(0, 0, 10),
        solids=[SolidInfo(faces=[
            FaceInfo(geom_type="Cylinder", area=628.3, radius=5.0,
                     center=(0, 0, 10), axis=(0, 0, 1)),
            FaceInfo(geom_type="Plane", area=78.5, normal=(0, 0, 1)),
            FaceInfo(geom_type="Plane", area=78.5, normal=(0, 0, -1)),
        ])],
    )


def _multi_solid_shape():
    return ShapeInfo(
        bound_box={"XMin": 0, "XMax": 20, "YMin": 0, "YMax": 10, "ZMin": 0, "ZMax": 10},
        volume=2000.0,
        faces=12, edges=24, vertices=16,
        solids=[
            SolidInfo(faces=[FaceInfo(geom_type="Plane", area=100.0)]),
            SolidInfo(faces=[FaceInfo(geom_type="Plane", area=100.0)]),
        ],
    )


def _cone_shape():
    return ShapeInfo(
        bound_box={"XMin": -5, "XMax": 5, "YMin": -5, "YMax": 5, "ZMin": 0, "ZMax": 20},
        volume=1047.2, faces=3, edges=2, vertices=1,
        center_of_mass=(0, 0, 5),
        solids=[SolidInfo(faces=[
            FaceInfo(geom_type="Cone", area=314.0, radius=5.0,
                     center=(0, 0, 0), axis=(0, 0, 1),
                     cone_half_angle=14.04),
            FaceInfo(geom_type="Plane", area=78.5, normal=(0, 0, 1),
                     center=(0, 0, 20)),
        ])],
    )


def _sphere_shape():
    return ShapeInfo(
        bound_box={"XMin": -5, "XMax": 5, "YMin": -5, "YMax": 5, "ZMin": -5, "ZMax": 5},
        volume=523.6, faces=2, edges=1, vertices=0,
        center_of_mass=(0, 0, 0),
        solids=[SolidInfo(faces=[
            FaceInfo(geom_type="Sphere", area=314.16, radius=5.0, center=(0, 0, 0)),
        ])],
    )


def _bore(x, y, radius, lo=0, hi=10, ends=("open", "open")):
    return FaceInfo("Cylinder", radius=radius, center=(x, y, (lo + hi) / 2),
                    axis=(0, 0, 1), cylinder_side="inner", axial_range=(lo, hi), ends=ends)


def _bolt_hole_pattern_shape():
    faces = [
        _bore(20, 0, 3), _bore(0, 20, 3), _bore(-20, 0, 3), _bore(0, -20, 3),
        FaceInfo(geom_type="Plane", area=100.0, normal=(0, 0, 1),
                 center=(0, 0, 0)),
    ]
    return ShapeInfo(
        bound_box={"XMin": -25, "XMax": 25, "YMin": -25, "YMax": 25, "ZMin": 0, "ZMax": 10},
        volume=1000.0, faces=5, edges=4, vertices=0,
        center_of_mass=(0, 0, 5),
        solids=[SolidInfo(faces=faces)],
    )


def _symmetric_shape():
    faces = []
    for nx, ny in [(1, 0), (-1, 0), (0, 1), (0, -1)]:
        faces.append(FaceInfo(geom_type="Plane", area=100.0,
                              normal=(nx, ny, 0),
                              center=(nx * 5, ny * 5, 0)))
    for nz in [1, -1]:
        faces.append(FaceInfo(geom_type="Plane", area=100.0,
                              normal=(0, 0, nz),
                              center=(0, 0, nz * 5)))
    return ShapeInfo(
        bound_box={"XMin": -5, "XMax": 5, "YMin": -5, "YMax": 5, "ZMin": -5, "ZMax": 5},
        volume=1000.0, faces=6, edges=12, vertices=8,
        center_of_mass=(0, 0, 0),
        solids=[SolidInfo(faces=faces)],
    )


def _thin_wall_shape():
    return ShapeInfo(
        bound_box={"XMin": 0, "XMax": 100, "YMin": 0, "YMax": 50, "ZMin": 0, "ZMax": 10},
        volume=5000.0, faces=6, edges=12, vertices=8,
        center_of_mass=(50, 25, 5),
        solids=[SolidInfo(faces=[
            FaceInfo(geom_type="Plane", area=5000.0, normal=(0, 0, 1),
                     center=(50, 25, 10)),
            FaceInfo(geom_type="Plane", area=5000.0, normal=(0, 0, -1),
                     center=(50, 25, 0)),
            FaceInfo(geom_type="Plane", area=500.0, normal=(1, 0, 0),
                     center=(100, 25, 5)),
            FaceInfo(geom_type="Plane", area=500.0, normal=(-1, 0, 0),
                     center=(0, 25, 5)),
            FaceInfo(geom_type="Plane", area=1000.0, normal=(0, 1, 0),
                     center=(50, 50, 5)),
            FaceInfo(geom_type="Plane", area=1000.0, normal=(0, -1, 0),
                     center=(50, 0, 5)),
        ])],
    )


# ---- infer_shape_type ----

def test_infer_box():
    assert infer_shape_type(_box_shape()) == "Likely box"


def test_infer_cylinder():
    assert infer_shape_type(_cylinder_shape()) == "Likely cylinder"


def test_infer_multi_solid():
    assert infer_shape_type(_multi_solid_shape()) == "Likely multi-solid assembly"


def test_infer_complex_boolean():
    info = ShapeInfo(solids=[SolidInfo(faces=[
        FaceInfo(geom_type="SomeOther") for _ in range(25)
    ])])
    assert infer_shape_type(info) == "Likely complex boolean result"


def test_infer_tessellated_cylinder_not_complex():
    """A cylinder with many faces is still a cylinder (S2-B16)."""
    info = ShapeInfo(solids=[SolidInfo(faces=[
        FaceInfo(geom_type="Cylinder") for _ in range(24)
    ])])
    assert infer_shape_type(info) == "Likely cylinder"


def test_infer_other_curved_returns_none():
    info = ShapeInfo(solids=[SolidInfo(faces=[
        FaceInfo(geom_type="SomeOther"),
        FaceInfo(geom_type="Plane"),
    ])])
    assert infer_shape_type(info) is None


def test_infer_empty_returns_none():
    info = ShapeInfo(solids=[])
    assert infer_shape_type(info) is None


def test_infer_cone():
    assert infer_shape_type(_cone_shape()) == "Likely cone/frustum"


def test_infer_sphere():
    assert infer_shape_type(_sphere_shape()) == "Likely sphere"


def test_infer_helix():
    info = ShapeInfo(solids=[SolidInfo(faces=[
        FaceInfo(geom_type="Helix"),
        FaceInfo(geom_type="Plane"),
    ])])
    assert infer_shape_type(info) == "Likely threaded part"


# ---- detect_planar_faces ----

def test_planar_faces_groups_parallel():
    info = _box_shape()
    result = detect_planar_faces(info)
    parallel = [r for r in result if "parallel" in r]
    assert len(parallel) == 3


def test_planar_faces_filters_small():
    info = ShapeInfo(solids=[SolidInfo(faces=[
        FaceInfo(geom_type="Plane", area=50.0, normal=(1, 0, 0)),
        FaceInfo(geom_type="Plane", area=200.0, normal=(0, 1, 0)),
    ])])
    result = detect_planar_faces(info, min_area=100.0)
    assert len(result) == 1
    assert "area=200.0" in result[0]


def test_planar_faces_no_planes():
    info = _cylinder_shape()
    result = detect_planar_faces(info, min_area=0.0)
    assert len(result) >= 1


# ---- detect_conical_faces ----

def test_detect_conical():
    result = detect_conical_faces(_cone_shape())
    assert len(result) == 1
    assert "half-angle=14.0deg" in result[0]


def test_detect_conical_none():
    result = detect_conical_faces(_box_shape())
    assert result == []


# ---- detect_spherical_faces ----

def test_detect_spherical():
    result = detect_spherical_faces(_sphere_shape())
    assert len(result) == 1
    assert "R=5.0mm" in result[0]


def test_detect_spherical_none():
    result = detect_spherical_faces(_box_shape())
    assert result == []


# ---- detect_helical_faces ----

def test_detect_helical():
    info = ShapeInfo(solids=[SolidInfo(faces=[
        FaceInfo(geom_type="Helix"),
        FaceInfo(geom_type="Plane"),
    ])])
    result = detect_helical_faces(info)
    assert len(result) == 1
    assert "thread" in result[0].lower()


def test_detect_helical_none():
    result = detect_helical_faces(_box_shape())
    assert result == []


# ---- detect_hole_patterns ----

def test_hole_pattern_circular():
    result = detect_hole_patterns(_bolt_hole_pattern_shape())
    assert len(result) == 1
    assert "Circular" in result[0]
    assert "4 holes" in result[0]
    assert "pitch=90.000deg" in result[0]


def test_equal_radius_is_not_proof_of_even_spacing():
    info = ShapeInfo(solids=[SolidInfo(faces=[
        _bore(x, y, 1) for x, y in [(10, 0), (6, 8), (-10, 0), (-6, -8)]
    ])])
    text = describe_shape_concise(info)
    assert "PCD=20.000" in text and "uneven angular spacing" in text


def test_hole_pattern_none():
    result = detect_hole_patterns(_box_shape())
    assert result == []


def test_hole_pattern_single_cylinder():
    result = detect_hole_patterns(_cylinder_shape())
    assert result == []


def test_hole_pattern_linear():
    faces = [_bore(x, 0, 2) for x in (0, 10, 20)]
    info = ShapeInfo(
        center_of_mass=(10, 0, 0),
        solids=[SolidInfo(faces=faces)],
    )
    result = detect_hole_patterns(info)
    assert len(result) == 1
    assert "Linear" in result[0]


def test_bores_distinguish_outside_center_and_bolt_circle():
    info = _bolt_hole_pattern_shape()
    info.solids[0].faces.extend([
        FaceInfo("Cylinder", radius=25, center=(0, 0, 5), axis=(0, 0, 1), cylinder_side="outer"),
        _bore(0, 0, 8),
    ])
    holes = extract_holes(info)
    assert sorted(h.radius for h in holes) == [3, 3, 3, 3, 8]
    assert all(h.through is True and h.depth == 10 for h in holes)
    for render in (describe_shape, describe_shape_concise):
        text = render(info)
        assert "4 holes, Ø6." in text and "PCD=40." in text and "(-20,0,5)" in text
        assert "1 hole, Ø16." in text and "Likely cylinder" not in text
    assert "Outer cylindrical surfaces: Ø50." in describe_shape_concise(info)


def test_bores_merge_steps_but_not_opposing_blind_cuts():
    info = ShapeInfo(solids=[SolidInfo(faces=[
        _bore(0, 0, 5, 6, 10, ("unknown", "open")),
        _bore(0, 0, 3, 0, 6, ("open", "unknown")),
        _bore(12, 0, 2, 0, 3, ("open", "closed")),
        _bore(12, 0, 2, 7, 10, ("closed", "open")),
        _bore(-10, 0, 1, 2, 8, ("closed", "closed")),
    ])])
    stepped, *blind = extract_holes(info)
    assert stepped.radius == 3 and stepped.through is True
    assert stepped.steps == ((3, 6), (5, 4)) and stepped.center == (0, 0, 5)
    assert len(blind) == 2 and all(h.through is False and h.depth == 3 for h in blind)
    assert "steps (low to high" in describe_shape_concise(info)


def test_bores_need_evidence_and_do_not_merge_across_solids():
    info = ShapeInfo(solids=[
        SolidInfo(faces=[_bore(0, 0, 3, 0, 5, ("open", "unknown"))]),
        SolidInfo(faces=[_bore(0, 0, 3, 5, 10, ("unknown", "open"))]),
    ])
    assert [h.through for h in extract_holes(info)] == [None, None]
    assert "through status unknown" in describe_shape_concise(info)
    for f in info.solids[0].faces + info.solids[1].faces:
        f.cylinder_side = None
    assert not extract_holes(info)
    assert not detect_hole_patterns(info)


def test_many_holes_have_bounded_summary_but_complete_measurements():
    info = ShapeInfo(solids=[SolidInfo(faces=[_bore(x * 10, 0, 2) for x in range(200)])])
    text = describe_shape_concise(info)
    assert len(extract_holes(info)) == 200
    assert "200 holes" in text and "... +192" in text and len(text) < 500


# ---- detect_symmetry ----

def test_symmetry_box():
    result = detect_symmetry(_symmetric_shape())
    assert len(result) == 3


def test_symmetry_asymmetric():
    info = ShapeInfo(
        center_of_mass=(3, 3, 3),
        solids=[SolidInfo(faces=[
            FaceInfo(geom_type="Plane", area=100.0, center=(0, 0, 0)),
            FaceInfo(geom_type="Plane", area=50.0, center=(10, 10, 10)),
        ])],
    )
    result = detect_symmetry(info)
    assert result == []


def test_symmetry_no_center_of_mass():
    info = ShapeInfo(
        center_of_mass=None,
        solids=[SolidInfo(faces=[
            FaceInfo(geom_type="Plane", area=100.0, center=(0, 0, 0)),
        ])],
    )
    result = detect_symmetry(info)
    assert result == []


# ---- detect_wall_thickness ----

def test_wall_thickness_thin():
    result = detect_wall_thickness(_thin_wall_shape())
    assert len(result) >= 1
    assert "10.0mm" in result[0]


def test_wall_thickness_thick():
    result = detect_wall_thickness(_box_shape())
    assert result == []


# ---- describe_shape (existing) ----

def test_describe_shape_box():
    text = describe_shape(_box_shape())
    assert "Bounding box:" in text
    assert "Overall: 10.0 x 10.0 x 10.0" in text
    assert "Volume: 1000.0" in text
    assert "Faces: 6" in text
    assert "Center of mass:" in text
    assert "Inferred type: Likely box" in text
    assert "Detected planar features:" in text


def test_describe_shape_cylinder():
    text = describe_shape(_cylinder_shape())
    assert "R=5.0mm" in text
    assert "Detected cylindrical features:" in text
    assert "Inferred type: Likely cylinder" in text


def test_describe_shape_multi_solid():
    text = describe_shape(_multi_solid_shape())
    assert "Likely multi-solid assembly" in text


def test_describe_shape_no_volume():
    info = ShapeInfo(
        bound_box={"XMin": 0, "XMax": 10, "YMin": 0, "YMax": 10, "ZMin": 0, "ZMax": 10},
        volume=0.0,
        faces=6, edges=12, vertices=8,
    )
    text = describe_shape(info)
    assert "Volume" not in text


# ---- describe_shape (new features) ----

def test_describe_shape_cone():
    text = describe_shape(_cone_shape())
    assert "conical features" in text.lower()
    assert "Likely cone/frustum" in text


def test_describe_shape_sphere():
    text = describe_shape(_sphere_shape())
    assert "spherical features" in text.lower()
    assert "Likely sphere" in text


def test_describe_shape_hole_pattern():
    text = describe_shape(_bolt_hole_pattern_shape())
    assert "hole pattern" in text.lower() or "Circular" in text


def test_describe_shape_symmetry():
    text = describe_shape(_symmetric_shape())
    assert "Symmetry" in text


def test_describe_shape_thin_wall():
    text = describe_shape(_thin_wall_shape())
    assert "Thin-wall" in text


# ---- detect_topology_issues ----

def _healthy_solid_info(**overrides):
    base = dict(
        bound_box={"XMin": 0, "XMax": 10, "YMin": 0, "YMax": 10, "ZMin": 0, "ZMax": 10},
        volume=1000.0, solid_count=1, shape_type="Solid",
    )
    base.update(overrides)
    return ShapeInfo(**base)


def test_topology_issues_ok():
    assert detect_topology_issues(_healthy_solid_info()) == []


def test_topology_issues_no_solids():
    info = ShapeInfo(solid_count=0, shape_type="Shell")
    issues = detect_topology_issues(info)
    assert [i.code for i in issues] == ["NO_SOLID"]
    assert "No solid components" in issues[0].message


def test_topology_issues_multi_solid():
    info = _healthy_solid_info(solid_count=3, shape_type="Compound", volume=3000.0)
    codes = [i.code for i in detect_topology_issues(info)]
    assert "MULTI_SOLID" in codes and "COMPOUND_SHAPE" in codes


def test_topology_issues_compound():
    info = _healthy_solid_info(shape_type="Compound")
    issues = detect_topology_issues(info)
    assert [i.code for i in issues] == ["COMPOUND_SHAPE"]


def test_topology_issues_zero_volume():
    """Zero-volume solid is degenerate and must be flagged (S2-B8)."""
    info = _healthy_solid_info(volume=0.0)
    issues = detect_topology_issues(info)
    assert [i.code for i in issues] == ["NO_VOLUME"]


def test_topology_issues_tiny_volume():
    """Volume negligible vs bounding box -> TINY_VOLUME warning (S2-B8)."""
    info = _healthy_solid_info(volume=0.0005)  # 1000mm3 bbox, ratio 5e-7
    codes = [i.code for i in detect_topology_issues(info)]
    assert "TINY_VOLUME" in codes


# ---- describe_shape with topology ----

def test_describe_shape_single_solid_ok():
    info = ShapeInfo(
        bound_box={"XMin": 0, "XMax": 10, "YMin": 0, "YMax": 10, "ZMin": 0, "ZMax": 10},
        volume=1000.0, faces=6, edges=12, vertices=8,
        solid_count=1, shape_type="Solid",
        solids=[SolidInfo(faces=[
            FaceInfo(geom_type="Plane", area=100.0, normal=(1, 0, 0)),
        ])],
    )
    text = describe_shape(info)
    assert "single manifold solid" in text


def test_describe_shape_multi_solid_warning():
    info = ShapeInfo(
        bound_box={"XMin": 0, "XMax": 20, "YMin": 0, "YMax": 10, "ZMin": 0, "ZMax": 10},
        volume=2000.0, faces=12, edges=24, vertices=16,
        solid_count=2, shape_type="Compound",
        solids=[
            SolidInfo(faces=[FaceInfo(geom_type="Plane", area=100.0)]),
            SolidInfo(faces=[FaceInfo(geom_type="Plane", area=100.0)]),
        ],
    )
    text = describe_shape(info)
    assert "2 separate solids" in text or "separate solids" in text.lower()


def test_describe_shape_no_solids_warning():
    info = ShapeInfo(
        bound_box={"XMin": 0, "XMax": 10, "YMin": 0, "YMax": 10, "ZMin": 0, "ZMax": 10},
        volume=0.0, faces=0, edges=0, vertices=0,
        solid_count=0, shape_type="Shell",
        solids=[],
    )
    text = describe_shape(info)
    assert "no solid components" in text.lower() or "Topology warnings" in text
