"""Reopen local synthetic BREP evidence after scoring. Does not call the agent or provider."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import tempfile


def _evidence(folder, ordinal, stage, row, load_shape, check, directions=None):
    """Use the host's ordinal and digest, never a file name from the report."""
    if not row:
        return {"status": "not_run"}
    if row.get("skipped"):
        return {"status": "skipped"}
    if stage == "first" and row.get("first_outcome") not in ("matched", "mismatch", "unmeasurable"):
        return {"status": "not_committed"}
    if not row.get("commits"):
        return {"status": "not_committed"}
    path = folder / f"{ordinal:03d}-{stage}.brep"
    try:
        digest = row["geometry_sha256"][stage]
        if not path.is_file() or path.is_symlink():
            return {"status": "missing_evidence"}
        raw = path.read_bytes()
        if digest != hashlib.sha256(raw).hexdigest():
            return {"status": "digest_mismatch"}
        shape = load_shape(raw)
        if directions:
            if __package__:
                from .benchmark_material import check_sections
            else:
                from benchmark_material import check_sections
            return check_sections(shape, directions)
        result = check(shape, row["id"], row["turn"])
        status = result.get("status")
        if status not in ("match", "mismatch"):
            return {"status": "unknown"}
        missing, extra = result["missing_mm3"], result["extra_mm3"]
        if not all(type(n) in (int, float) and math.isfinite(n) and n >= 0 for n in (missing, extra)):
            return {"status": "unknown"}
        return {"status": status, "missing_mm3": missing, "extra_mm3": extra,
                "sample_matched": row.get(stage + "_match") is True}
    except Exception:
        return {"status": "unknown"}


def audit(report, folder, cases, load_shape, check, tolerance):
    if __package__:
        from .benchmark_cad import _suite_info, select_cases
    else:
        from benchmark_cad import _suite_info, select_cases
    suite = report.get("suite")
    cases = select_cases(cases, report.get("selected_case"))
    info = _suite_info(suite, cases)
    if (suite not in ("fresh", "holdout", "transfer", "spatial", "relations") or report.get("mode") not in ("scripted", "online")
            or report.get("report_version") != 3 or any(info[k] != report.get(k)
                for k in ("cases_id", "cases_id_version", "expected_turns", "expected_preserve_edits"))):
        raise ValueError("Unrecognized reference set")
    rows = report["rows"]
    roster = [(case["id"], i + 1) for case in cases for i in range(len(case["turns"]))]
    if [(r["id"], r["turn"]) for r in rows] != roster[:len(rows)]:
        raise ValueError("Unexpected task order")
    stages = ("first", "final")
    audited = []
    relations = [t["expected"].get("from_origin") for c in cases for t in c["turns"]]
    for i, (case_id, turn) in enumerate(roster):
        row = rows[i] if i < len(rows) else None
        record = {stage: _evidence(folder, i + 1, stage, row, load_shape, check, relations[i]) for stage in stages}
        audited.append(dict(id=case_id, turn=turn, **record))
    counts = {stage: dict(Counter(r[stage]["status"] for r in audited)) for stage in stages}
    return {
        "suite": suite, "cases_id": info["cases_id"], "mode": report["mode"],
        "scheduled": len(roster), "tolerance_mm3": tolerance, "summary": counts, "rows": audited,
    }


def main():
    if not sys.flags.isolated:
        raise SystemExit("Run using FreeCAD Python -I -B -X utf8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--geometry-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists() or not args.output.parent.is_dir():
        parser.error("Choose a new output file in an existing folder.")
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from cad_benchmark_cases import FRESH_CASES, HOLDOUT_CASES, TRANSFER_CASES, SPATIAL_CASES, RELATION_CASES
    from benchmark_material import MATERIAL_TOLERANCE_MM3, check_material
    report = json.loads(args.report.read_text(encoding="utf8"))
    with tempfile.TemporaryDirectory(prefix="cadagent_evidence_", ignore_cleanup_errors=True) as root:
        for key in ("FREECAD_USER_HOME", "FREECAD_USER_DATA", "FREECAD_USER_TEMP", "CADAGENT_DATA_DIR"):
            os.environ[key] = root
        import FreeCAD
        import Part
        if FreeCAD.GuiUp or FreeCAD.listDocuments() or list(FreeCAD.Version()[:3]) != report.get("freecad"):
            raise SystemExit("Use a fresh interpreter of the original FreeCAD version.")

        def load_shape(raw):
            shape = Part.Shape()
            shape.importBrepFromString(raw.decode("utf8"))
            return shape

        cases = {"holdout": HOLDOUT_CASES, "fresh": FRESH_CASES,
                 "transfer": TRANSFER_CASES, "spatial": SPATIAL_CASES,
                 "relations": RELATION_CASES}.get(report.get("suite"), ())
        result = audit(report, args.geometry_dir, cases, load_shape, check_material, MATERIAL_TOLERANCE_MM3)
        result["freecad"] = list(FreeCAD.Version()[:3])
        result["reference_sha256"] = hashlib.sha256(Path(__file__).with_name("benchmark_material.py").read_bytes()).hexdigest()
        result["report_sha256"] = hashlib.sha256(args.report.read_bytes()).hexdigest()
        with args.output.open("x", encoding="utf8") as out:
            json.dump(result, out, indent=2, allow_nan=False)
            out.write("\n")
        print(json.dumps(result["summary"]))
        final = result["summary"]["final"]
        if final.get("match", 0) + final.get("relations_match", 0) != result["scheduled"]:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
