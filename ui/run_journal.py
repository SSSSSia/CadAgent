"""Display-only turn counters. Never retain requests, responses, credentials or code."""
from __future__ import annotations

from collections import deque
from html import escape
import time

from ui.strings import t

_STATUS = {"ok": "panel_done", "checked": "panel_checked", "observed": "panel_observed",
           "unknown": "panel_unknown", "failed": "panel_bad", "busy": "panel_busy", "cancel": "panel_cancel"}


def seconds(elapsed):
    return t("panel_sec", n=max(0, elapsed))


def _usage(usage):
    # Count each field independently. A missing count is not a zero.
    if not isinstance(usage, dict):
        return {}
    values = {key: usage[key] for key in ("prompt_tokens", "completion_tokens", "total_tokens")
              if type(usage.get(key)) is int and 0 <= usage[key] < 10**9}
    if not any(values.values()):
        return {}
    if values.get("prompt_tokens") == 0:
        values.pop("prompt_tokens")
    if "total_tokens" not in values and "prompt_tokens" in values and "completion_tokens" in values:
        values["total_tokens"] = values["prompt_tokens"] + values["completion_tokens"]
    if values.get("total_tokens", 1) == 0:
        values.pop("total_tokens")
    return values


class Journal:
    """One in-memory activity page per turn. Replayed sessions never infer model costs."""

    def __init__(self, mode="empty", limit=0):
        self.started = time.monotonic()
        self.saved = False
        self.failures = 0
        self.graph_key = None
        self.mode = mode
        self.limit = limit
        self.entries = deque(maxlen=200)
        self.requests = self.extractions = self.tools = 0
        self.usage = {}
        self.request_seconds = self.tool_seconds = 0.
        self._pending = None
        self.layers = {}
        self.expanded = set()
        self.show_usage = False

    def _append(self, row):
        row["id"] = self.requests + self.tools
        if len(self.entries) == self.entries.maxlen:
            self.expanded.discard(self.entries[0]["id"])
        self.entries.append(row)
        if row["status"] in ("failed", "unknown") or row["advice"]:
            self.expanded.add(row["id"])

    def begin_request(self, extracting, layers):
        self.finish_request("unknown")
        self.requests += 1
        self.extractions += int(extracting)
        self.layers = layers.copy()
        row = dict(label=t("panel_extract") if extracting else t("panel_ask", n=self.requests),
                   status="busy", detail=t("turn_layers", estimate=sum(layers.values()), **layers),
                   advice="", seconds=None)
        self._pending = (time.monotonic(), row)
        self._append(row)

    def finish_request(self, status, usage=None):
        if self._pending is None:
            return
        (start, row), self._pending = self._pending, None
        row.update(status=status, seconds=time.monotonic() - start)
        self.request_seconds += row["seconds"]
        for key, n in _usage(usage).items():
            count, total = self.usage.get(key, (0, 0))
            self.usage[key] = count + 1, total + n
        if status == "failed":
            row["advice"] = t("request_help")
        if status != "ok":
            self.expanded.add(row["id"])

    def tool(self, feedback, elapsed=None):
        self.tools += 1
        self.failures += int(feedback["status"] == "failed")
        self.tool_seconds += elapsed or 0.
        self._append(dict(feedback, seconds=elapsed))

    def archive(self, session, result):
        """Record once, before the session save, including cancelled turns."""
        from core.turn_stats import MAX_TURNS, clean_turn
        if self.saved or self.mode not in ("agent", "local"):
            return
        row = clean_turn(dict(ended=int(time.time()), result=result,
                              wall_ms=max(0, round((time.monotonic() - self.started) * 1000)),
                              model_ms=round(self.request_seconds * 1000), tool_ms=round(self.tool_seconds * 1000),
                              requests=self.requests, extractions=self.extractions, tools=self.tools,
                              failures=self.failures, usage=self.usage))
        if row is not None:
            session.turn_stats = [*session.turn_stats[-(MAX_TURNS - 1):], row]
            self.saved = True

    def toggle(self, index):
        if any(row["id"] == index for row in self.entries):
            self.expanded.symmetric_difference_update({index})

    def heading(self):
        if self.mode == "history":
            return t("panel_events", count=len(self.entries))
        if self.mode == "local":
            return t("panel_local") + " · " + t("panel_tools", n=self.tools)
        if self.mode == "empty":
            return t("panel_ready")
        return t("panel_calls", calls=self.requests, limit=self.limit, extra=self.extractions, tools=self.tools)

    def _usage_html(self, colors):
        if self.mode != "agent":
            return ""
        time_summary = t("panel_timing", model=seconds(self.request_seconds), tools=seconds(self.tool_seconds))
        html = [f'<p style="color:{colors.status_idle}">{escape(time_summary)}</p>']
        html.append(f'<p><a style="color:{colors.button_primary}" href="usage:toggle">{("−" if self.show_usage else "+")} '
                    f'{escape(t("panel_usage"))}</a></p>')
        if not self.show_usage:
            return "".join(html)
        html.append(f'<p>{escape(t("panel_totals"))}</p>')
        for key, label in (("prompt_tokens", "panel_in"), ("completion_tokens", "panel_out"),
                           ("total_tokens", "panel_sum")):
            count, total = self.usage.get(key, (0, 0))
            value = f"{total:,}" if count else "—"
            html.append(f'{escape(t(label))}　<b>{value}</b>　({count}/{self.requests})<br>')
        if self.layers:
            layers = t("turn_layers", estimate=sum(self.layers.values()), **self.layers)
            html.append("<p>" + escape(layers).replace("\n", "<br>") + "</p>")
        html.append(f'<p style="color:{colors.status_idle}">{escape(t("panel_transport"))}</p>')
        return "".join(html)

    def html(self, colors):
        parts = [f"<p><b>{escape(self.heading())}</b></p>", self._usage_html(colors)]
        for row in self.entries:
            index = row["id"]
            opened = index in self.expanded
            status = row["status"]
            color = {"failed": colors.status_error, "checked": colors.status_success,
                     "unknown": colors.token_warn, "busy": colors.button_primary}.get(status, colors.status_idle)
            label = escape(row["label"])
            if row["detail"] or row["advice"] or row.get("reading"):
                label = f'<a style="color:{colors.button_primary}" href="step:{index}">{"−" if opened else "+"} {label}</a>'
            suffix = f'　{seconds(row["seconds"])}' if row["seconds"] is not None else ""
            parts.append(f'<p style="margin-top:10px"><b>{index}&nbsp;&nbsp;{label}</b>&nbsp;&nbsp;'
                         f'<span style="color:{color}">{escape(t(_STATUS[status]))}</span>'
                         f'<span style="color:{colors.status_idle}">{escape(suffix)}</span></p>')
            if opened:
                if row.get("reading"):
                    parts.append("<p>" + escape(row["reading"]).replace("\n", "<br>") + "</p>")
                for key in ("detail", "advice"):
                    if row[key]:
                        parts.append('<p style="margin-left:14px">' + escape(row[key]).replace("\n", "<br>") + "</p>")
        return "".join(parts)
