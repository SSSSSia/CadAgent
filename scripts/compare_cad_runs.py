"""Pair anonymous online CAD reports. Matches are reference spot checks only.

Recompute from individual turns, ignoring stored summaries. No model, CAD
kernel, provider, repository configuration or original task text is needed.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import sys

_TOKENS = ("prompt_tokens", "completion_tokens", "total_tokens")
_OUTCOMES = ("attempted", "first_match", "final_match", "agent_success")
_EDITORS = ("local", "structured", "python", "unknown", "none")
_ATTEMPT_EVENTS = ("committed", "rejected", "unsupported", "execution_error")
_MATERIAL = ("match", "mismatch", "unknown", "missing_evidence", "digest_mismatch")


class ReportError(ValueError):
    """Only fixed categories may cross the CLI boundary."""


def _require(ok, category):
    if not ok:
        raise ReportError(category)


def _count(value):
    return type(value) is int and value >= 0


def _duration(value):
    return type(value) in (int, float) and 0 <= value < math.inf


def _index(report):
    _require(isinstance(report, dict) and _count(report.get("report_version"))
             and report["report_version"] in (2, 3), "report_version")
    _require(report.get("mode") == "online", "mode")
    for key in ("suite", "cases_id"):
        _require(isinstance(report.get(key), str) and report[key].strip(), key)
    version = report.get("freecad")
    _require(isinstance(version, list) and len(version) == 3 and
             all(_count(n) or isinstance(n, str) and n.isdecimal() for n in version), "freecad")
    for key in ("expected_turns", "max_calls_per_turn", "expected_preserve_edits"):
        _require(_count(report.get(key)), key)
    n = report["expected_turns"]
    _require(report["max_calls_per_turn"] > 0 and report["expected_preserve_edits"] < n, "schedule")
    _require(isinstance(report.get("rows"), list) and len(report["rows"]) <= n, "rows")
    indexed = {}
    for row in report["rows"]:
        _require(isinstance(row, dict) and isinstance(row.get("id"), str) and row["id"].strip(), "id")
        turn = row.get("turn")
        _require(_count(turn) and 1 <= turn <= n, "turn")
        key = (row["id"], turn)
        _require(key not in indexed, "duplicate_turn")
        indexed[key] = row
        if row.get("skipped"):
            _require(not any(row.get(f) for f in ("calls", "attempts", *_OUTCOMES)), "skipped_turn")
            continue
        _require(_count(row.get("calls")) and row["calls"] <= report["max_calls_per_turn"], "calls")
        _require(_count(row.get("attempts")), "attempts")
        _require(isinstance(row.get("events", []), list) and
                 all(isinstance(event, str) for event in row.get("events", [])), "events")
        _require(type(row.get("agent_success")) is bool, "agent_success")
        for field in ("first_match", "final_match"):
            _require(field in row and (row[field] is None or type(row[field]) is bool), field)
            _require(row[field] is not True or row["attempts"] > 0, field)
            scorable = field.replace("_match", "_scorable")
            if scorable in row:
                _require(type(row[scorable]) is bool and (row[field] is not True or row[scorable]), scorable)
        requests = row.get("requests", [])
        _require(isinstance(requests, list) and len(requests) <= row["calls"]
                 and all(isinstance(r, dict) for r in requests), "requests")
    return indexed


def _ordered(keys):
    """A partial v3 report is a prefix of the schedule, including skipped turns."""
    previous = None
    for case, turn in keys:
        _require(turn == 1 or previous == (case, turn - 1), "turn_order")
        previous = case, turn


def _editor(row, version):
    events = row.get("events", [])
    if "local_edit" in events or "local_creation" in events:
        return "local"
    if not row["attempts"]:
        return "none"
    if isinstance(row.get("first_tool"), str):
        return {"apply_features": "structured", "execute_code": "python"}.get(row["first_tool"], "unknown")
    # Older v3 logs marked apply_features immediately BEFORE its outcome.
    # "plan" identifies the tool only. An argument error may precede the
    # marker, so an unmarked execution_error cannot identify either route.
    for i, event in enumerate(events):
        if event in _ATTEMPT_EVENTS:
            if i and events[i - 1] in ("plan", "changes", "repair"):
                return "structured"
            if event == "unsupported" or (version == 3 and event in ("committed", "rejected")):
                return "python"
            break
    return "unknown"


def _status(row, stage):
    if not row:
        return "not_run"
    if row.get("skipped"):
        return "skipped"
    match = row[stage + "_match"]
    if match is True:
        return "matched"
    if match is False and row.get(stage + "_scorable", stage == "final"):
        return "mismatch"
    if match is False and (stage == "final" or row.get("first_outcome") == "unmeasurable"):
        return "unmeasurable"
    events = [e for e in row.get("events", []) if e in _ATTEMPT_EVENTS]
    if stage == "first" and events:
        return "unmeasurable" if events[0] == "committed" else events[0]
    if row.get("transport_error"):
        return "transport_error"
    if row["attempts"] and row.get("commits") == 0:
        return "not_committed"
    return "no_edit" if not row["attempts"] else "not_matched"


def _rates(rows, scheduled):
    return {k: sum(r[k] is True for r in rows) / scheduled if scheduled else None for k in _OUTCOMES[1:]}


def _usage(rows, calls):
    requests = [req for row in rows for req in row.get("requests", [])]
    result = {}
    for key in _TOKENS:
        values = [req[key] for req in requests if _count(req.get(key))]
        count, amount = len(values), sum(values)
        if key == "total_tokens":
            # Older rows can have only a reported aggregate. It provides
            # no information about either input or output separately.
            for row in rows:
                if any(_count(req.get(key)) for req in row.get("requests", [])):
                    continue
                n = row.get("usage_reported_calls")
                if _count(n) and 0 < n <= row["calls"] and _count(row.get("tokens")):
                    count += n
                    amount += row["tokens"]
        result[key] = dict(reported_calls=count, reported_sum=amount if count else None,
                           complete=bool(calls and count == calls))
    result["input_output_reported_calls"] = sum(
        _count(r.get("prompt_tokens")) and _count(r.get("completion_tokens")) for r in requests
    )
    times = [r["seconds"] for r in requests if _duration(r.get("seconds"))]
    result["timed_calls"] = len(times)
    result["request_seconds"] = round(math.fsum(times), 4) if times else None
    result["missing_calls"] = {key: calls - result[key]["reported_calls"] for key in _TOKENS}
    result["cost"] = None  # Neither price nor billing policy is recorded.
    return result


def _positive(row, field):
    return row["attempts"] > 0 if field == "attempted" else row[field] is True


def _metrics(rows):
    calls = sum(row["calls"] for row in rows)
    times = [row["seconds"] for row in rows if _duration(row.get("seconds"))]
    return {
        "started": len(rows),
        **{key: sum(_positive(row, key) for row in rows) for key in _OUTCOMES},
        "first_scorable": sum(r.get("first_scorable", r["first_match"] is True) is True for r in rows),
        "final_scorable": sum(r.get("final_scorable", r["final_match"] is not None) is True for r in rows),
        "attempts": sum(r["attempts"] for r in rows),
        "additional_attempts": sum(max(0, r["attempts"] - 1) for r in rows),
        "calls": calls,
        "timed_turns": len(times),
        "seconds": round(math.fsum(times), 4) if times else None,
        "usage": _usage(rows, calls),
    }


def _summary(report, started):
    scheduled = report["expected_turns"]
    rows = report["rows"]
    edits = [r for r in rows if r["turn"] > 1]
    editors = {key: [] for key in _EDITORS}
    coverage = dict(complete=0, partial=0, not_assessed=0)
    for row in started.values():
        editors[_editor(row, report["report_version"])].append(row)
        info = row.get("coverage")
        complete = info.get("complete") if isinstance(info, dict) else None
        coverage["complete" if complete is True else "partial" if complete is False else "not_assessed"] += 1
    return {
        "scheduled": scheduled, "skipped": len(rows) - len(started), "not_run": scheduled - len(rows),
        "resumed_evaluator": _comparison(report.get("resumed_evaluator_id"), report.get("evaluator_id")),
        "failed": sum(not r["agent_success"] for r in started.values()),
        "rates_over_scheduled": _rates(started.values(), scheduled),
        "coverage": coverage,
        "matched_without_completion": sum(r["final_match"] is True and not r["agent_success"]
                                          for r in started.values()),
        "first_editor": {key: {"started": len(group), "calls": sum(r["calls"] for r in group),
                               **{k: sum(r[k] is True for r in group) for k in _OUTCOMES[1:]}}
                         for key, group in editors.items()},
        **_metrics(started.values()),
        "measured_completions": sum("measured_finish" in r.get("events", []) for r in started.values()),
        "budget_stops": sum("budget" in r.get("events", []) for r in started.values()),
        "verification_actions": sum(r.get("events", []).count("verification") for r in started.values()),
        "stalled_turns": sum("verification_stalled" in r.get("events", []) for r in started.values()),
        "transport_failures": sum(req.get("response") == "transport_error" for r in started.values()
                                  for req in r.get("requests", [])),
        "extraction_requests": sum(req.get("stage") == "extraction" for r in started.values()
                                   for req in r.get("requests", [])),
        "preserve_edits": {
            "scheduled": report["expected_preserve_edits"],
            "started": sum(not r.get("skipped") for r in edits),
            "skipped": sum(bool(r.get("skipped")) for r in edits),
            "not_run": report["expected_preserve_edits"] - len(edits),
            "rates_over_scheduled": _rates([r for r in edits if not r.get("skipped")],
                                           report["expected_preserve_edits"]),
            **{k: sum(_positive(r, k) for r in edits if not r.get("skipped")) for k in _OUTCOMES},
        },
    }


def _complete_pairs(before, after, keys):
    """Partial billing is not a complete cost comparison. Pair strictly by turn."""
    result = {}
    for metric in (*_TOKENS, "first_main_input"):
        def value(row):
            requests = row.get("requests", [])
            if not requests or len(requests) != row["calls"]:
                return None
            # Never promote a retry to the first main request when usage is missing.
            if metric == "first_main_input":
                return next((r.get("prompt_tokens") for r in requests if r.get("stage") == "agent"), None)
            if all(_count(r.get(metric)) for r in requests):
                return sum(r[metric] for r in requests)

        pairs = [(value(before[k]), value(after[k])) for k in keys]
        full = [(x, y) for x, y in pairs if _count(x) and _count(y)]
        result[metric] = {
            "turns": len(full), "excluded": len(keys) - len(full),
            "before": sum(x for x, _ in full) if full else None,
            "after": sum(y for _, y in full) if full else None,
        }
    return result


def _paired(before, after, scheduled):
    keys = before.keys() & after.keys()
    left, right = (_metrics([rows[k] for k in keys]) for rows in (before, after))
    transitions = {}
    for field in _OUTCOMES:
        both = sum(_positive(before[k], field) and _positive(after[k], field) for k in keys)
        gained, lost = right[field] - both, left[field] - both
        transitions[field] = dict(both=both, gained=gained, lost=lost, neither=len(keys) - both - gained - lost)
    # Deltas cover exactly the same started turns. A missing token count is
    # never treated as zero, nor is an unstarted dependent edit a regression.
    delta = {k: right[k] - left[k] if keys else None
             for k in (*_OUTCOMES, "calls", "attempts", "additional_attempts")}
    timed = bool(keys) and left["timed_turns"] == right["timed_turns"] == len(keys)
    delta["seconds"] = round(right["seconds"] - left["seconds"], 4) if timed else None
    for key in _TOKENS:
        a, b = left["usage"][key], right["usage"][key]
        delta[key] = b["reported_sum"] - a["reported_sum"] if a["complete"] and b["complete"] else None
    return {
        "both_started": len(keys), "before_only": len(before) - len(keys),
        "after_only": len(after) - len(keys), "neither_started": scheduled - len(before.keys() | after.keys()),
        "transitions": transitions, "after_minus_before": delta,
        "complete_usage_pairs": _complete_pairs(before, after, keys),
    }


def _source(raw, audit):
    """Bind an optional material audit to the original bytes, including line endings."""
    if audit is not None:
        _require(isinstance(raw, bytes) and isinstance(audit, dict)
                 and audit.get("report_sha256") == hashlib.sha256(raw).hexdigest(), "material_digest")
    return json.loads(raw.decode("utf-8-sig")) if isinstance(raw, bytes) else raw


def _directional_requirements(report, rows):
    """Only a known directional task may substitute rays for a reference solid."""
    if report.get("suite") != "spatial":
        return {}
    if __package__:
        from .benchmark_cad import _suite_info
        from .cad_benchmark_cases import SPATIAL_CASES
    else:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from benchmark_cad import _suite_info
        from cad_benchmark_cases import SPATIAL_CASES
    expected = _suite_info("spatial", SPATIAL_CASES)
    schedule = {(c["id"], i): t["expected"].get("from_origin")
                for c in SPATIAL_CASES for i, t in enumerate(c["turns"], 1)}
    _require(report["cases_id"] == expected["cases_id"] and
             [(r.get("id"), r.get("turn")) if isinstance(r, dict) else None for r in rows] == list(schedule),
             "material_roster")
    return {k: v for k, v in schedule.items() if v}


def _check_rays(evidence, directions):
    spans = evidence.get("material_lengths_mm")
    _require(isinstance(spans, dict) and set(spans) == {directions["clear"], *directions["walls"]}
             and all(map(_duration, spans.values())) and spans[directions["clear"]] == 0
             and all(spans[key] > 1e-6 for key in directions["walls"]), "directional_evidence")


def _material(audit, report, order):
    if audit is None:
        return None
    n = report["expected_turns"]
    tolerance = audit.get("tolerance_mm3")
    reference = audit.get("reference_sha256")
    rows = audit.get("rows")
    _require(report["report_version"] == 3 and audit.get("scheduled") == n
             and all(audit.get(k) == report[k] for k in ("cases_id", "suite", "mode", "freecad"))
             and isinstance(reference, str) and len(reference) == 64
             and all(c in "0123456789abcdef" for c in reference)
             and isinstance(rows, list) and len(rows) == n
             and _duration(tolerance) and tolerance > 0, "material_protocol")
    directional = _directional_requirements(report, rows)
    counts = {"first": Counter(), "final": Counter()}
    for i, row in enumerate(rows):
        _require(isinstance(row, dict) and isinstance(row.get("id"), str)
                 and _count(row.get("turn")) and row["turn"] > 0, "material_roster")
        key = (row["id"], row["turn"])
        if i >= len(order):
            order.append(key)
        _require(order[i] == key, "material_roster")
        source = report["rows"][i] if i < len(report["rows"]) else None
        for stage, tally in counts.items():
            evidence = row.get(stage)
            _require(isinstance(evidence, dict), "material_evidence")
            status = evidence.get("status")
            if not source or source.get("skipped"):
                _require(status == ("skipped" if source else "not_run"), "material_status")
            elif not source.get("commits") or (stage == "first" and
                    source.get("first_outcome") not in ("matched", "mismatch", "unmeasurable")):
                _require(status == "not_committed", "material_status")
            else:
                sample = source[stage + "_match"] is True
                if key in directional:
                    _require(status in ("relations_match", "relations_mismatch", "unknown",
                                        "missing_evidence", "digest_mismatch"), "directional_status")
                    if status == "relations_match":
                        _check_rays(evidence, directional[key])
                else:
                    _require(status in _MATERIAL, "material_status")
                if status in ("match", "mismatch"):
                    volumes = [evidence.get(k) for k in ("missing_mm3", "extra_mm3")]
                    _require(all(map(_duration, volumes)) and (status != "match" or sum(volumes) <= tolerance)
                             and evidence.get("sample_matched") is sample, "material_evidence")
                if sample and status in ("mismatch", "relations_mismatch"):
                    tally["spot_check_false_positive"] += 1
                if sample and status in ("match", "relations_match"):
                    tally["agreed"] += 1
            tally[status] += 1
    _ordered(order)
    _require(len(set(order)) == n and sum(t > 1 for _, t in order) == report["expected_preserve_edits"],
             "material_roster")
    return {stage: {**tally, "match": tally["match"], "mismatch": tally["mismatch"],
                    "material_scheduled": n - len(directional), "relations_scheduled": len(directional),
                    "agreed": tally["agreed"], "agreed_rate": tally["agreed"] / n,
                    "rate_over_scheduled": tally["match"] / n}
            for stage, tally in counts.items()}


def _comparison(old, new):
    if old is None or new is None:
        return "unreported"
    return "same" if old == new else "changed"


def _turn(row, version):
    first, final = _status(row, "first"), _status(row, "final")
    if not row or row.get("skipped"):
        return dict(first=first, final=final, completion=final, first_editor="none", calls=None)
    return dict(first=first, final=final, completion="success" if row["agent_success"] else "failed",
                first_editor=_editor(row, version), calls=row["calls"])


def compare_runs(before, after, *, before_material=None, after_material=None):
    """Compare by case and turn. Supply original report bytes when attaching audit dicts."""
    before, after = _source(before, before_material), _source(after, after_material)
    a, b = _index(before), _index(after)
    for field in ("suite", "cases_id", "cases_id_version", "max_calls_per_turn",
                  "expected_turns", "expected_preserve_edits", "freecad"):
        _require(before.get(field) == after.get(field), field)
    # Validate the combined roster even if either run stopped partway.
    latest = {}
    for case, turn in a.keys() | b.keys():
        latest[case] = max(turn, latest.get(case, 0))
    n, edits = before["expected_turns"], before["expected_preserve_edits"]
    _require(len(latest) <= n - edits and sum(t - 1 for t in latest.values()) <= edits, "turn_roster")
    order = list(dict.fromkeys((*a, *b)))
    strict = before["report_version"] == after["report_version"] == 3
    if strict:
        _require(_count(before.get("cases_id_version")), "cases_id_version")
        _ordered(order)
        _require(list(a) == order[:len(a)] and list(b) == order[:len(b)], "turn_order")
    old, new = ({k: r for k, r in rows.items() if not r.get("skipped")} for rows in (a, b))
    protocol = {field: _comparison(before.get(field), after.get(field)) for field in (
        "backend_id", "instructions_id", "evaluator_id", "controls_id", "python", "report_version")}
    protocol["roster"] = "ordered_prefix" if strict else "legacy_key_alignment"
    protocol["material_reference"] = _comparison(
        (before_material or {}).get("reference_sha256"), (after_material or {}).get("reference_sha256"))
    protocol["material_tolerance"] = _comparison(
        (before_material or {}).get("tolerance_mm3"), (after_material or {}).get("tolerance_mm3"))
    left = _material(before_material, before, order)
    right = _material(after_material, after, order)
    return {
        "scoring": "reference_spot_check", "max_calls_per_turn": before["max_calls_per_turn"],
        "protocol": protocol,
        "before": {**_summary(before, old), "material": left},
        "after": {**_summary(after, new), "material": right},
        "paired": _paired(old, new, n),
        "turns": [{"ordinal": i, "preserve_edit": key[1] > 1,
                   "before": _turn(a.get(key), before["report_version"]),
                   "after": _turn(b.get(key), after["report_version"])}
                  for i, key in enumerate(order, 1)],
    }


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, '{"error":"arguments"}\n')


def main(argv=None):
    parser = _Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--before", required=True, type=Path)
    parser.add_argument("--after", required=True, type=Path)
    parser.add_argument("--before-material", type=Path, help="Independent audit of the original before report.")
    parser.add_argument("--after-material", type=Path, help="Independent audit of the original after report.")
    parser.add_argument("--output", type=Path, help="Create a new comparison file instead of printing.")
    args = parser.parse_args(argv)
    try:
        audits = []
        for path in (args.before_material, args.after_material):
            audit = json.loads(path.read_text(encoding="utf-8-sig")) if path else None
            _require(not path or isinstance(audit, dict), "material_protocol")
            audits.append(audit)
        result = compare_runs(args.before.read_bytes(), args.after.read_bytes(),
                              before_material=audits[0], after_material=audits[1])
        text = json.dumps(result, indent=2, allow_nan=False)
        if args.output:
            with args.output.open("x", encoding="utf-8") as f:
                f.write(text + "\n")
        else:
            print(text)
    except (OSError, ValueError, RecursionError, OverflowError) as exc:
        category = str(exc) if isinstance(exc, ReportError) else "invalid_input_or_output"
        print(json.dumps({"error": category}), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
