"""Plain-text summaries of AI assumptions and spatial measurements for the Qt report."""
from __future__ import annotations

from html import escape
import math

from ui.strings import t


_KINDS = {"solids", "bounds", "filled", "void", "sealed_void", "opening", "connected", "separated", "sections",
          "open_void", "material_path", "clear_path"}


def _number(value):
    if type(value) in (float, int) and math.isfinite(value):
        return f"{value:.8g}"
    raise ValueError("No reading")


def _point(value):
    if not isinstance(value, list) or len(value) != 3:
        raise ValueError("Invalid point")
    return "(" + ", ".join(map(_number, value)) + ")"


def _target(spec):
    kind = spec["kind"]
    if kind not in _KINDS:
        raise ValueError("Unknown check")
    label = t("intent_" + kind)
    if kind == "solids":
        return label + " " + _number(spec["count"])
    if kind == "bounds":
        return label + " " + _point(spec["min"]) + " → " + _point(spec["max"]) + " mm"
    parts = [label, _point(spec["at"])]
    if kind == "sections":
        for field, key in (("material", "intent_solid"), ("clear", "intent_clear")):
            if spec[field]:
                parts.extend([t(key), ", ".join(spec[field])])
        return " ".join(parts)
    if "to" in spec:
        parts.extend(["→", _point(spec["to"])])
    if "axis" in spec:
        parts.append(str(spec["axis"]))
    if spec.get("backed"):
        parts.append(t("intent_backed"))
    if "radius" in spec:
        parts.extend([t("intent_radius"), _number(spec["radius"]), "mm"])
    elif kind in ("filled", "void"):
        parts.append(t("intent_point_only"))
    if "gap" in spec:
        parts.extend([t("intent_gap"), _number(spec["gap"]), "mm"])
    return " ".join(parts)


def _actual(data):
    if "reason" in data and data["reason"] != "disjoint_walls":
        return t("intent_unknown")
    if data.get("location") == "outside_bounds":
        return t("intent_outside")
    if "count" in data:
        return _number(data["count"])
    if "min" in data:
        return _point(data["min"]) + " → " + _point(data["max"]) + " mm"
    if "material_lengths" in data:
        lengths = data["material_lengths"]
        readings = ", ".join(f"{k} {_number(v)}" for k, v in lengths.items())
        if not readings:
            return t("intent_unknown")
        result = t("intent_crossed") + " (mm) " + readings
        if data.get("conflicts"):
            result += " · " + t("intent_conflicts") + " " + ", ".join(data["conflicts"])
        return result
    if "same_solid" in data:
        return t("intent_connected" if data["same_solid"] else "intent_separated")
    if "gap" in data:
        return t("intent_gap") + " " + _number(data["gap"]) + " mm"
    if "at" in data:
        return " / ".join(_actual(data[k]) for k in ("at", "to"))
    parts = []
    if "sealed" in data:
        parts.append(t("intent_sealed_void" if data["sealed"] else "intent_unsealed"))
        if exits := _items(data, "clear_exits"):
            parts.append(t("intent_exits") + " " + ", ".join(exits))
    if "length" in data:
        parts.append(t("intent_segment") + " " + _number(data["length"]) + " mm")
    if "back_material" in data:
        parts.append(t("intent_rear") + " " + str(data["back_axis"]) + " " + _number(data["back_material"]) + " mm")
    if lateral := data.get("lateral_material"):
        values = ", ".join(f"{k} {_number(v)}" for k, v in lateral.items())
        parts.append(t("intent_lateral") + " (mm) " + values)
    if data.get("reason") == "disjoint_walls":
        parts.append(t("intent_disjoint_walls"))
    if "path_clearance" in data:
        label = "intent_path_material" if data.get("material") and "length" in data else "intent_path"
        parts.append(t(label) + " " + _number(data["path_clearance"]) + " mm")
    elif "material" in data and not parts:
        parts.append(t("intent_solid" if data["material"] else "intent_air"))
    for field in ("material_span", "void_span"):
        if field in data:
            start, end = data[field]
            parts.append(t("intent_" + field) + " " + _point(start) + " → " + _point(end) + " mm")
    if data.get("missing_walls"):
        parts.append(t("intent_walls") + " " + ", ".join(data["missing_walls"]))
    if "clearance" in data and "path_clearance" not in data:
        parts.append(t("intent_clearance") + " " + _number(data["clearance"]) + " mm")
    return " · ".join(parts) or t("intent_unknown")


def _items(data, key):
    items = data.get(key)
    return items if isinstance(items, list) else []


