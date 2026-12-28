"""Preservation evidence using synthetic BREP measurements, no CAD process."""

from copy import deepcopy
import json
import math
import sys
from types import SimpleNamespace

import pytest

from core.design_preservation import compare_preserved, snapshot_shape
from core.geometry_analyzer import FaceInfo, ShapeInfo, SolidInfo


@pytest.fixture(autouse=True)
def adapter(monkeypatch):
    monkeypatch.setitem(
        sys.modules, "core.doc_analyzer", SimpleNamespace(_extract_shape_info=lambda s: s.info)
    )


def _hole(x=0, y=0, radius=3, lo=0, hi=10, ends=("open", "open")):
    return FaceInfo(
        "Cylinder",
        radius=radius,
        axis=(0, 0, 1),
        center=(x, y, (lo + hi) / 2),
        axial_range=(lo, hi),
        cylinder_side="inner",
        ends=ends,
    )


def _stock(*walls, width=(-20, 20), height=(0, 10), dx=0, lost=0):
    box = SimpleNamespace(
        XMin=-30 + dx, XMax=30 + dx, YMin=width[0], YMax=width[1], ZMin=height[0], ZMax=height[1]
    )
    volume = 60 * (width[1] - width[0]) * (height[1] - height[0]) - lost
    for f in walls:
        if f.axial_range and f.cylinder_side == "inner":
            volume -= math.pi * f.radius**2 * (f.axial_range[1] - f.axial_range[0])
    shape = SimpleNamespace(
        optimalBoundingBox=lambda *_: box,
        Solids=[object()],
        Volume=volume,
        info=ShapeInfo(solids=[SolidInfo(list(walls))]),
    )
    return snapshot_shape(shape)


def _status(before, after, *specs):
    rows = compare_preserved(before, after, list(specs))
    assert rows and all(set(r) == {"source", "kind", "status", "measured"} for r in rows)
    assert all(r["kind"] == "preserve" and r["source"] and r["measured"] for r in rows)
    statuses = {row["status"] for row in rows}
    return "fail" if "fail" in statuses else "unknown" if "unknown" in statuses else "pass"


def test_json_snapshot_order_is_stable_and_compare_is_read_only():
    a, b = _hole(10, radius=1), _hole(-10, radius=2)
    before = _stock(a, b)
    after = _stock(b, a)
    copies = deepcopy((before, after))
    assert json.loads(json.dumps(before, allow_nan=False)) == before
    assert before["holes"] == after["holes"]
    assert before["hole_count"] == 2 and before["holes"][0]["center"] == [-10, 0, 5]
    assert _status(before, after) == "pass"
    assert (before, after) == copies


def test_snapshot_is_stable_across_roundtrip_noise_but_retains_actual_changes():
    first = _stock(_hole(y=1e-14), lost=1e-11)
    assert first == _stock(_hole(y=-1e-14))
    assert first != _stock(_hole(y=0.0002))


@pytest.mark.parametrize("width", [(-25, 25), (-20, 30), (-30, 20)])
def test_width_allows_either_boundary_or_midpoint_anchored(width):
    expected = dict(kind="extent", axis="Y", value=50)
    before = _stock(_hole(10))
    assert _status(before, _stock(_hole(10), width=width), expected) == "pass"
    assert _status(before, _stock(_hole(10), width=width, dx=4), expected) == "fail"
    assert _status(before, _stock(_hole(10), width=(-19, 31)), expected) == "fail"
    assert _status(before, _stock(_hole(12), width=width), expected) == "fail"
    assert _status(before, _stock(width=width), expected) == "fail"


def test_explicit_world_translation_preserves_size_and_relative_bore_location():
    change = dict(kind="center", axis="X", value=7)
    before = _stock(_hole(12))
    assert _status(before, _stock(_hole(19), dx=7), change) == "pass"
    assert _status(before, _stock(_hole(12), dx=7), change) == "fail"
    assert _status(before, _stock(_hole(19), dx=7, width=(-19, 19)), change) == "fail"


