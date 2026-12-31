"""Conservative turn completion, independent of model prose and tool stdout."""
from __future__ import annotations

import json
import re

from agent.verification import GeometryResult, comparison_fields
from core.bore_edit import single_bore_edit
from core.design_requirements import classify_revision, preserved_bore_references, preserves_center
from core.explicit_dimensions import _LENGTH, _NUM, _factor
from core.requirement_coverage import creation_coverage, edit_coverage, stock_kind


def _protected(review, rows, change):
    """A passing target alone is insufficient evidence of a protected edit."""
    from core.design_preservation import compare_preserved

    original = review.baseline
    if (not original or original.get("identity") != review.live["identity"]
            or original.get("target") != review.target or review.operation != "modify"):
        return False
    if section := getattr(review, "section_edit", None):
        from agent.section_edit import LABEL
        from core.section_change import authority, relative_edit
        relative = relative_edit(review.text)
        authorized = (relative.target(section.layout) == change if relative
                      else authority(review.text, change) is not None)
        return (authorized and section.spec == change and bool(review.local_changes) and bool(review.edit_record)
                and any(r.get("kind") == "preserve" and r.get("source") == LABEL
                        and r.get("status") == "pass" and r.get("measured") for r in rows))
    if projection := getattr(review, "projection", None):
        from agent.projection_edit import LABEL
        from core.projection_edit import projection_change
        return (projection.change == projection_change(review.text) and change == projection.target()
                and any(r.get("kind") == "preserve" and r.get("source") == LABEL
                        and r.get("status") == "pass" and r.get("measured") for r in rows))
    before, after = original["snapshot"], review.live["snapshot"]
    if before.get("unsupported") != [] or after.get("unsupported") != []:
        return False
    labels = {r["source"] for r in rows if r["kind"] == "preserve" and r["status"] == "pass"}
    if change["kind"] == "bore_group":
        # The independent bidirectional material comparison is essential.
        # A bore count and equal net volumes cannot exclude a relocated cut.
        if "孔以外的材料保持不变" not in labels:
            return False
        if single_bore_edit(review.text):
            matches = [i for i, h in enumerate(before["holes"])
                       if "through" not in change or h["through"] is change["through"]]
            field = "depth" if "depth" in change else "diameter"
            if len(matches) != 1 or review.bore_resize != (matches[0], field):
                return False
    elif change["kind"] == "extent":
        stock = stock_kind(before)
        if not stock or stock != stock_kind(after):
            return False
    else:
        return False
    if any(quote not in labels for _, quote, *_ in preserved_bore_references(review.text)):
        return False
    checks = compare_preserved(before, after, [change], bore_resize=review.bore_resize,
                               lock_center=preserves_center(review.text))
    return bool(checks) and all(r["status"] == "pass" and r["source"] in labels for r in checks)


