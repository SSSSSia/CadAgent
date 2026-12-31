"""Ephemeral host events for one synchronous CAD dispatch.

No assistant prose, tool arguments, geometry objects or stdout are forwarded.
Subscribing must never affect a transaction, produce a model call or change
what counts as evidence. A build event is an attempt, never a commit.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import wraps


@dataclass(frozen=True)
class Build:
    operations: tuple = ()
    # Internal feature identity for comparing like inputs across attempts.
    # Names are never used as user-visible descriptions.
    cutters: tuple = ()


_LISTENER = ContextVar("cadagent_build_events", default=None)


@contextmanager
def observing(listener):
    token = _LISTENER.set(listener)
    try:
        yield
    finally:
        _LISTENER.reset(token)


def notify(stage, detail=None):
    if listener := _LISTENER.get():
        try:
            listener(stage, detail)
        except Exception:
            # A closing view must not fail a build or interfere with rollback.
            pass


def _projection(fn):
    """Optional telemetry must stay independent of the geometry transaction."""
    @wraps(fn)
    def project(*args, **kwargs):
        if not _LISTENER.get():
            return
        try:
            fn(*args, **kwargs)
        except (KeyError, TypeError, IndexError, ValueError, AttributeError, ArithmeticError):
            # An unsupported field or a new reading shape has no safe label.
            return
    return project


@_projection
def proposing(nodes, dirty=None):
    """Only compiled, resolved operations. Avoid describing an old cache rebuild."""
    sources = {n["id"]: n for n in nodes}
    operations, cutters = [], []
    for node in nodes:
        if dirty is not None and node["id"] not in dirty:
            continue
        op = node["op"]
        if op not in operations:
            operations.append(op)
        if op == "cut":
            tool = sources[node["right"]]
            dims = ()
            if tool["op"] == "box":
                dims = tuple(zip("XYZ", tool["size"]))
            elif tool["op"] == "cylinder" and "axis" in tool:
                dims = ((tool["axis"][-1], tool["height"]),)
            for axis, value in dims:
                cutters.append(((node["id"], node["left"], tool["id"], tool["op"], axis), value))
    notify("proposal", Build(tuple(operations), tuple(cutters)))


@_projection
def proposed_checks(brief):
    """Only the kinds of checks selected before the build, never the authored text."""
    kinds = []
    for check in brief.data["checks"]:
        kind = check["kind"]
        if kind == "opening" and check.get("backed") is True:
            kind = "backed"
        if kind not in kinds:
            kinds.append(kind)
    notify("criteria", tuple(kinds))


@_projection
def observed_miss(rows):
    """Reduce a failed private measurement to a condition, without relaying text."""
    for row in rows:
        if row["status"] != "fail":
            continue
        spec, actual = row["spec"], row["measured"]
        kind = spec["kind"]
        if (kind == "opening" and spec.get("backed") is True and type(actual.get("back_material")) in (int, float)
                and actual["back_material"] == 0
                and actual.get("back_axis") in actual.get("missing_walls", ())):
            notify("miss", "no_floor" if actual["back_axis"] == "-Z" else "no_back")
            return
        if kind == "connected" and actual.get("same_solid") is False:
            notify("miss", "separate")
            return
        if kind == "opening" and actual.get("path_clearance") == 0 and actual.get("material_span"):
            axis, span = spec.get("axis"), actual["material_span"]
            if (axis in ("+X", "-X", "+Y", "-Y", "+Z", "-Z") and isinstance(span, (tuple, list))
                    and len(span) == 2 and all(isinstance(p, (tuple, list)) and len(p) == 3 for p in span)):
                i = "XYZ".index(axis[1])
                a, b = span[0][i], span[1][i]
                if all(type(x) in (int, float) and abs(x) < 1e12 for x in (a, b)) and a != b:
                    notify("barrier", (axis, abs(b - a)))
            notify("miss", "blocked")
            return
        if kind == "solids":
            notify("miss", "bodies")
            return
        if kind == "sections" and set(actual.get("conflicts", ())) & set(spec.get("clear", ())):
            for axis in spec.get("clear", ()):
                if axis in actual["conflicts"] and isinstance(actual.get("material_lengths"), dict):
                    notify("barrier", (axis, actual["material_lengths"].get(axis)))
                    break
            notify("miss", "obstructed")
            return
    notify("miss", "mismatch" if any(r["status"] == "fail" for r in rows) else "uncertain")
