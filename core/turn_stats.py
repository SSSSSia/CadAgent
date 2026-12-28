"""Bounded, numeric session history. No text, tool arguments or provider identifiers."""
from __future__ import annotations

from datetime import datetime

MAX_TURNS = 200
METRICS = ("prompt_tokens", "completion_tokens", "total_tokens")
RESULTS = ("finished", "incomplete", "failed", "cancelled")


def _int(value, limit):
    return type(value) is int and 0 <= value <= limit


def clean_turn(raw):
    if not isinstance(raw, dict) or raw.get("result") not in RESULTS:
        return None
    counts = ("requests", "extractions", "tools", "failures")
    times = ("wall_ms", "model_ms", "tool_ms")
    if (any(not _int(raw.get(key), 10**6) for key in counts)
            or any(not _int(raw.get(key), 10**10) for key in times)
            or not _int(raw.get("ended"), 253402300799)
            or raw["extractions"] > raw["requests"] or raw["failures"] > raw["tools"]
            or not isinstance(raw.get("usage"), dict)):
        return None
    entry = {k: raw[k] for k in (*counts, *times, "ended", "result")}
    values = entry["usage"] = {}
    for key in METRICS:
        data = raw["usage"].get(key)
        if (isinstance(data, (tuple, list)) and len(data) == 2 and _int(data[0], raw["requests"])
                and data[0] > 0 and _int(data[1], 2 * 10**9 * data[0])):
            if key != "completion_tokens" and data[1] < data[0]:
                continue
            values[key] = list(data)
    return entry


def clean_history(records):
    if not isinstance(records, list):
        return []
    return [turn for value in records[-MAX_TURNS:] if (turn := clean_turn(value)) is not None]


def totals(records):
    rows = clean_history(records)
    data = {key: sum(row[key] for row in rows)
            for key in ("requests", "extractions", "tools", "failures", "wall_ms", "tool_ms", "model_ms")}
    data["usage"] = {}
    for key in METRICS:
        samples = [row["usage"][key] for row in rows if key in row["usage"]]
        if samples:
            data["usage"][key] = [sum(x) for x in zip(*samples)]
    return data


def estimate_cost(data, input_rate, output_rate):
    """A full estimate needs rates and both token fields for every request."""
    if not data["requests"]:
        return 0.
    if any(type(price) not in (int, float) or not 0 <= price < 10**10 for price in (input_rate, output_rate)):
        return None
    amount = 0.
    for key, price in zip(METRICS[:2], (input_rate, output_rate)):
        count, tokens = data["usage"].get(key, (0, 0))
        if count != data["requests"]:
            return None
        amount += tokens * price / 1_000_000
    return amount


def timestamp(entry):
    try:
        return datetime.fromtimestamp(entry["ended"]).strftime("%Y-%m-%d %H:%M:%S")
    except (OSError, OverflowError, ValueError):
        return "—"