def completion_coverage(review, request):
    """Explain automatic completion using offsets and zero-based report row indices.

    The loop still performs its fresh identity/geometry read before finishing.
    This function never executes code, reads a document, or trusts assistant prose.
    """
    reasons = []
    result = dict(complete=False, reasons=reasons, uncovered=[], unconfirmed=[])
    if not review:
        reasons.append("no_review")
        return result
    if request != review.text:
        reasons.append("request_changed")
        return result
    if (review.collecting or review.inspection or review.rejected or review.conflict
            or review.restoration_failed or not review.report):
        reasons.append("review_pending")
        return result
    report = review.report
    if not review.live:
        reasons.append("missing_snapshot")
        return result
    if (not review.target or not review.live.get("identity")
            or review.live.get("target") != review.target or not review.live.get("snapshot")
            or report.get("target") != review.target or report.get("revision") != review.revision):
        reasons.append("stale_review")
        return result
    targets, rows = review.requirements.rows, report.get("rows") or []
    # Preserve rows are appended after measured targets. A partial report,
    # mismatched source or stale value cannot confirm even a single target.
    unconfirmed = result["unconfirmed"]
    for i in range(max(len(targets), len(rows))):
        if (i >= len(rows) or rows[i].get("status") != "pass" or not rows[i].get("measured")
                or rows[i].get("kind") == "unknown"
                or i < len(targets) and any(rows[i].get(k) != v for k, v in targets[i].items())
                or i >= len(targets) and rows[i].get("kind") != "preserve"):
            unconfirmed.append(i)
    # Source coverage and the status of individual measurements are independent.
    # A failed length check must not hide an extra instruction in the same request.
    if not targets or unconfirmed and (review.preserve or review.baseline):
        reasons.append("unverified")
        return result
    indices = [i for i, row in enumerate(targets) if not row.get("inherited")]
    current = [targets[i] for i in indices]
    if not current:
        reasons.append("insufficient_scope")
        return result
    try:
        if review.preserve or review.baseline or len(current) != len(targets):
            if (not review.preserve or len(current) != 1 or len(review.changes) != 1
                    or not _protected(review, rows, review.changes[0])):
                reasons.append("unprotected_edit")
                return result
            if getattr(review, "section_edit", None):
                missing, scope = [], all(current[0].get(k) == v for k, v in review.section_edit.spec.items())
            elif getattr(review, "projection", None):
                missing, scope = [], current[0] == dict(review.projection.target(), source=request)
            else:
                missing, scope = edit_coverage(request, current[0], review.changes[0], review.baseline["snapshot"])
            if not scope:
                unconfirmed.extend(indices)
        else:
            missing, unbound, scope = creation_coverage(request, current, review.live["snapshot"])
            unconfirmed[:] = sorted(set(unconfirmed).union(indices[i] for i in unbound))
            if not missing and classify_revision(request) in ("edit", "preserve"):
                reasons.append("unprotected_edit")
    except (KeyError, TypeError, ValueError, IndexError, ArithmeticError):
        reasons.append("unverified")
        return result
    if not scope:
        reasons.append("insufficient_scope")
    if unconfirmed:
        reasons.append("unverified")
    if missing:
        result["uncovered"] = missing
        reasons.append("uncovered_text")
    result["complete"] = not reasons
    return result


def fully_scoped(review, request):
    return completion_coverage(review, request)["complete"]


def review_gaps(review, request):
    """Explain unresolved work without returning request text or measurement strings.

    Offsets are half-open and row indices are zero-based. Only a missing reading
    can benefit from remeasurement alone. A gap is never permission to finish.
    """
    gaps = dict(reasons=[], unconfirmed=[], uncovered=[], retryable=False, repairable=False)
    if not review or review.text != request:
        gaps["reasons"].append("request_changed" if review else "no_review")
        return gaps
    report = review.report or {}
    targets = review.requirements.rows
    rows = report.get("rows") or []
    reasons = set()
    pending = set()
    if review.restoration_failed or report.get("restore_failed"):
        reasons.add("rollback_failed")
    if review.conflict:
        reasons.add("stale")
    if not report or not review.target and not review.rejected:
        reasons.add("unavailable" if review.inspection else "pending_edit")
    if review.collecting or not targets:
        reasons.add("unrecognized")
    # Use the live review, never a previous turn's saved coverage summary.
    if report and not review.rejected and not review.inspection and review.target:
        coverage = completion_coverage(review, request)
        pending.update(coverage["unconfirmed"])
        gaps["uncovered"] = [dict(start=g["start"], end=g["end"]) for g in coverage["uncovered"]]
        codes = {"stale_review": "stale", "missing_snapshot": "unavailable", "unprotected_edit": "unprotected",
                 "insufficient_scope": "insufficient_scope", "uncovered_text": "uncovered"}
        reasons.update(codes[key] for key in coverage["reasons"] if key in codes)
        if "unverified" in coverage["reasons"] and not pending:
            reasons.add("insufficient_scope")
    if report and (report.get("revision") != review.revision or
                   review.target and report.get("target") != review.target):
        reasons.add("stale")
    for i in range(max(len(rows), len(targets))):
        spec = targets[i] if i < len(targets) else {}
        row = rows[i] if i < len(rows) else {}
        status, measured = row.get("status"), row.get("measured")
        if spec.get("kind") == "unknown" or row.get("kind") == "unknown":
            reasons.add("unrecognized")
        elif not report or not row:
            if report:
                reasons.add("unavailable")
        elif (row.get("evidence_error") == "stale"
              or any(row.get(k) != v for k, v in spec.items())
              or not spec and row.get("kind") != "preserve"
              or (row.get("kind") == "preserve" and row.get("source") == "目标对象版本"
                  and not (review.rejected and report.get("restored") is True and status == "fail"))):
            reasons.add("stale")
        elif row.get("evidence_error") == "unavailable" or measured is None or measured == "":
            reasons.add("unavailable")
        elif status == "fail":
            reasons.add("mismatch")
        elif status != "pass":
            reasons.add("unsupported")
        elif i in pending:
            reasons.add("insufficient_scope")
        else:
            continue
        pending.add(i)
    if reasons & {"stale", "rollback_failed"}:
        pending.update(range(max(len(targets), len(rows))))
    elif "pending_edit" not in reasons and not review.collecting:
        gaps["retryable"] = "unavailable" in reasons and not review.rejected
        gaps["repairable"] = "mismatch" in reasons and not review.inspection
    gaps.update(reasons=sorted(reasons), unconfirmed=sorted(pending))
    return gaps


