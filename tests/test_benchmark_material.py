"""Error handling and units of the independent material comparison.

The eight real-kernel geometry pairs are in scripts/verify_benchmark_material.py.
"""
import math

import pytest

from scripts import benchmark_material as oracle


class _Solid:
    ShapeType = "Solid"

    def __init__(self, volume, delta=None):
        self.Volume = volume
        self.Solids = [self]
        self.delta = delta

    def copy(self):
        return _Solid(self.Volume, self.delta)

    def isNull(self):
        return False

    def isValid(self):
        return True

    def check(self, strict):
        assert strict

    def cut(self, tool):
        if isinstance(self.delta, Exception):
            raise self.delta
        if self.delta == 0:
            return _Empty(_Empty())
        return _Solid(self.delta)


class _Empty(_Solid):
    ShapeType = "Compound"

    def __init__(self, *children):
        super().__init__(0)
        self.children = children

    def childShapes(self):
        return self.children

    def check(self, strict):
        raise ValueError("OCC BOPCheck does not accept empty shapes")


def _measure(monkeypatch, expected, actual, analytic=None):
    if analytic is None:
        analytic = expected.Volume
    monkeypatch.setattr(oracle, "_reference", lambda *_: (expected, analytic))
    return oracle.check_material(actual, "offset_pair_revision", 1)


@pytest.mark.parametrize("case,turn", [
    ("unknown", 1), ("negative_x_sleeve", 2), ("offset_pair_revision", 0),
    ("deepen_eccentric_bore", 3), ("reversed_section", True), ("offset_recess", 1.0), ([], 1),
])
def test_uncovered_cases_never_use_a_fallback_reference(case, turn):
    assert oracle.check_material(None, case, turn) == {
        "status": "not_applicable", "missing_mm3": None, "extra_mm3": None,
    }


@pytest.mark.parametrize("case,turn", [
    ("negative_x_sleeve", 1), ("offset_recess", 1), ("side_drilled_angle", 1),
    ("deepen_eccentric_bore", 1), ("deepen_eccentric_bore", 2),
    ("offset_pair_revision", 1), ("offset_pair_revision", 2), ("reversed_section", 1),
])
def test_no_candidate_is_unknown_even_for_a_supported_turn(case, turn):
    assert oracle.check_material(None, case, turn) == {
        "status": "unknown", "missing_mm3": None, "extra_mm3": None,
    }


@pytest.mark.parametrize("fraction,status", [(0, "match"), (0.49, "match"), (0.51, "mismatch"), (10, "mismatch")])
def test_equal_volumes_cannot_cancel_relocated_material(monkeypatch, fraction, status):
    moved = fraction * oracle.MATERIAL_TOLERANCE_MM3
    result = _measure(monkeypatch, _Solid(50, moved), _Solid(50, moved))
    assert result == {"status": status, "missing_mm3": moved, "extra_mm3": moved}


@pytest.mark.parametrize("missing,extra", [(4, 0), (0, 2), (7, 4)])
def test_reference_minus_candidate_has_the_missing_sign(monkeypatch, missing, extra):
    result = _measure(monkeypatch, _Solid(30, missing), _Solid(30 - missing + extra, extra))
    assert result == {"status": "mismatch", "missing_mm3": missing, "extra_mm3": extra}


@pytest.mark.parametrize("reference,candidate,analytic", [
    (_Solid(4, 0), _Solid(4, 0), 5),  # Construction disagrees with the analytic check.
    (_Solid(4, 0), _Solid(4, 0), math.nan),
    (_Solid(4, 0), _Solid(5, 0), 4),  # An impossible pair of empty differences.
    (_Solid(4, 5), _Solid(4, 5), 4),
    (_Solid(4, 0), _Solid(4, math.nan), 4),
    (_Solid(4, 0), _Solid(math.inf, 0), 4),
    (_Solid(4, -1), _Solid(4, -1), 4),
    (_Solid(4, RuntimeError("untrusted text")), _Solid(4, 0), 4),
    (_Solid(4, 0), _Solid(4, ValueError("untrusted text")), 4),
    (_Solid(4, 0), _Empty(), 4),
])
def test_broken_or_unverifiable_boolean_is_not_a_match(monkeypatch, reference, candidate, analytic):
    assert _measure(monkeypatch, reference, candidate, analytic) == {
        "status": "unknown", "missing_mm3": None, "extra_mm3": None,
    }


@pytest.mark.parametrize("failure", ["isNull", "isValid", "check"])
def test_invalid_kernel_inputs_never_reach_subtraction(monkeypatch, failure):
    reference = _Solid(4, 0)
    if failure == "check":
        def invalid(strict):
            raise ValueError("Strict BOP self-intersection failure")
        reference.check = invalid
    else:
        setattr(reference, failure, lambda: failure == "isNull")
    assert _measure(monkeypatch, reference, _Solid(4, 0))["status"] == "unknown"
