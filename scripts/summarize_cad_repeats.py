"""Aggregate complete online campaigns from anonymous reports and bound BREP audits.

Keep interruptions, unknowns and dependent skips in the denominator. Never
count the same request history twice. No provider access or model text.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re
import sys

if __package__:
    from . import compare_cad_runs as audit_runs
    from .benchmark_cad import _suite_info
    from .cad_benchmark_cases import FRESH_CASES, HOLDOUT_CASES, TRANSFER_CASES, RELATION_CASES, SPATIAL_CASES
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import compare_cad_runs as audit_runs
    from benchmark_cad import _suite_info
    from cad_benchmark_cases import FRESH_CASES, HOLDOUT_CASES, TRANSFER_CASES, RELATION_CASES, SPATIAL_CASES

_SUITES = {"holdout": HOLDOUT_CASES, "fresh": FRESH_CASES, "transfer": TRANSFER_CASES,
           "spatial": SPATIAL_CASES, "relations": RELATION_CASES}
_PROTOCOL = ("report_version", "max_calls_per_turn", "freecad", "python",
             "backend_id", "instructions_id", "evaluator_id")
_require = audit_runs._require


def _validate(raw, audit):
    run = audit_runs._source(raw, audit)
    rows = audit_runs._index(run)
    suite = run["suite"]
    _require(suite in _SUITES, "suite")
    _require(run.get("report_version") == 3 and isinstance(audit, dict), "online_audit")
    for tag in ("backend_id", "instructions_id", "evaluator_id", "execution_id"):
        digits = 32 if tag == "execution_id" else 16
        _require(isinstance(run.get(tag), str) and
                 re.fullmatch("[0-9a-f]{" + str(digits) + "}", run[tag]), "fingerprint")
    _require(isinstance(run.get("python"), list) and len(run["python"]) == 3
             and all(audit_runs._count(n) for n in run["python"]), "python")
    _require(run.get("resumed_evaluator_id", run["evaluator_id"]) == run["evaluator_id"], "mixed_evaluator")
    cases = _SUITES[suite]
    _require(all(run.get(k) == v for k, v in _suite_info(suite, cases).items()), "schedule")
    order = [(case["id"], index) for case in cases for index in range(1, len(case["turns"])+1)]
    _require(list(rows) == order[:len(rows)], "case_order")
    audit_runs._material(audit, run, list(rows))
    _require([(r["id"], r["turn"]) for r in audit["rows"]] == order, "audit_order")
    for (key, turn), row in rows.items():
        if turn > 1:
            expected = rows[(key, turn-1)].get("final_match") is not True
            _require(bool(row.get("skipped")) == expected, "edit_prerequisite")
        else:
            _require(not row.get("skipped"), "opening_skipped")
        if row.get("skipped"):
            _require(not any(row.get(k) for k in ("events", "commits", "requests", "statuses")),
                     "skipped_evidence")
            continue
        events = row.get("events", [])
        outcomes = [x for x in events if x in audit_runs._ATTEMPT_EVENTS]
        _require(len(outcomes) == row["attempts"], "attempt_count")
        _require(row["first_match"] is not True or outcomes[:1] == ["committed"], "first_commit")
        _require(len(row.get("requests", [])) == row["calls"], "request_count")
        _require(audit_runs._count(row.get("commits")) and row["commits"] <= row["attempts"]
                 and row["commits"] == events.count("committed"), "commit_count")
        _require(row["commits"] or (row["final_match"] is not True and row["first_match"] is not True),
                 "no_commit")
        statuses = row.get("statuses", [])
        _require(isinstance(statuses, list) and all(s in ("pass", "fail", "unknown") for s in statuses),
                 "statuses")
        if "measured_finish" in events:
            # A model reply, a successful commit or a partial list of passing
            # checks alone does not establish a host-verified completion.
            coverage = row.get("coverage")
            _require(events.count("measured_finish") == 1 and events[-1] == "measured_finish"
                     and row["commits"] and row["agent_success"] and row.get("stop_reason") == "measured"
                     and statuses and all(s == "pass" for s in statuses)
                     and isinstance(coverage, dict) and coverage.get("complete") is True
                     and coverage.get("reasons") == []
                     and all(audit_runs._count(coverage.get(k)) and not coverage[k]
                             for k in ("uncovered_count", "unconfirmed_count")), "measurement_evidence")
        for item in row.get("requests", []):
            _require(item.get("stage") in ("agent", "extraction"), "request_stage")
    return run


def _combined(row, audit, stage):
    # The material oracle supplements rather than replaces validity, topology
    # and analytic checks. Neither a missing sample nor a skip is a success.
    return bool(row and not row.get("skipped") and row.get(stage+"_match") is True
                and audit[stage]["status"] in ("match", "relations_match"))


def _signals(row, audit):
    measured = bool(row and not row.get("skipped") and "measured_finish" in row.get("events", ()))
    geometry = _combined(row, audit, "final")
    return dict(first=_combined(row, audit, "first"), final=geometry, measured=measured,
                measured_and_matched=measured and geometry)


def _unfinished(matches):
    """Describe recorded evidence only. Hitting a call cap can leave coverage absent."""
    statuses = Counter()
    after = []
    for row in matches:
        checks = row.get("statuses")
        status = ("no_checks" if not checks else "failed" if "fail" in checks else
                  "unknown" if "unknown" in checks else "listed_checks_pass")
        statuses[status] += 1
        count = row.get("requests_after_last_commit")
        if audit_runs._count(count) and count <= row["calls"]:
            after.append(count)
    return {"count": len(matches), "checks": dict(statuses),
            "budget_stops": sum("budget" in row["events"] for row in matches),
            "coverage_not_recorded": sum("coverage" not in row for row in matches),
            "requests_after_commit": sum(after) if len(after) == len(matches) else None}


def _aggregate(samples):
    pairs = [(row, evidence) for run, audit in samples
             for row, evidence in zip(run["rows"] + [None]*(run["expected_turns"]-len(run["rows"])),
                                      audit["rows"], strict=True)]
    started = [r for r, _ in pairs if r and not r.get("skipped")]
    edits = [(row, evidence) for row, evidence in pairs if evidence["turn"] > 1]
    flags = [_signals(*pair) for pair in pairs]
    calls = sum(r["calls"] for r in started)
    requests = [req for r in started for req in r["requests"]]
    graphs = [g for r in started for g in r.get("graph_requests", ())]
    repairs = Counter()
    for row in started:
        events = row.get("events", [])
        for i, event in enumerate(events):
            if event == "repair":
                outcome = events[i+1] if i+1 < len(events) else None
                repairs[outcome if outcome in ("committed", "rejected", "execution_error") else "unknown"] += 1
    groups = defaultdict(list)
    for run, audit in samples:
        for i, evidence in enumerate(audit["rows"]):
            row = run["rows"][i] if i < len(run["rows"]) else None
            groups[(run["suite"], i)].append(_signals(row, evidence))
    return {
        "scheduled": len(pairs), "started": len(started),
        "skipped": sum(bool(row and row.get("skipped")) for row, _ in pairs),
        "not_run": sum(row is None for row, _ in pairs),
        **{key: sum(f[key] for f in flags) for key in flags[0]},
        "edits": {"scheduled": len(edits), "started": sum(bool(r and not r.get("skipped")) for r, _ in edits),
                  "matched": sum(_combined(r, a, "final") for r, a in edits),
                  "local": sum(bool(r and "local_edit" in r.get("events", [])) for r, _ in edits)},
        "all_repetitions": {key: sum(all(f[key] for f in group) for group in groups.values())
                            for key in flags[0]},
        "matched_repetitions": {str(n): sum(sum(f["final"] for f in group) == n for group in groups.values())
                                for n in range(1+max(map(len, groups.values())))},
        "unique_turns": len(groups),
        "agent_success": sum(r["agent_success"] for r in started),
        "matched_without_measured_finish": _unfinished([
            r for (r, _), f in zip(pairs, flags, strict=True) if f["final"] and not f["measured"]
        ]),
        "material": {stage: dict(Counter(a[stage]["status"] for _, a in pairs)) for stage in ("first", "final")},
        "measured_mismatch": sum(bool(r and "measured_finish" in r.get("events", ())
                                      and a["final"]["status"] in ("mismatch", "relations_mismatch")) for r, a in pairs),
        "spot_check_only": sum(bool(r and r.get("final_match") and not _combined(r, a, "final"))
                               for r, a in pairs),
        "attempts": sum(r["attempts"] for r in started),
        "extra_attempts": sum(max(0, r["attempts"]-1) for r in started),
        "repair_requests": sum(repairs.values()),
        "repair_outcomes": dict(repairs),
        "repair_offers": sum(g.get("repair_available") is True for g in graphs),
        "preflight_rejections": sum(g.get("preflight_rejection") is True for g in graphs),
        "unsupported": sum("unsupported" in r.get("events", ()) for r in started),
        "unsupported_attempts": sum(r.get("events", []).count("unsupported") for r in started),
        "transport_failures": sum(req.get("response") == "transport_error" for req in requests),
        "budget_stops": sum("budget" in r.get("events", ()) for r in started),
        "calls": calls, "extractions": sum(req["stage"] == "extraction" for req in requests),
        "turn_seconds": round(sum(r["seconds"] for r in started), 3)
                        if all(audit_runs._duration(r.get("seconds")) for r in started) else None,
        "usage": audit_runs._usage(started, calls),
    }


def summarize(samples):
    """Pass a sequence of (original report bytes, decoded audit) pairs."""
    groups, ids, seen = defaultdict(list), set(), set()
    protocol = None
    for raw, audit in samples:
        run = _validate(raw, audit)
        now = {key: run[key] for key in _PROTOCOL}
        now.update(reference_sha256=audit["reference_sha256"], tolerance_mm3=audit["tolerance_mm3"])
        if protocol is None:
            protocol = now
        _require(protocol == now, "different_protocol")
        # The execution id is retained on resume. A re-serialized copy with
        # changed summary fields must not qualify as a new trial either.
        digest = hashlib.sha256(json.dumps(run["rows"], sort_keys=True, allow_nan=False).encode()).digest()
        _require(run["execution_id"] not in ids and digest not in seen, "duplicate_sample")
        ids.add(run["execution_id"])
        seen.add(digest)
        groups[run["suite"]].append((run, audit))
    sizes = set(map(len, groups.values()))
    _require(len(sizes) == 1 and min(sizes) >= 2, "unbalanced_repetitions")
    all_samples = [pair for trials in groups.values() for pair in trials]
    return {
        "protocol": protocol, "repetitions": min(sizes),
        "metric": "analytic_and_audit" if "spatial" in groups else "analytic_and_material",
        "overall": _aggregate(all_samples),
        "suites": {name: {"combined": _aggregate(items), "trials": [_aggregate([s]) for s in items],
                          "tasks": [{"ordinal": i+1, "revision": a["turn"] > 1,
                                     "trials": [_signals(r["rows"][i] if i < len(r["rows"]) else None,
                                                         audit["rows"][i]) for r, audit in items]}
                                    for i, a in enumerate(items[0][1]["rows"])]}
                   for name, items in groups.items()},
        "reports": [audit["report_sha256"] for _, audit in all_samples],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", nargs=2, metavar=("REPORT", "MATERIAL"), action="append", required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        data = summarize((Path(r).read_bytes(), json.loads(Path(a).read_bytes())) for r, a in args.run)
        encoded = json.dumps(data, ensure_ascii=True, allow_nan=False, indent=2)
        if args.output:
            with args.output.open("x", encoding="utf8") as f:
                f.write(encoded+"\n")
        print(json.dumps(data["overall"], allow_nan=False))
    except audit_runs.ReportError as exc:
        print(f"Cannot compare these trials ({exc}).", file=sys.stderr)
        return 2
    except (ValueError, TypeError, IndexError, KeyError, AttributeError, OSError, RecursionError, OverflowError):
        print("Cannot read reports or create a new output file.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