_AMOUNT = re.compile(
    rf"(?<![a-z0-9_.])({_NUM})(?:\s*((?:立方|cubic )?{_LENGTH}(?:³|\^3|3)?|°|度))?"
    r"(?![a-z0-9_]|\.\d)", re.I,
)
_VECTOR = re.compile(
    rf"(?<![a-z0-9_.])([(\[]\s*{_NUM}(?:\s*[,，]\s*{_NUM}){{1,2}}\s*[)\]]|"
    rf"{_NUM}(?:\s*[×x]\s*{_NUM}){{2}})\s*({_LENGTH})(?![a-z0-9_^²³])", re.I,
)


def _normalized(text):
    """Canonical numeric spelling for comparisons, never for authorizing a pass."""
    def coordinates(match):
        values = [float(n.replace("−", "-")) * _factor(match[2]) for n in re.findall(_NUM, match[1])]
        return "(" + ",".join(f"{x or 0:.15g}" for x in values) + ")mm"

    def replace(match):
        unit = match[2] or ""
        value = float(match[1].replace("−", "-"))
        if unit in ("°", "度"):
            suffix = "°"
        else:
            value *= _factor(unit)
            suffix = "" if not unit else "mm³" if re.search("立方|cubic|[³3]", unit, re.I) else "mm"
        return f"{value or 0:.15g}{suffix}"

    return " ".join(_AMOUNT.sub(replace, _VECTOR.sub(coordinates, text)).split())


def _freeze(value, key=""):
    """Ignore object key order and numeric spelling. Keep XYZ and node order."""
    if isinstance(value, dict):
        return tuple(sorted((k, _freeze(v, k)) for k, v in value.items()))
    if isinstance(value, (tuple, list)):
        items = tuple(_freeze(item) for item in value)
        return tuple(sorted(items, key=repr)) if key == "holes" else items
    if isinstance(value, bool):
        return ("bool", value)
    return value


def _arguments(raw):
    try:
        result = json.loads(raw) if isinstance(raw, str) else raw
        if isinstance(result, dict):
            return {k: v for k, v in result.items() if k != "description"}
    except (ValueError, RecursionError):
        pass
    return {}


