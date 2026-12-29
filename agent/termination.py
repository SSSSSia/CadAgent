"""Resolve a blocked user-specified exit from the actual cutting profile."""
from __future__ import annotations

import math
import re

from core.design_intent import distinct_requirements, spatial_point_spans
from core.local_changes import _volume
from core.spatial_checks import EPS, _bounds, _distance
from core.spatial_relations import backing_requirement, reverse_axis
from core.termination import extend_endpoint, slide_tool


def _literal_exit(request, spec):
    """Do not authorize removal from a model-selected sample or a guessed size."""
    anchors = list(distinct_requirements(request))
    if (len(anchors) != 1 or spec["kind"] != "opening"
            or not {"at", "axis"} <= anchors[0].keys()
            or any(spec.get(k) != v for k, v in anchors[0].items())):
        return False
    for a, b in reversed(spatial_point_spans(request)):
        request = request[:a] + request[b:]
    return not re.search(r"\d|禁止|不许|不要|不得|避免|\b(?:never|not|without|avoid)\b", request, re.I)


def _cap(face, i, location, sign):
    import Part
    if not isinstance(face.Surface, Part.Plane):
        return False
    normal = face.normalAt(0, 0)
    return (sign * normal[i] > 1 - 1e-10 and
            all(abs(v.Point[i] - location) <= EPS for v in face.Vertexes))


def _swept_end(stock, cutter, shape, spec, span):
    """Reconstruct the old tool and the missing slab from its real end face.

    Require a single wall up to a planar stock end. A crossing found by a ray
    is only a hint. An unrelated void, side exit or other material change
    anywhere in the full profile disqualifies the extension.
    """
    import Part
    from FreeCAD import Vector
    from agent.feature_model import _confirm_geometry

    if any(len(s.Solids) != 1 for s in (stock, cutter, shape)):
        return None
    i = "XYZ".index(spec["axis"][1])
    positive = spec["axis"][0] == "+"
    sign = 1 if positive else -1
    bounds = _bounds(cutter)
    far = _bounds(stock)[int(positive)][i]
    near = bounds[int(positive)][i]
    gap = sign * (far - near)
    if gap <= 10 * EPS or abs(span[0][i]-near) > EPS or abs(span[1][i]-far) > EPS:
        return None
    start = Vector(*spec["at"])
    if (not cutter.isInside(start, EPS, True)
            or _distance(Part.makeCompound(cutter.Faces), Part.Vertex(start)) <= 10 * EPS):
        return None
    end, = [f for f in cutter.Faces if _cap(f, i, near, sign)]
    direction = Vector(*(sign if j == i else 0 for j in range(3)))
    _confirm_geometry(cutter, end.extrude(direction * (bounds[0][i] - bounds[1][i])))
    slab = end.extrude(direction * gap)
    other = [f for f in stock.Faces if not _cap(f, i, far, sign)]
    if len(other) == len(stock.Faces) or _distance(Part.makeCompound(other), slab) <= EPS:
        return None
    _confirm_geometry(slab, slab.common(shape))
    expected = shape.cut(slab)
    removed = _volume(slab)
    if (removed <= EPS or len(expected.Solids) != 1 or
            not math.isclose(_volume(shape) - _volume(expected), removed, rel_tol=0, abs_tol=EPS)):
        return None
    return gap, expected


def _reverse_exit(stock, cutter, shape, spec):
    """Only translate the existing prism. Never mirror a part or guess a floor.

    Opposite-handed datum errors have a unique distance if the given point
    lies on a proven stock symmetry plane. Reflection is an independent proof
    target only. The graph keeps its handedness, profile and existing drivers.
    """
    from FreeCAD import Vector
    from agent.feature_model import _confirm_geometry

    i = "XYZ".index(spec["axis"][1])
    sign = 1 if spec["axis"][0] == "+" else -1
    point = Vector(*spec["at"])
    normal = Vector(*(sign if j == i else 0 for j in range(3)))
    low, high = _bounds(stock)
    if abs((low[i] + high[i]) / 2 - point[i]) > EPS:
        return None
    lo, hi = _bounds(cutter)
    gap = sign * (2*point[i] - lo[i] - hi[i])
    if gap <= 10 * EPS:
        return None
    _confirm_geometry(stock, stock.mirror(point, normal))
    shifted = cutter.copy()
    shifted.translate(normal * gap)
    _confirm_geometry(shifted, cutter.mirror(point, normal))
    expected = shape.mirror(point, normal)
    _confirm_geometry(expected, stock.cut(shifted))
    return gap, expected


def resolve_exit(intent, plan, model, row, focus, review):
    """Only a private draft may have an end extended. Return a proof target too."""
    spec, reading = row["spec"], row["measured"]
    if (row["status"] != "fail" or len(focus) != 1 or not _literal_exit(intent.request, spec)
            or reading.get("material") is not False
            or reading.get("path_clearance", math.inf) > EPS or not reading.get("material_span")
            or (review and (review.guarded or any(
                r["kind"] != "solid_count" for r in review.requirements.rows)))):
        return None
    nodes = {n["id"]: n for n in plan["nodes"]}
    out = nodes[plan["output"]]
    name, = focus
    if out["op"] != "cut" or out["right"] != name or nodes[name]["op"] not in ("box", "cylinder", "extrude"):
        return None
    opposite = bool(spec.get("backed") and backing_requirement(intent.request, spec["axis"])
                    and reading.get("missing_walls") == [reverse_axis(spec["axis"])])
    if not opposite and reading.get("missing_walls") != []:
        return None
    stock, cutter = model.shapes[out["left"]], model.shapes[name]
    proof = _swept_end(stock, cutter, model.shape, spec, reading["material_span"])
    if proof and opposite:
        proof = _reverse_exit(stock, cutter, model.shape, spec)
    if proof:
        gap, expected = proof
        solve = slide_tool if opposite else extend_endpoint
        corrected = solve(plan, name, spec["axis"], gap)
        if corrected:
            revised, changes = corrected
            return revised, changes, expected