def test_thickness_change_tracks_through_and_blind_openings():
    change = dict(kind="max", axis="Z", value=12)
    before = _stock(_hole(-10), _hole(10, lo=5, ends=("closed", "open")))
    after = _stock(
        _hole(-10, hi=12), _hole(10, lo=7, hi=12, ends=("closed", "open")), height=(0, 12)
    )
    assert _status(before, after, change) == "pass"
    changed_depth = _stock(
        _hole(-10, hi=12), _hole(10, lo=6, hi=12, ends=("closed", "open")), height=(0, 12)
    )
    assert _status(before, changed_depth, change) == "fail"


def test_bore_edit_rejects_lost_extra_and_displaced_holes_and_other_cuts():
    change = dict(kind="bore_group", diameter=10, centered=True)
    before = _stock(_hole(), _hole(15))
    assert _status(before, _stock(_hole(radius=5), _hole(15)), change) == "pass"
    assert _status(before, _stock(_hole(radius=5)), change) == "fail"
    assert _status(before, _stock(_hole(radius=5), _hole(15), _hole(-15)), change) == "fail"
    assert _status(before, _stock(_hole(radius=5), _hole(15, radius=5)), change) == "fail"
    assert _status(before, _stock(_hole(radius=5), _hole(14)), change) == "fail"
    assert _status(before, _stock(_hole(radius=5), _hole(15), lost=50), change) == "fail"


def test_unspecified_bore_count_does_not_authorize_all_equal_diameters():
    change = dict(kind="bore_group", diameter=8)
    after = _stock(_hole(-10, radius=4), _hole(10, radius=4))
    one = _stock(_hole(-10, radius=4), _hole(10, radius=3))
    both = _stock(_hole(-10, radius=3), _hole(10, radius=3))
    assert _status(one, after, change) == "pass"
    assert _status(both, after, change) == "unknown"
    assert _status(both, after, dict(change, count=1)) == "fail"
    assert _status(both, after, dict(change, count=2)) == "pass"


def test_changed_extent_does_not_authorize_an_unrelated_cut_in_full_stock():
    change = dict(kind="extent", axis="Y", value=50)
    before = _stock(_hole(-10))
    after = _stock(_hole(-10), width=(-25, 25), lost=48)
    assert _status(before, after, change) == "fail"
    # A preexisting partial profile gives no general law for volume scaling.
    irregular = _stock(_hole(-10), lost=120)
    assert not any("长方体" in r["source"] for r in compare_preserved(irregular, after, [change]))


def test_full_cylinder_only_if_sidewall_spans_stock_and_volume_agrees():
    def cylinder(height, lost=0.0, span=None):
        outer = FaceInfo(
            "Cylinder",
            radius=30,
            axis=(0, 0, 1),
            center=(0, 0, height / 2),
            area=math.tau * 30 * (span or height),
            cylinder_side="outer",
        )
        stock = _stock(outer, _hole(hi=height), width=(-30, 30), height=(0, height))
        stock["volume"] = math.pi * (30**2 - 3**2) * height - lost
        return stock

    change = dict(kind="extent", axis="Z", value=12)
    before = cylinder(10)
    assert before["full_cylinder_axis"] == "Z"
    assert _status(before, cylinder(12), change) == "pass"
    assert _status(before, cylinder(12, lost=8), change) == "fail"
    assert _status(before, cylinder(12, span=5), change) == "unknown"
    assert cylinder(10, span=5)["full_cylinder_axis"] is None


def test_blind_depth_edit_retains_opening_and_disallows_changing_other_radii():
    change = dict(kind="bore_group", depth=7)
    before = _stock(_hole(lo=6, ends=("closed", "open")))
    assert _status(before, _stock(_hole(lo=3, ends=("closed", "open"))), change) == "pass"
    assert _status(before, _stock(_hole(hi=7, ends=("open", "closed"))), change) == "fail"
    assert _status(before, _stock(_hole(radius=2, lo=3, ends=("closed", "open"))), change) == "fail"


def test_counterbore_is_one_hole_and_preserves_shoulders():
    def sample(r, shoulder):
        return _stock(
            _hole(radius=r, hi=7, ends=("open", "unknown")),
            _hole(radius=shoulder, lo=7, ends=("unknown", "open")),
        )

    change = dict(kind="bore_group", diameter=6)
    before = sample(2, 5)
    assert before["hole_count"] == 1
    assert _status(before, sample(3, 5), change) == "pass"
    assert _status(before, sample(3, 6), change) == "fail"


