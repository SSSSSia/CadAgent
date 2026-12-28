"""The benchmark oracle needs no workbench, model, GUI or project configuration."""

import json
import math
import sys
from types import SimpleNamespace

import pytest

from scripts.cad_benchmark_cases import CASES, HOLDOUT_CASES, assess


@pytest.fixture(autouse=True)
def _vector(monkeypatch):
    monkeypatch.setitem(sys.modules, "FreeCAD", SimpleNamespace(Vector=lambda *xyz: xyz))


def _shape(expected, contains):
    names = ("XMin", "YMin", "ZMin", "XMax", "YMax", "ZMax")
    box = SimpleNamespace(**dict(zip(names, expected["bounds"], strict=True)))
    return SimpleNamespace(
        isNull=lambda: False,
        isValid=lambda: True,
        Solids=[object()],
        Volume=expected["volume"],
        Area=expected["area"],
        optimalBoundingBox=lambda mesh, tolerance: box,
        isInside=lambda point, tolerance, boundary: contains(*point),
    )


def _turn(case_id, index=0):
    return next(c["turns"][index] for c in (*CASES, *HOLDOUT_CASES) if c["id"] == case_id)


def test_turns_are_self_contained_and_serializable():
    assert len({case["id"] for case in CASES}) == len(CASES) == 4
    assert sorted(len(case["turns"]) for case in CASES) == [1, 1, 1, 2]
    assert len(HOLDOUT_CASES) >= 4
    ids = [case["id"] for case in (*CASES, *HOLDOUT_CASES)]
    assert len(ids) == len(set(ids))
    for case in (*CASES, *HOLDOUT_CASES):
        for turn in case["turns"]:
            assert json.loads(json.dumps(turn, allow_nan=False)) == turn
            assert turn["prompt"] and "cq_show" not in turn["prompt"]
            assert isinstance(turn["proposal"], list) and turn["proposal"]
            for item in turn["proposal"]:
                assert item["source"] and item["source"] in turn["prompt"]
                assert item.keys() <= {"source", "kind", "axis", "value", "diameter", "centered",
                                       "through", "depth", "count"}
                assert item["kind"] in {"outer_diameter", "bore_group", "solid_count",
                                        "unknown", "extent", "center"}
            assert "cq_show(" in turn["fixture"]
            compile(turn["fixture"], case["id"], "exec")
            assert turn["expected"]["inside"] and turn["expected"]["outside"]


def test_oracle_detects_mirrored_bore_with_identical_scalar_metrics():
    expected = _turn("blind_bore")["expected"]

    def sample(cx):
        return _shape(expected, lambda x, y, z: z < 9 or math.hypot(x - cx, y + 6) > 6)

    assert assess(sample(12), expected) == []
    errors = assess(sample(-12), expected)
    assert errors and all("世界坐标" in error for error in errors)


def test_oracle_checks_floor_and_opening_of_blind_hole():
    expected = _turn("blind_bore")["expected"]
    through = _shape(expected, lambda x, y, z: math.hypot(x - 12, y + 6) > 6)
    assert any("缺少材料" in e and "8.8" in e for e in assess(through, expected))
    closed = _shape(expected, lambda x, y, z: True)
    assert any("多余材料" in e for e in assess(closed, expected))


def test_boss_probes_cover_both_sides_of_the_union():
    expected = _turn("stepped_boss")["expected"]

    def contains(x, y, z):
        radius = math.hypot(x - 14, y - 3)
        return radius > 4 and (z < 8 or radius < 11)

    assert assess(_shape(expected, contains), expected) == []
    uncut_plate = _shape(expected, lambda x, y, z: z < 8 or contains(x, y, z))
    assert any("多余材料" in e and "0.2" in e for e in assess(uncut_plate, expected))


