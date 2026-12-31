"""One conservative interpretation of host measurements for the panel and report."""
from __future__ import annotations

from collections import Counter
from math import isfinite

from ui.strings import current_lang


MEASUREMENT_KINDS = frozenset({
    "extent", "min", "max", "center", "volume", "solid_count",
    "outer_diameter", "bore_group", "end_centers", "face_span", "material", "relation", "cut_section",
})


_TITLES = {
    "verified": ("已核验", "Checks passed"),
    "partial": ("核对未完成", "Verification incomplete"),
    "failed": ("实测存在偏差", "Measured mismatch"),
    "restored": ("修改已回滚", "Change rolled back"),
    "restore_failed": ("恢复未确认，请检查模型", "Rollback unconfirmed. Check the model."),
    "historical": ("历史测量记录", "Historical measurements"),
    "stale": ("原核对已失效，请复测", "Outdated result. Measure again."),
    "empty": ("暂无核对结果", "No measurements yet"),
}


def _sections(report):
    for key in ("coverage", "gaps"):
        value = report.get(key)
        yield value if isinstance(value, dict) else {}


def _items(section, key):
    values = section.get(key)
    return values if isinstance(values, list) else []


def _measured(value):
    # A legitimate coordinate may be zero. Booleans and blank text are not measurements.
    return (isinstance(value, str) and bool(value.strip())
            or type(value) is int or type(value) is float and isfinite(value))


def rollback_failed(report):
    return bool(report.get("restore_failed")
                or any("rollback_failed" in _items(s, "reasons") for s in _sections(report)))


def uncovered_spans(report):
    """Unique, half-open gaps. The caller must also check bounds against the original text."""
    if not isinstance(report, dict):
        return set()
    return {(r["start"], r["end"]) for s in _sections(report) for r in _items(s, "uncovered")
            if isinstance(r, dict) and type(r.get("start")) is type(r.get("end")) is int
            and 0 <= r["start"] < r["end"]}


def report_rows(report):
    """Yield original rows with display statuses, without changing saved data.

    Coverage and gaps refer to *unsorted* row indices, including preservation rows.
    A mismatch is itself unconfirmed for completion, but must still show as a mismatch.
    """
    pending = {i for s in _sections(report) for i in _items(s, "unconfirmed") if type(i) is int}
    for i, item in enumerate(_items(report, "rows")):
        row = item if isinstance(item, dict) else {}
        status = row.get("status")
        kind = row.get("kind")
        if status == "fail":
            yield row, "fail"
        elif (status == "pass" and i not in pending
              and ("kind" not in row or kind == "preserve"
                   or isinstance(kind, str) and kind in MEASUREMENT_KINDS)
              and not row.get("evidence_error") and _measured(row.get("measured"))
              and isinstance(row.get("source"), str) and row["source"].strip()):
            yield row, "pass"
        else:
            yield row, "unknown"


def _state(report, counts, stale):
    coverage, gaps = _sections(report)
    reasons = {r for s in (coverage, gaps) for r in _items(s, "reasons") if isinstance(r, str)}
    if not (counts or coverage or gaps or "intent" in report or report.get("restored") or report.get("restore_failed")):
        return "empty"
    if report.get("historical") is True:
        return "historical"
    if rollback_failed(report):
        return "restore_failed"
    if stale or report.get("stale") is True:
        return "stale"
    if report.get("restored") is True:
        return "restored"
    if (reasons & {"stale", "stale_review", "request_changed"}
            or any(isinstance(r, dict) and r.get("evidence_error") == "stale"
                   for r in _items(report, "rows"))):
        return "stale"
    if counts["fail"] or "mismatch" in reasons:
        return "failed"
    if "intent" in report:
        intent = report.get("intent")
        if isinstance(intent, dict) and any(isinstance(r, dict) and r.get("status") == "fail"
                                            for r in _items(intent, "readings")):
            return "failed"
        return "partial"  # spatial hypotheses are not user confirmation
    # The absence of a coverage check (e.g. manual reassessment of prior goals)
    # must not certify the whole request, even when all measured rows match.
    target, revision = report.get("target"), report.get("revision")
    if (counts["pass"] and not counts["unknown"] and coverage.get("complete") is True
            and ("target" not in report or isinstance(target, str) and target.strip())
            and ("revision" not in report or type(revision) is int and revision > 0)
            and isinstance(report.get("gaps", {}), dict)
            and all(report.get(k, False) is False for k in ("historical", "restored", "restore_failed", "stale"))
            and all(s.get(k, []) == [] for s in (coverage, gaps)
                    for k in ("unconfirmed", "reasons", "uncovered", "outputs"))
            and not gaps.get("repairable") and not gaps.get("retryable")):
        return "verified"
    return "partial"


def summarize_report(report, *, stale=False):
    """Return plain display text and row counts. Never derive success from agent prose."""
    if not isinstance(report, dict):
        report = {}
    counts = Counter(status for _, status in report_rows(report))
    state = _state(report, counts, stale)
    spans = uncovered_spans(report)
    zh = current_lang() == "zh"
    title = _TITLES[state][0 if zh else 1]
    values = ((counts["pass"], "已核对 {} 项", "{} checked"),
              (counts["fail"], "偏差 {} 项", "{} mismatched"),
              (counts["unknown"], "未确认 {} 项", "{} unverified"),
              (len(spans), "未覆盖 {} 处", "{} uncovered"))
    parts = [(ch if zh else en).format(n) for n, ch, en in values if n]
    if isinstance(report.get("intent"), dict):
        intent = report["intent"]
        stage = intent.get("stage")
        if state == "partial":
            if stage == "document":
                title = "方案假设待确认" if zh else "Assumptions need review"
            else:
                title = "方案尚未发布" if zh else "Design not published"
        if state == "failed" and stage == "candidate":
            title = "试建未通过核对" if zh else "Trial failed checks"
        if state in ("failed", "partial"):
            checks = [r for r in _items(intent, "readings") if isinstance(r, dict)]
            measured = sum(r.get("status") == "pass" for r in checks)
            if checks:
                parts.append((f"方案核对 {measured}/{len(checks)}" if zh
                              else f"Design checks {measured}/{len(checks)}"))
    if state in ("restored", "restore_failed"):
        parts.insert(0, "候选结果" if zh else "Candidate")
    elif state == "stale":
        parts = ["旧结果仅供参考" if zh else "Previous readings only"]
    elif state == "partial" and not spans and not counts["unknown"] and "intent" not in report:
        parts.append("仅限已列项目" if zh else "Listed checks only")
    return dict(state=state, title=title, detail=" · ".join(parts), total=sum(counts.values()),
                passed=counts["pass"], failed=counts["fail"], unknown=counts["unknown"],
                uncovered=len(spans))
