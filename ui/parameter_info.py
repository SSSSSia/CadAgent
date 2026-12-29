"""Read-only editor metadata. No guessing units from names or parameter values."""
from __future__ import annotations

from dataclasses import dataclass

from core.feature_bindings import _scalars
from core.feature_dimensions import parent_edges
from core.feature_plan import compile_plan


@dataclass(frozen=True)
class ParameterInfo:
    name: str
    dimension: str = "unknown"
    fields: tuple[str, ...] = ()
    affected: tuple[str, ...] = ()

    def matches(self, group, search, *, changed):
        if group == "changed" and not changed:
            return False
        if group == "shared" and len(self.fields) < 2:
            return False
        if group.startswith("node:"):
            if not any(f.partition(".")[0] == group[5:] for f in self.fields):
                return False
        elif group not in ("all", "changed", "shared", self.dimension):
            return False
        query = search.strip().casefold().removeprefix("$")
        return not query or any(query in value.casefold() for value in (self.name, *self.fields))


def _dimension(path):
    if path == "angle":
        return "angle"
    if path == "count":
        return "count"
    if path.split("[")[0] in {
        "size", "origin", "height", "radius", "start", "end", "profile", "distance", "offset",
        "step", "anchor", "reference.position", "reference.radius", "reference.adjacent.radius",
        "reference.distance", "source.position", "source.radius", "source.adjacent.radius", "source.distance", "gap",
    }:
        return "length"
    return "unknown"


def parameter_index(params, plan):
    """Associate drivers with exact input paths and downstream features in build order."""
    if plan is None:
        return {key: ParameterInfo(key) for key in params}
    raw = {node["id"]: node for node in plan["nodes"]}
    fields = {key: [] for key in params}
    dimensions = {key: set() for key in params}
    direct = set()
    influences = {}
    for node in compile_plan(plan):
        name = node["id"]
        used = set().union(*(influences[parent] for _, parent in parent_edges(node)))
        for path, terms, offset in _scalars(raw[name]):
            for key, factor in terms.items():
                if key.startswith("@"):
                    continue
                fields[key].append(f"{name}.{path}")
                dimensions[key].add(_dimension(path))
                # An arbitrary coefficient can map a scalar to any unit. Require
                # at least one identity binding and agreement across all uses.
                if len(terms) == 1 and factor == 1 and offset == 0:
                    direct.add(key)
                used.add(key)
        influences[name] = used
    return {key: ParameterInfo(
        key, next(iter(units)) if key in direct and len(units) == 1 else "unknown",
        tuple(fields[key]), tuple(name for name, drivers in influences.items() if key in drivers),
    ) for key, units in dimensions.items()}


def prior_sources(state, previous):
    """Previous goals are reminders, never fresh evidence or new constraints."""
    if not isinstance(previous, dict) or not state or any(
            not state.get(k) or state[k] != previous.get(k) for k in ("target", "identity")):
        return ()
    from agent.design_state import previous_constraints
    try:
        return tuple(row["source"] for row in previous_constraints(previous))
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError, OverflowError):
        return ()