def stopped_caption(data):
    """Only describe failed candidate probes. Never infer a failure from an unknown."""
    if isinstance(data, dict) and data.get("stage") == "candidate":
        labels = []
        for row in _items(data, "readings"):
            if not isinstance(row, dict) or row.get("status") != "fail":
                continue
            spec = row.get("spec")
            kind = spec.get("kind") if isinstance(spec, dict) else None
            if isinstance(kind, str) and kind in _KINDS and kind not in labels:
                labels.append(kind)
        if labels:
            return t("intent_limit_failed", names=t("intent_separator").join(t("intent_" + k) for k in labels[:3]))
    return t("intent_limit")


def concept_lines(data):
    """Only actual document observations. Do not summarize generated assumptions as facts."""
    if (not isinstance(data, dict) or data.get("stage") != "document"
            or not (rows := _items(data, "readings"))
            or any(not isinstance(r, dict) or r.get("status") != "pass" for r in rows)):
        return []
    lines, counts, walls, paths = [], [], [], []
    for row in rows:
        spec, actual = row.get("spec"), row.get("measured")
        if not isinstance(spec, dict) or not isinstance(actual, dict) or actual.get("reason"):
            continue
        if spec.get("kind") == "solids":
            count = actual.get("count")
            if type(count) is int and 0 < count < 10000 and count == spec.get("count"):
                counts.append(t("intent_body_count", count=count))
        if spec.get("kind") == "opening" and spec.get("backed") is True:
            stock = actual.get("back_material")
            if type(stock) in (int, float) and 0 < stock < 1e15:
                key = "intent_base_stock" if actual.get("back_axis") == "-Z" else "intent_rear_stock"
                walls.append(t(key, size=f"{stock:.6g}"))
        if spec.get("kind") == "sections" and actual.get("conflicts") == []:
            lengths = actual.get("material_lengths")
            for axis in "XYZ":
                if isinstance(lengths, dict) and all(
                        sign+axis in _items(spec, "clear") and type(lengths.get(sign+axis)) in (float, int)
                        and lengths[sign+axis] == 0 for sign in "+-"):
                    paths.append(t("intent_clear_section", axis=axis))
    size = data.get("size_mm")
    if isinstance(size, list) and len(size) == 3 and all(
            type(x) in (int, float) and 0 < x < 1e15 for x in size):
        lines.append(t("intent_observed_size", size=" × ".join(f"{x:.6g}" for x in size)))
    if counts:
        lines.append(counts[0])
    return lines + walls[:1] + paths[:1]


