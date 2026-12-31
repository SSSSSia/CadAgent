"""Compact, Qt-independent rendering of individual requirement checks."""
from __future__ import annotations

from collections import Counter
from html import escape
import re

from ui.report_state import MEASUREMENT_KINDS, report_rows, rollback_failed, summarize_report
from ui.strings import t
from ui.intent_report import render_intent
from ui.theme import ThemeColors


_PRIORITY = {"fail": 0, "unknown": 1, "pass": 2}


def _text(value, compact):
    if compact:
        # Qt's HTML subset does not support overflow-wrap. Let long unbroken
        # tokens wrap without splitting the markup or dropping measurements.
        value = re.sub(r"([!-~]{24})(?=[!-~])", r"\1" + "\u200b", value)
    return escape(value)


def _source(row: dict) -> str:
    value = row.get("source")
    return value if isinstance(value, str) and value else "—"


_GAP_LABELS = {
    "pending_edit": "gap_pending", "pending_output": "gap_pending", "comparison_pending": "gap_comparison",
    "unrecognized": "gap_unrecognized", "insufficient_scope": "gap_uncovered", "uncovered": "gap_uncovered",
    "unsupported": "gap_unsupported", "unavailable": "gap_unavailable", "stale": "gap_stale",
    "request_changed": "gap_stale", "mismatch": "gap_mismatch", "unprotected": "gap_unprotected",
    "rollback_failed": "design_rollback_unknown",
}