def test_missing_invalid_and_multiple_solids_and_all_world_bounds():
    expected = _turn("offset_cylinder")["expected"]
    assert assess(None, expected)
    assert assess(SimpleNamespace(isNull=lambda: True), expected)
    bad = _shape(expected, lambda x, y, z: math.hypot(x - 12, z + 4) < 13)
    assert assess(bad, expected) == []
    bad.Solids.append(object())
    bad.Volume += 1.0
    bad.Area -= 0.001
    box = bad.optimalBoundingBox(False, False)
    for key in vars(box):
        setattr(box, key, getattr(box, key) + 4)
    assert len(assess(bad, expected)) == 9
    bad.isValid = lambda: False
    assert any("有效性" in e for e in assess(bad, expected))


def test_second_turn_detects_stale_width_and_regenerated_hole_positions():
    old = _turn("resize_plate")["expected"]
    new = _turn("resize_plate", 1)["expected"]
    assert new["volume"] - old["volume"] == pytest.approx(80 * 12 * (54 - 36))

    def plate(ref, spacing):
        def contains(x, y, z):
            return (
                abs(y + 9) < ref["bounds"][4] + 9
                and math.hypot(abs(x - 18) - spacing / 2, y + 9) > 4
            )

        return _shape(ref, contains)

    assert assess(plate(old, 48), old) == []
    assert assess(plate(new, 48), new) == []
    assert any("YMin" in e for e in assess(plate(old, 48), new))
    assert any("多余材料" in e for e in assess(plate(new, 40), new))


def test_original_cylinder_no_longer_forces_unknown_endpoint_coverage():
    assert all(p["kind"] != "unknown" for p in _turn("offset_cylinder")["proposal"])


def test_holdout_sleeve_requires_negative_direction_and_a_clear_bore():
    expected = _turn("negative_x_sleeve")["expected"]
    assert expected["bounds"][::3] == [-5 - 32, -5]
    tube = _shape(expected, lambda x, y, z: -37 < x < -5 and 7 < math.hypot(y - 16, z - 7) < 12)
    assert assess(tube, expected) == []
    capped = _shape(expected, lambda x, y, z: x < -36 or 7 < math.hypot(y - 16, z - 7) < 12)
    assert any("多余材料" in e for e in assess(capped, expected))


def test_holdout_pocket_distinguishes_a_shift_and_a_missing_floor():
    expected = _turn("offset_recess")["expected"]

    def pocket(x0, floor):
        return _shape(expected, lambda x, y, z: z < floor or not (x0 < x < x0 + 18 and 23 < y < 37))

    assert assess(pocket(-27, -6), expected) == []
    assert any("多余材料" in e for e in assess(pocket(-26, -6), expected))
    assert any("缺少材料" in e for e in assess(pocket(-27, -17), expected))


def test_holdout_bracket_checks_the_side_bore_and_negative_space():
    expected = _turn("side_drilled_angle")["expected"]

    def material(x, y, z):
        return (z < 11 or x < 11) and math.hypot(x - 7.5, z - 29) > 2

    assert assess(_shape(expected, material), expected) == []
    for wrong in (lambda x, y, z: y > 2 or material(x, y, z),
                  lambda x, y, z: x > 11 or material(x, y, z)):
        assert any("多余材料" in e for e in assess(_shape(expected, wrong), expected))


def test_holdout_edit_requires_changed_depth_and_preserved_position():
    before = _turn("deepen_eccentric_bore")["expected"]
    after = _turn("deepen_eccentric_bore", 1)["expected"]
    assert before["bounds"] == after["bounds"]
    assert before["volume"] - after["volume"] == pytest.approx(math.pi * 5**2 * (15 - 8))

    def sample(ref, depth, center):
        def material(x, y, z):
            return math.hypot(x + 20, y + 6) < 18 and (
                z < 30 - depth or math.hypot(x - center, y + 10) > 5
            )
        return _shape(ref, material)

    assert assess(sample(before, 8, -13), before) == []
    assert assess(sample(after, 15, -13), after) == []
    assert any("多余材料" in e for e in assess(sample(after, 8, -13), after))
    assert any("世界坐标" in e for e in assess(sample(after, 15, -27), after))