def render_intent(data, colors, *, past=False):
    if not isinstance(data, dict):
        return ""
    stage = data.get("stage")
    title = {"candidate": "intent_candidate", "document": "intent_live", "stale": "gap_stale"}
    muted = colors.status_idle
    html = []
    if stage == "pending" and (issues := _items(data, "anchor_conflicts")):
        html.append("<p><b>" + t("intent_anchor_conflict") + "</b><br>" + t("intent_pending") + "</p>")
        for issue in issues[:4]:
            try:
                html.append("<p>" + _point(issue["at"]) + " mm " + escape(issue["axis"]) + "</p>")
            except (TypeError, KeyError, ValueError, AttributeError, OverflowError):
                continue
        return "".join(html)
    if stage == "pending" and (issues := _items(data, "reference_conflicts")):
        html.append("<p><b>" + t("intent_reference_conflict") + "</b><br>" + t("intent_reference_only") + "</p>")
        for issue in issues[:13]:
            try:
                target = escape(_target(issue["spec"]))
                actual = escape(_actual(issue["reference"]))
                html.append(f'<p>{target}<br><span style="color:{muted}">{actual}</span></p>')
            except (ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError):
                continue
        return "".join(html)
    if issues := _items(data, "witness_bounds"):
        html.append("<p><b>" + t("intent_outside_plan") + "</b><br>" + t("intent_not_built") + "</p>")
        for issue in issues[:24]:
            try:
                point = _point(issue["point"])
                radius = _number(issue["radius"])
                allowed = _point(issue["min"]) + " → " + _point(issue["max"])
                html.append(f'<p>{point} · {t("intent_radius")} {radius} mm'
                            f'<br><span style="color:{muted}">{t("intent_allowed")} {allowed} mm</span></p>')
            except (TypeError, ValueError, KeyError, OverflowError):
                continue
        return "".join(html)
    if stage == "pending" and data.get("issue"):
        issue = data.get("issue")
        key = ("intent_conflicting" if issue in ("overlap", "gap", "duplicate", "count") else
               "intent_relation_missing" if issue == "missing_relation" else
               "intent_predicted_open" if issue == "predicted_open" else
               "intent_route_conflict" if issue == "route_conflict" else
               "intent_unlocated" if issue == "witness" else "intent_format")
        return "<p><b>" + t(key) + "</b><br>" + t("intent_pending") + "</p>"
    sources = [escape(s) for s in _items(data, "sources") if isinstance(s, str)]
    if sources:
        html.append(f'<p style="margin-bottom:10px"><b>{t("intent_sources")}</b><br>'
                    + " · ".join(sources) + "</p>")
    notes = [escape(n) for n in _items(data, "assumptions") if isinstance(n, str) and n.strip()]
    if notes:
        html.append(f'<p style="margin-bottom:4px"><b>{t("intent_description")}</b><br>• '
                    + "<br>• ".join(notes) + "</p>")
    html.append(f'<p style="color:{muted};font-size:13px">{t("intent_scope")}</p>')
    heading = t(title.get(str(stage), "intent_pending"))
    html.append(f'<p style="margin-top:12px;margin-bottom:5px"><b>{heading}</b></p>')
    details = []
    if data.get("reference_points") is True:
        details.append(t("intent_reference_points"))
    if data.get("graph_checks") is True:
        details.append(t("intent_graph_checks"))
    if stage == "document":
        for row in _items(data, "cut_sections")[:32]:
            try:
                text = t("intent_cut_section", source=row["source"], index=row["instance"],
                         size=_point(row["size_mm"]), origin=_point(row["min_mm"]))
                details.append(escape(text))
            except (TypeError, ValueError, KeyError, OverflowError):
                continue
    for row in _items(data, "clearances")[:32]:
        try:
            text = t("intent_protected_cut", source=row["source"], index=row["instance"],
                     removed=_number(row["removed_mm3"]), volume=_number(row["refilled_mm3"]))
            details.append(escape(text))
        except (TypeError, ValueError, KeyError, OverflowError):
            continue
    for row in _items(data, "refills")[:3]:
        try:
            text = t("intent_refill", source=row["source"], volume=_number(row["refilled_mm3"]))
            details.append(escape(text))
        except (TypeError, ValueError, KeyError, OverflowError):
            continue
    for event in _items(data, "adjustments"):
        if not isinstance(event, dict):
            continue
        try:
            path = escape(f'{event["node"]}.{event["path"]}')
            display = _point if isinstance(event["before"], list) else _number
            change = display(event["before"]) + " → " + display(event["after"])
            details.append(f'{t("intent_repair")} · {path} {change} mm')
        except (ValueError, OverflowError, KeyError, TypeError):
            continue
    html.append('<table width="100%" cellspacing="0" cellpadding="5">')
    sources = {}
    for item in _items(data, "witnesses")[:24]:
        if (isinstance(item, dict) and type(item.get("index")) is int
                and item.get("field") in ("at", "to") and isinstance(item.get("source"), str)):
            sources.setdefault(item["index"], {})[item["field"]] = item["source"][:80]
    rows = [(i-1, r) for i, r in enumerate(_items(data, "readings")) if isinstance(r, dict)]
    checks = []
    for index, row in rows:
        labels = ""
        try:
            expected = escape(_target(row["spec"]))
            if index in sources:
                labels = " → ".join(escape(sources[index].get(k, "XYZ"))
                                    for k in ("at", "to") if k in row["spec"])
            actual = escape(_actual(row["measured"]))
            if "back_material" in row["measured"] or "lateral_material" in row["measured"]:
                actual = actual.replace(" · ", "<br>")
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError):
            expected, actual = "—", t("intent_unknown")
        status = row.get("status")
        if status not in ("pass", "fail") or not actual or actual == t("intent_unknown"):
            status = "unknown"
        checks.append((status, expected, actual, labels))
    checks.sort(key=lambda item: ("fail", "unknown", "pass").index(item[0]))
    for i, (status, expected, actual, labels) in enumerate(checks):
        if labels:
            details.append(f'{t("intent_sample")} · {labels}<br>{expected}')
        color = muted if past or status == "unknown" else (
            colors.status_success if status == "pass" else colors.status_error)
        mark = t("design_" + status)
        bg = colors.preview_bg if i % 2 == 0 else colors.chat_bg
        html.append(f'<tr><td bgcolor="{bg}" style="padding:10px 9px">'
                    f'<b style="color:{color}">{mark}</b>　{expected}'
                    f'<br><span style="color:{muted}">{t("design_measured")}</span>　{actual}</td></tr>')
    html.append("</table>")
    if details:
        html.append(f'<p style="margin-top:12px;margin-bottom:5px"><b>{t("intent_technical")}</b></p>')
        html.extend(f'<p style="margin-bottom:6px;font-size:13px;color:{muted}">{line}</p>'
                    for line in details)
    return "".join(html)
