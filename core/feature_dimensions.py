"""World dimensions are typed edges of the plan, never executable formulas.

Only declared length slots may consume a dimension. The compiler retains
the source values for an independent check against upstream B-reps.
"""
from __future__ import annotations


def _vector(path, value, size=3):
    if isinstance(value, list) and len(value) == size:
        for i, item in enumerate(value):
            yield f"{path}[{i}]", item


def bounds_anchor(anchor):
    return (isinstance(anchor, list) and len(anchor) == 3
            and all(k in ("min", "center", "max") for k in anchor))


def scalar_slots(node, fields):
    # Walk declared scalar slots only, never arbitrary dictionaries, operation
    # names, selector labels, offsets of affine expressions or their factors.
    for key in sorted(fields):
        value = node.get(key)
        if key in ("radius", "height", "angle", "count", "distance", "gap", "span"):
            yield key, value
        elif key in ("size", "origin", "start", "via", "end", "offset", "step", "anchor"):
            if key != "anchor" or node["op"] == "attach" and not bounds_anchor(value):
                yield from _vector(key, value)
        elif key == "profile" and isinstance(value, list) and 3 <= len(value) <= 129:
            for i, point in enumerate(value):
                yield from _vector(f"profile[{i}]", point, 2)
        elif key in ("reference", "source") and isinstance(value, dict):
            yield from _vector(key + ".position", value.get("position"))
            yield key + ".distance", value.get("distance")
            yield key + ".radius", value.get("radius")
            adjacent = value.get("adjacent")
            if isinstance(adjacent, dict):
                yield key + ".adjacent.radius", adjacent.get("radius")


def parse_dimension(value):
    """Return the source, quantity and world axis, or None for malformed tokens."""
    if not isinstance(value, str) or not value.startswith("@"):
        return None
    parts = value[1:].split(".")
    if (len(parts) == 3 and parts[0].isidentifier() and parts[1] in ("min", "max", "center", "size")
            and parts[2] in ("X", "Y", "Z")):
        return parts[0], parts[1], "XYZ".index(parts[2])


def dimension_slots(node, fields):
    """Inspect only supported inputs. Expressions are flat and bounded."""
    for path, value in scalar_slots(node, fields):
        if isinstance(value, str) and value.startswith("@"):
            yield path, value
        elif isinstance(value, dict) and isinstance(value.get("terms"), dict):
            for key in value["terms"]:
                if isinstance(key, str) and key.startswith("@"):
                    yield path, key


def quantity(low, high, field, axis):
    a, b = low[axis], high[axis]
    return {"min": a, "max": b, "center": a / 2 + b / 2, "size": b - a}[field]


def parent_edges(node):
    """All immediate dependencies of a compiled node, with stable edge roles."""
    edges = [(k, node[k]) for k in ("input", "left", "right") if k in node]
    if node["op"] == "attach":
        edges.append(("reference", node["reference"]["node"]))
    sources = dict.fromkeys(parse_dimension(key)[0] for key in node.get("dimensions", {}))
    edges.extend(("dimension", key) for key in sources)
    return edges