def render_design_report(report: dict, colors: ThemeColors, *, compact=False, stale=False, links=(), related=()) -> str:
    """Keep each measured condition separate, including shared request excerpts."""
    if not isinstance(report, dict) or not isinstance(report.get("rows"), list):
        return ""
    state = summarize_report(report, stale=stale)["state"]
    if state == "empty":
        return ""
    rows = [(i, row, status) for i, (row, status) in enumerate(report_rows(report))]
    coverage = report.get("coverage")
    gaps = report.get("gaps")
    reasons = gaps.get("reasons") if isinstance(gaps, dict) else None
    sources = Counter(_source(row) for _, row, _ in rows)
    current = {_source(r) for _, r, _ in rows if not r.get("inherited") and r.get("kind") != "preserve"}
    rows.sort(key=lambda pair: (pair[0] not in related, _PRIORITY[pair[2]], pair[1].get("status") == "pass",
                                compact and pair[1].get("inherited") is True))
    past = state in ("historical", "stale")
    palette = {
        "fail": colors.status_error,
        "unknown": colors.status_idle,
        "pass": colors.status_idle if past else colors.status_success,
    }
    title = escape(t("design_historical" if past else "design_title"))
    revision = report.get("revision")
    if type(revision) is int and revision > 0:
        title += " · " + escape(t("design_revision", revision=revision))
    target = report.get("target")
    if not compact and isinstance(target, str) and target and not re.search(r"\\|^/|:/", target):
        title += " · " + escape(target)
    # Make rejected geometry unmistakable even in a restored chat. If the
    # flags disagree, never claim that rollback was successful.
    notice = ""
    if rollback_failed(report):
        notice = t("design_rollback_unknown")
    elif report.get("restored") is True:
        notice = t("design_rejected")
    if notice:
        title += f'<br><span style="color:{colors.status_error};">{escape(notice)}</span>'
    if state == "stale":
        title += f'<br><span style="color:{colors.status_idle};">{escape(t("gap_stale"))}</span>'
    labels = []
    if isinstance(reasons, list):
        labels = list(dict.fromkeys(_GAP_LABELS[r] for r in reasons if isinstance(r, str) and r in _GAP_LABELS))
    if isinstance(coverage, dict) and not past and not (compact and notice):
        complete = state == "verified"
        color = colors.status_idle if complete else colors.status_error
        label = t("design_covered" if complete else "design_partial")
        if not (compact and not complete and (labels or report.get("intent"))):
            title += f'<br><span style="color:{color};">{escape(label)}</span>'
    for key in labels:
        if (key == "design_rollback_unknown" and notice) or (key == "gap_stale" and state == "stale"):
            continue
        title += f'<br><span style="color:{colors.status_error};">{escape(t(key))}</span>'
    hypotheses = render_intent(report.get("intent"), colors, past=past)
    if not rows:
        if compact and hypotheses and title == escape(t("design_title")):
            return hypotheses
        return f"<p><b>{title}</b></p>" + hypotheses
    measured_header = t("design_candidate" if notice else "design_measured")
    html = ['<table width="100%" cellspacing="0" cellpadding="5">']
    if compact:
        # Keep the title distinct from coverage limits and warning text.
        heading, _, notes = title.partition("<br>")
        info = f'<br><span style="font-size:13px">{notes}</span>' if notes else ""
        html.append(f'<tr><td style="padding:6px 6px 12px"><b>{heading}</b>{info}</td></tr>')
    else:
        html.extend([
            f'<tr><td colspan="3" bgcolor="{colors.preview_bg}"><b>{title}</b></td></tr>',
            f'<tr style="color:{colors.status_idle};">'
            f'<td width="39%">{escape(t("design_source"))}</td>'
            f'<td width="36%">{escape(measured_header)}</td>'
            f'<td width="25%">{escape(t("design_status"))}</td></tr>',
        ])
    sep = "&nbsp;&nbsp;" if compact else "<br>"
    for i, (original_index, row, status) in enumerate(rows):
        source = _source(row)
        measured = row.get("measured")
        actual = _text(str(measured), compact) if type(measured) in (str, int, float) and measured != "" else "—"
        if (compact and status == "unknown" and row.get("status") == "pass"
                and actual != "—" and not past):
            actual += f'<br><span style="color:{colors.status_idle};">{escape(t("design_reading_gap"))}</span>'
        kind = row.get("kind")
        axis = row.get("axis")
        shared_material = (kind == "material" and row.get("inherited") is True
                           and source not in ("", "—") and source in current)
        if not (compact and shared_material) and isinstance(kind, str) and kind in MEASUREMENT_KINDS and (
                sources[source] > 1 or axis in ("X", "Y", "Z") or kind == "material"):
            label = t(f"design_{kind}")
            if axis in ("X", "Y", "Z"):
                label = f"{axis} {label}"
            actual = f'<span style="color:{colors.status_idle};">{escape(label)}</span>{sep}{actual}'
        tags = []
        if shared_material:
            if compact:
                source = t("design_updated_material")
            else:
                tags.append(t("design_updated_material"))
        elif row.get("inherited") is True:
            tags.append(t("design_inherited"))
        if kind == "preserve":
            tags.append(t("design_preserve"))
        original = _text(source, compact)
        if tags:
            badge = escape(" · ".join(tags))
            original = f'<span style="color:{colors.status_idle};">{badge}</span>{sep}{original}'
        mark = f'<b style="color:{palette[status]};">{escape(t("design_" + status))}</b>'
        if compact:
            bg = colors.chat_bg if i % 2 else colors.preview_bg
            if original_index in links and not past and not notice:
                if original_index in related:
                    bg = colors.user_bubble_bg
                    mark = escape(t("view_related")) + " · " + mark
                actual += '<br>' + '&nbsp;&nbsp;&nbsp;·&nbsp;&nbsp;&nbsp;'.join(
                    f'<a style="color:{colors.button_primary};font-size:13px;text-decoration:none" '
                    f'href="{action}:{original_index}">{escape(t(key))} ›</a>'
                    for action, key in (("highlight", "view_highlight"), ("locate", "view_locate")))
            html.append(
                f'<tr><td bgcolor="{bg}" style="padding:10px 9px">{mark}&nbsp;&nbsp;{original}<br>'
                f'<span style="color:{colors.status_idle};">{escape(measured_header)}</span>&nbsp;&nbsp;{actual}</td></tr>'
            )
            continue
        html.append(
            f'<tr valign="top"><td>{original}</td><td>{actual}</td>'
            f'<td>{mark}</td></tr>'
        )
    return "".join(html) + "</table>" + hypotheses
