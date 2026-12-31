"""Reopen paired section runs and rescore every published BREP without the plugin.

Run from FreeCAD's isolated Python with a local directory containing
<case>-baseline and <case>-candidate. No provider connection or replay.
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path
import argparse
import hashlib
import json
import math
import os
import sys
import tempfile

BASE = "a3f45b8d86611c38c021a30046f33305c4a7ca78"
VERSIONS = ("baseline", "candidate")


def require(condition, what):
    if not condition:
        raise ValueError("Inconsistent evaluation evidence: " + what)


def _read(folder, filename, digest):
    import Part

    path = folder / filename
    require(hashlib.sha256(path.read_bytes()).hexdigest() == digest, filename)
    shape = Part.read(str(path))
    require(not shape.isNull() and shape.isValid() and shape.Solids, filename)
    shape.check(True)
    return shape


def envelope_voids(shape):
    """Describe the missing solids on disk. Bounds alone never prove a bore or passage."""
    import FreeCAD as App
    import Part
    from section_oracle import _bounds, _box, _near, _same

    stock = _bounds(shape)
    envelope = _box(stock)
    spaces = envelope.cut(shape)
    require(not spaces.isNull() and spaces.isValid() and
            math.isclose(shape.Volume + spaces.Volume, envelope.Volume, rel_tol=0, abs_tol=1e-6),
            "material accounting")
    rows = []
    for solid in spaces.Solids:
        low, spans = _bounds(solid)
        row = dict(min_mm=low, size_mm=spans, volume_mm3=solid.Volume, shape="unclassified")
        if _same(solid, _box((low, spans))):
            row["shape"] = "rectangular"
        else:
            for axis in range(3):
                a, b = [i for i in range(3) if i != axis]
                if not _near(spans[a], spans[b]):
                    continue
                base = list(low)
                for i in (a, b):
                    base[i] += spans[i]/2
                unit = [float(i == axis) for i in range(3)]
                tool = Part.makeCylinder(spans[a]/2, spans[axis], App.Vector(*base), App.Vector(*unit))
                if _same(solid, tool):
                    full = _near(stock[0][axis], low[axis]) and _near(stock[1][axis], spans[axis])
                    row.update(shape="cylinder", axis="XYZ"[axis], start_mm=base, diameter_mm=spans[a],
                               through_envelope=full)
                    break
        rows.append(row)
    return sorted(rows, key=lambda r: r["min_mm"])


def _audit_turn(case, index, row, folder, prior):
    from section_oracle import _bounds, _same, assess

    require(row["turn"] == index and row["id"] == case["id"], "turn")
    if row.get("skipped"):
        require(index == 2 and prior is None and row["skipped"] == "no_valid_base", "skip")
        return None, dict(id=case["id"], turn=index, outcome="skipped")
    require(index == 1 or prior is not None, "missing valid base")
    require(0 <= row["calls"] <= 5 and row["commits"] == row["events"].count("committed"), "counters")
    result = dict(id=case["id"], turn=index, calls=row["calls"], outcome=row["outcome"],
                  commits=row["commits"], agent_success=row["agent_success"], seconds=row["seconds"],
                  stop=row["stop_reason"], first=row.get("first_outcome"), rejected=row.get("rejections", []),
                  trial=bool(row.get("section_trial")), local="local_edit" in row["events"],
                  reported=row["usage_reported_calls"], tokens=row.get("tokens"))
    prepared = row.get("prepared_differences", [])
    if not row["commits"]:
        require(not row.get("geometry_sha256") and row["final_match"] is None, "unexpected shape")
        result.update(unchanged_at_runtime=row.get("unchanged"),
                      matching_private_candidate=any(not issues for issues in prepared))
        return None, result
    require(row["outcome"] in ("matched", "mismatch") and
            (row["outcome"] == "matched") is row["final_match"], "published outcome")
    issues = row["commit_differences"]
    require(len(issues) == row["commits"] and not row.get("archive_errors"), "incomplete archive")
    expected = case, index, prior
    digests = row["geometry_sha256"]
    early = last = None
    for n, recorded in enumerate(issues, 1):
        stage = f"published-{n}"
        last = _read(folder, f"{index:03d}-{stage}.brep", digests[stage])
        require(assess(last, expected) == recorded, "published score")
        if n == 1:
            early = last
    if "first" in digests:
        shape = _read(folder, f"{index:03d}-first.brep", digests["first"])
        require(_same(shape, early) and (not assess(shape, expected)) is row["first_match"], "first")
    final = _read(folder, f"{index:03d}-final.brep", digests["final"])
    require(_same(last, final), "last publication")
    found = assess(final, expected)
    require(found == row["differences"] and (not found) is row["final_match"], "final score")
    require(math.isclose(row["volume_mm3"], final.Volume, rel_tol=0, abs_tol=1e-6), "volume")
    result.update(match=not found, issues=found, material_misses=sum(bool(x) for x in issues),
                  solids=len(final.Solids), min_and_size_mm=_bounds(final), volume_mm3=final.Volume,
                  envelope_voids=envelope_voids(final),
                  criterion="free_dimensions" if index == 1 and "stock" not in case else "full_material")
    return (None if found else final), result


def summarize(rows):
    active = [r for r in rows if r["outcome"] != "skipped"]
    return dict(scheduled=len(rows), started=len(active), skipped=len(rows)-len(active),
                outcomes=dict(Counter(r["outcome"] for r in rows)),
                first_matched=sum(r.get("first") == "matched" for r in active),
                creations=sum(r["turn"] == 1 and bool(r.get("match")) for r in active),
                attempted_edits=sum(r["turn"] == 2 for r in active),
                edits=sum(r["turn"] == 2 and bool(r.get("match")) for r in active),
                commits=sum(r["commits"] for r in active),
                wrong_commits=sum(r.get("material_misses", 0) for r in active),
                wrong_final=sum(r.get("match") is False for r in active),
                matching_unpublished=sum(bool(r.get("matching_private_candidate")) for r in active),
                success=sum(r["agent_success"] for r in active),
                success_without_match=sum(r["agent_success"] and not r.get("match") for r in active),
                no_commit=sum(not r["commits"] for r in active),
                unchanged_on_no_commit=sum(r.get("unchanged_at_runtime") is True for r in active),
                local_edits=sum(r["local"] for r in active), trials=sum(r["trial"] for r in active),
                calls=sum(r["calls"] for r in active), usage_reports=sum(r["reported"] for r in active),
                tokens_reported=sum(r["tokens"] or 0 for r in active),
                seconds=round(sum(r["seconds"] for r in active), 2))


def audit(directory):
    from section_holdout import CASES

    versions, shared = {}, set()
    suite = hashlib.sha256(json.dumps(CASES, sort_keys=True).encode()).hexdigest()
    for version in VERSIONS:
        rows, backends = [], set()
        for case in CASES:
            folder = directory / (case["id"]+"-"+version)
            data = json.loads((folder/"result.json").read_text(encoding="utf8"))
            require(data["mode"] == "online" and len(data["rows"]) == 2 and data["max_calls"] == 5, "protocol")
            require(data["base"] == (BASE if version == "baseline" else None), "base commit")
            shared.add((data["suite"], data["evaluator"], tuple(data["freecad"])))
            backends.add(data["backend"])
            prior = None
            for index, row in enumerate(data["rows"], 1):
                prior, result = _audit_turn(case, index, row, folder, prior)
                rows.append(result)
        require(len(backends) == 1, "backend changed within a version")
        versions[version] = dict(backend=backends.pop(), summary=summarize(rows), turns=rows)
    require(len(shared) == 1, "different evaluator or suite")
    digest, evaluator, version = shared.pop()
    require(versions["baseline"]["backend"] != versions["candidate"]["backend"], "identical backends")
    require(digest == suite[:16], "suite hash")
    return dict(freecad=version, cases=digest, evaluator=evaluator, versions=versions)


def main():
    if not sys.flags.isolated:
        raise SystemExit("Use isolated FreeCAD Python")
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    with tempfile.TemporaryDirectory(prefix="section_audit_", ignore_cleanup_errors=True) as tmp:
        for key in ("FREECAD_USER_HOME", "FREECAD_USER_DATA", "FREECAD_USER_TEMP", "CADAGENT_DATA_DIR"):
            os.environ[key] = tmp
        import FreeCAD as App
        if App.GuiUp or App.listDocuments() or not Path(App.getUserAppDataDir()).resolve().is_relative_to(Path(tmp).resolve()):
            raise SystemExit("Use a clean isolated process")
        result = audit(args.directory)
        require(tuple(App.Version()[:3]) == result["freecad"], "FreeCAD version")
        if args.output:
            with args.output.open("x", encoding="utf8") as stream:
                json.dump(result, stream, indent=2, allow_nan=False)
        for label, data in result["versions"].items():
            print(label, data["summary"])


if __name__ == "__main__":
    main()
