"""Read-only projection of a validated feature plan in compiler order."""
from __future__ import annotations

from dataclasses import dataclass
from core.feature_bindings import bindings
from core.feature_dimensions import parent_edges
from core.feature_plan import compile_plan
from ui.parameter_info import parameter_index


@dataclass(frozen=True)
class Feature:
    name: str
    operation: str
    parents: tuple[tuple[str, str], ...]
    children: tuple[str, ...]
    drivers: tuple[str, ...]
    layer: int
    lane: int
    values: tuple[tuple[str, str], ...]
    links: tuple[str, ...] = ()


def _link(row):
    formula = row["formula"]
    factors = []
    for key, factor in formula["terms"].items():
        token = key if key.startswith("@") else "$" + key
        value = token if abs(factor) == 1 else f"{abs(factor):.9g} × {token}"
        sign = (" − " if factors else "−") if factor < 0 else (" + " if factors else "")
        factors.append(sign + value)
    if offset := formula["offset"]:
        factors.append((" − " if offset < 0 else " + ") + f"{abs(offset):.9g}")
    return f"{row['path']} ← {''.join(factors)} = {row['value']:.9g}"


def _value(value):
    if isinstance(value, list):
        if len(value) > 4:
            return f"[{len(value)}]"
        return "(" + ", ".join(map(_value, value)) + ")"
    if type(value) in (int, float):
        return f"{value:.9g}"
    if isinstance(value, dict):
        return ", ".join(f"{k}={_value(v)}" for k, v in value.items() if k != "node")
    return str(value)


def features(plan, *, selector_text=None):
    compiled = compile_plan(plan)
    params = parameter_index(plan.get("params", {}), plan)
    drivers = {n["id"]: [] for n in compiled}
    for name, info in params.items():
        for node in dict.fromkeys(f.partition(".")[0] for f in info.fields):
            drivers[node].append(name)
    links = {n["id"]: [] for n in compiled}
    if any(n.get("dimensions") for n in compiled):
        for row in bindings(plan):
            if "formula" in row:
                links[row["node"]].append(_link(row))
    levels, lanes, inputs = {}, {}, {}
    children = {n["id"]: [] for n in compiled}
    for node in compiled:
        name = node["id"]
        deps = parent_edges(node)
        for _, source in deps:
            if name not in children[source]:
                children[source].append(name)
        inputs[name] = tuple(deps)
        levels[name] = max((levels[p] for _, p in deps), default=-1) + 1
    result = {}
    for node in compiled:
        name = node["id"]
        level = levels[name]
        lane = lanes.get(level, 0)
        lanes[level] = lane + 1
        values = tuple((k, selector_text(v) if selector_text and k in ("reference", "source") else _value(v))
                       for k, v in node.items()
                       if k not in {"id", "op", "input", "left", "right", "dimensions"})
        result[name] = Feature(name, node["op"], inputs[name], tuple(children[name]), tuple(drivers[name]),
                               level, lane, values, tuple(links[name]))
    return result


def descendants(graph, name):
    found = set()
    for node in graph.values():
        if node.name == name or node.name in found:
            found.update(node.children)
    return [key for key in graph if key in found]


def graph_key(state):
    if not state or not state.get("identity") or not state.get("record"):
        return None
    return state["identity"], state["record"]


def failed_node(result):
    # Use structured diagnostics only. Never infer a node from arbitrary tool text.
    info = getattr(result, "diagnostic", None)
    if not isinstance(info, dict):
        return ""
    node = info.get("node")
    return node if type(node) is str and len(node) <= 64 and node.isidentifier() else ""
