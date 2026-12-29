"""A directional comparison cannot promote an ordinary tap test to a volume audit."""
from __future__ import annotations

import hashlib
import json

import pytest

from scripts.benchmark_cad import _suite_info
from scripts.cad_benchmark_cases import SPATIAL_CASES
from scripts.compare_cad_runs import ReportError, compare_runs


def directional_pair():
    info = _suite_info("spatial", SPATIAL_CASES)
    head = dict(mode="online", freecad=["1", "1", "1"], suite="spatial", cases_id=info["cases_id"])
    report = dict(info, **head, report_version=3, max_calls_per_turn=5, rows=[])
    audit = dict(head, scheduled=3, tolerance_mm3=.0001, reference_sha256="f"*64, rows=[])
    for case in SPATIAL_CASES:
        key = dict(id=case["id"], turn=1)
        report["rows"].append(dict(key, agent_success=True, first_match=True, final_match=True, calls=1,
                                   attempts=1, commits=1, first_outcome="matched"))
        spec = case["turns"][0]["expected"].get("from_origin")
        if spec:
            lengths = {spec["clear"]: 0, **dict.fromkeys(spec["walls"], 3.0)}
            reading = dict(status="relations_match", material_lengths_mm=lengths)
        else:
            reading = dict(status="match", missing_mm3=0, extra_mm3=0, sample_matched=True)
        audit["rows"].append(dict(key, first=reading.copy(), final=reading.copy()))
    raw = json.dumps(report).encode("utf8")
    audit["report_sha256"] = hashlib.sha256(raw).hexdigest()
    return raw, audit


def test_directional_score_distinguishes_whole_material_from_six_rays():
    raw, audit = directional_pair()
    result = compare_runs(raw, raw, before_material=audit)["before"]["material"]
    assert result["final"]["relations_match"] == 1 and result["final"]["match"] == 2
    assert result["final"]["agreed"] == 3 and result["final"]["agreed_rate"] == 1
    assert result["final"]["material_scheduled"] == 2 and result["final"]["relations_scheduled"] == 1
    audit["rows"][0]["final"] = dict(status="relations_mismatch")
    partial = compare_runs(raw, raw, after_material=audit)["after"]["material"]["final"]
    assert partial["spot_check_false_positive"] == 1 and partial["agreed_rate"] == 2/3


@pytest.mark.parametrize("fault", ["omit", "wall", "air", "nan", "bool", "swap", "order", "sample"])
def test_directional_evidence_is_bound_to_all_axes_and_only_the_designated_task(fault):
    raw, audit = directional_pair()
    first = audit["rows"][0]["final"]
    spans = first["material_lengths_mm"]
    if fault == "omit":
        del spans["+X"]
    elif fault == "swap":
        audit["rows"][1]["first"] = first
    elif fault == "order":
        audit["rows"].reverse()
    elif fault == "sample":
        audit["rows"][0]["first"] = audit["rows"][1]["first"]
    else:
        spans["-Y" if fault == "air" else "+Y"] = dict(wall=0, air=.1, nan=float("nan"), bool=True)[fault]
    with pytest.raises(ReportError):
        compare_runs(raw, raw, before_material=audit)