def test_unsupported_features_never_prove_preservation():
    for face in (FaceInfo("Cylinder"), _hole(ends=("unknown", "open")), FaceInfo("BSplineSurface")):
        after = _stock(face)
        assert after["unsupported"]
        assert _status(_stock(), after) == "unknown"
        after["solid_count"] = 2
        assert _status(_stock(), after) == "fail"
    assert _status(_stock(), _stock(), dict(kind="unknown")) == "unknown"


def test_outer_diameter_keeps_axis_and_axial_bounds():
    old = _stock()
    old["outer"] = [{"axis": "Z", "diameter": 60}]
    old["bounds"]["Y"] = [-30, 30]
    new = deepcopy(old)
    new["bounds"].update(X=[-40, 40], Y=[-40, 40])
    change = dict(kind="outer_diameter", value=80)
    assert _status(old, new, change) == "pass"
    new["bounds"]["Y"] = [-39, 41]
    assert _status(old, new, change) == "fail"


def test_named_positions_limit_resize_and_insert_without_unlocking_motion():
    first, second = _hole(-10), _hole(10)
    before = _stock(first, second)
    spec = dict(kind="bore_group", axis="Z", positions=[{"X": -10, "Y": 0}], diameter=8)
    assert _status(before, _stock(_hole(-10, radius=4), second), spec) == "pass"
    assert _status(before, _stock(first, _hole(10, radius=4)), spec) == "fail"
    shifted = dict(spec, positions=[{"X": -11, "Y": 0}])
    assert _status(before, _stock(_hole(-11, radius=4), second), shifted) == "fail"
    move = dict(kind="bore_group", axis="Z", positions=shifted["positions"])
    assert _status(before, _stock(_hole(-11), second), move) == "pass"
    both = dict(move, positions=[{"X": 10, "Y": 0}, {"X": -10, "Y": 0}])
    rows = compare_preserved(_stock(), before, [both], operation="insert")
    assert all(r["status"] == "pass" for r in rows)
    rows = compare_preserved(before, _stock(), [both], operation="remove")
    assert all(r["status"] == "pass" for r in rows)


def test_a_passage_selector_is_not_permission_to_convert_another_bore():
    blind = _hole(-10, radius=2, lo=5, ends=("closed", "open"))
    before = _stock(blind, _hole(10))
    wrong = _stock(blind, _hole(10, radius=4, lo=5, ends=("closed", "open")))
    spec = dict(kind="bore_group", through=False, diameter=8)
    assert _status(before, wrong, spec) == "fail"
    rows = compare_preserved(before, wrong, [spec], bore_resize=(0, "diameter"))
    assert any(r["status"] == "fail" for r in rows)


def test_irregular_stock_does_not_get_implicit_clearance_to_lose_its_cutout():
    assert _status(_stock(lost=120), _stock(width=(-25, 25)),
                   dict(kind="extent", axis="Y", value=50)) == "unknown"


def test_steering_before_first_tool_rechecks_protection_and_output_identity():
    from agent.design_review import DesignReview

    baseline = dict(target="Doc.Body", identity="uid:1",
                    snapshot=_stock(_hole(lo=5, ends=("closed", "open"))))
    live = dict(baseline)

    def measure(target, specs):
        return target, [dict(status="pass", measured="target width") for _ in specs]

    review = DesignReview("把宽改为44", measure, capture=lambda *_: live.copy(),
                          previous={**baseline, "constraints": []})
    assert review.target is None and not review.preserve
    review.steer("只把宽改为50，盲孔保持不变")
    assert review.preserve
    live.update(snapshot=_stock(_hole(7, radius=4, lo=2, ends=("closed", "open")), width=(-25, 25)))
    result = review.candidate("Doc.Body")
    assert any(r["status"] == "fail" and r["kind"] == "preserve" for r in result["rows"])
    live.update(snapshot=_stock(_hole(lo=5, ends=("closed", "open")), width=(-25, 25)))
    assert review.candidate("Doc.Body") is None
    live.update(target="Doc.Other", identity="uid:2")
    result = review.candidate("Doc.Other")
    assert any(r["source"] == "目标对象版本" and r["status"] == "fail" for r in result["rows"])
