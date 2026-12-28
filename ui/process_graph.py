"""Read-only projection of a validated feature plan in compiler order."""
from __future__ import annotations

from dataclasses import dataclass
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


def features(plan):
    compiled = compile_plan(plan)
    params = parameter_index(plan.get("params", {}), plan)
    drivers = {n["id"]: [] for n in compiled}
    for name, info in params.items():
        for node in dict.fromkeys(f.partition(".")[0] for f in info.fields):
            drivers[node].append(name)
    levels, lanes, inputs = {}, {}, {}
    children = {n["id"]: [] for n in compiled}
    for node in compiled:
        name = node["id"]
        deps = [(field, node[field]) for field in ("input", "left", "right") if field in node]
        if node["op"] == "attach":
            deps.append(("reference", node["reference"]["node"]))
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
        values = tuple((k, _value(v)) for k, v in node.items() if k not in {"id", "op", "input", "left", "right"})
        result[name] = Feature(name, node["op"], inputs[name], tuple(children[name]), tuple(drivers[name]),
                               level, lane, values)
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
