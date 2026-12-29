"""Independent reference sampling, target verification and unsafe negative controls."""
from __future__ import annotations

from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch


def run_reference_points(report):
    import Part
    from FreeCAD import Vector
    from agent.feature_model import check_targets
    from agent.intent_review import IntentReview
    from core.feature_plan import FeatureError
    from core.material_checks import material_reference
    from core.reference_points import reference_points
    from core.spatial_checks import measure_checks

    base = dict(type="box", low=[-20, -14, 6], high=[32, 18, 42])
    first = dict(type="box", low=[-9, -7, 11], high=[7, 10, 34], operation="cut")
    second = dict(type="box", low=[12, 0, 12], high=[18, 7, 24], operation="cut")
    material = dict(kind="material", regions=[base, first], source="material")
    sealed = [dict(kind="sealed_void")]
    original = material_reference(material, [])
    single = reference_points([material], sealed)
    assert single == [dict(kind="sealed_void", at=[-1, 1.5, 22.5])]
    assert not reference_points([dict(material, regions=[base, first, second])], sealed)
    assert not reference_points([dict(material, inherited=True)], sealed)
    assert not reference_points([material, dict(kind="unknown")], sealed)
    assert not reference_points([material, dict(kind="solid_count", value=2)], sealed)
    assert not reference_points([material], sealed + [dict(kind="separated")])
    with patch("core.reference_points.material_reference", side_effect=ValueError):
        assert not reference_points([material], sealed)

    # Translate only the cavity. Both points and volumes still agree. The
    # full reference check must reject the resulting difference of material.
    shifted = Part.makeBox(52, 32, 36, Vector(-20, -14, 6)).cut(
        Part.makeBox(16, 17, 23, Vector(-8.99, -7, 11)))
    assert abs(shifted.Volume-original.Volume) < 1e-6
    assert measure_checks(shifted, single)[0]["status"] == "pass"
    review = SimpleNamespace(requirements=SimpleNamespace(rows=[material]))
    intent = IntentReview("Create an enclosed cavity", reference_rows=review.requirements.rows)
    assert intent.anchors == single and not intent.brief
    intent.bind(dict(plan={}, intent=dict(assumptions=[], solids=1)), review)
    assert intent.using_reference and not intent.readings
    assert not intent.check(shifted)
    assert intent.report()["intent"]["reference_points"]
    check_targets(original, review, "out", require_material=True)

    def expect_error(shape, code):
        try:
            check_targets(shape, review, "out", require_material=True)
        except FeatureError as exc:
            assert exc.diagnostic["code"] == code
        else:
            raise AssertionError("Missing or differing user reference was accepted")

    expect_error(shifted, "target_mismatch")
    with patch("core.design_checks.measure_requirements", return_value=[dict(status="unknown", measured="uncertain")]):
        expect_error(original, "measurement_unavailable")
    review.requirements.rows = []
    expect_error(original, "measurement_unavailable")
    report(True, "Reference points before modeling, ambiguous cavities refused, 0.01 mm internal shift rejected")

    # A connected sample pair is meaningful only on one proven solid.
    sources = [base, dict(type="box", low=[32, -2, 12], high=[45, 4, 18])]
    required = [dict(kind="connected")]
    pair, = reference_points([dict(material, regions=sources)], required)
    assert pair["at"] != pair["to"] and pair["kind"] == "connected"
    separate = deepcopy(sources)
    separate[-1]["low"][0] += 1
    assert not reference_points([dict(material, regions=separate)], required)
    report(True, "Independent material reference selects a connected pair, rejects detached sources")