def _readings(ex, args):
    """Yield observations per target and field, independently of call grouping."""
    result = ex.result
    mismatch = getattr(result, "mismatch", None)
    target = (getattr(result, "target", "") or (mismatch and mismatch[0])
              or (args.get("document", ""), args.get("object", "")))
    if ex.tool_name == "analyze_image":
        target = (target, args.get("image_path"))
    if ex.tool_name == "export_step":
        target = (target, args.get("filename"), args.get("format", "step"))
    target = _freeze(target)
    text = str(result).partition("Generated stdout (unverified")[0].strip()
    if ex.is_error or getattr(result, "failed", False) or text.startswith(("ERROR", "FAIL")):
        # The expected number and explanation can change at every attempt.
        # Only the measured value in a kernel disagreement is new evidence.
        if mismatch:
            actual = re.split(r"\bmeasured\b\s*:?\s*", text, maxsplit=1, flags=re.I)
            yield (target, "mismatch", mismatch[1]), _normalized(actual[-1]) if len(actual) == 2 else ""
        else:
            yield (target, ex.tool_name, "unavailable"), None
        return
    if ex.tool_name in {"verify_geometry", "execute_code"}:
        checked = getattr(result, "checked", ())
        # Both verification and a read-only Python check may provide the same
        # trusted kernel report. Skip the tool preamble and generated stdout.
        _, marker, body = text.partition("FreeCAD BREP measurements")
        if not marker:
            _, marker, body = text.partition("Document state:")
        evidence = _normalized(body if marker else text)
        yield (target, "geometry"), evidence
        for field in comparison_fields(checked):
            # When no detailed kernel report is present, independently checked
            # values remain evidence. A different guess alone never qualifies.
            values = None if marker else frozenset(
                _freeze(spec[field], field) for spec in checked if field in spec)
            yield (target, "checked", field), (evidence, values)
        return
    # A camera position or delivered output counts once. A new phrasing of
    # vision-model commentary about the same image is not kernel evidence.
    orientation = text if ex.tool_name == "set_view" else ""
    yield (target, ex.tool_name, orientation), True


class VerificationProgress:
    """Track unchanged observations across tools and cycles of rejected edits."""

    def __init__(self):
        self.reset()

    def reset(self):
        self._recent = []
        self._last = {}
        self._idle = 0
        self.repeats = 0

    def observe(self, executions):
        if not executions:
            self.reset()
            return
        readings, rejected = {}, set()
        for ex in executions:
            result, name = ex.result, ex.tool_name
            args = _arguments(ex.tool_args)
            diagnostic = getattr(result, "diagnostic", None)
            if getattr(result, "edited", False):
                self.reset()
                return
            if name in {"apply_features", "execute_code"} and ex.is_error and diagnostic:
                # A revised plan is an actual correction attempt. Never collapse
                # two different parameter values just because both were rejected.
                # A new ticket for the same failed graph is not progress.
                signature = getattr(result, "draft_signature", None)
                if signature and "repair" in args and isinstance(args["repair"], dict):
                    args = {**args, "repair": {k: v for k, v in args["repair"].items() if k != "base"}}
                attempted = (signature if signature and diagnostic.get("code") not in
                             ("invalid_repair", "stale_repair") else _freeze(args))
                rejected.add((name, attempted, _freeze(diagnostic), _normalized(str(result).partition("\nDraft ")[0])))
            elif (name in {"verify_geometry", "set_view", "capture_view", "analyze_image", "export_step"}
                  or name == "execute_code" and isinstance(result, GeometryResult)):
                for key, observation in _readings(ex, args):
                    readings.setdefault(key, set()).add(observation)
            else:
                self.reset()
                return
        fresh = any(k not in self._last or not v <= self._last[k] for k, v in readings.items())
        self._last.update(readings)
        self._idle = 0 if fresh or rejected else min(self._idle + 1, 2)
        evidence = (frozenset((k, frozenset(v)) for k, v in readings.items()), frozenset(rejected))
        self._recent = [*self._recent[-5:], evidence]
        self.repeats = self._idle
        if fresh or not any(item[1] for item in self._recent[-2:]):
            return
        for n in (1, 2):
            block = self._recent[-n:]
            if len(self._recent) >= 3*n and self._recent[-3*n:] == block * 3:
                self.repeats = 2
                break
            if len(self._recent) >= 2*n and self._recent[-2*n:] == block * 2:
                self.repeats = 1
