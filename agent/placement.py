"""Resolve relative placements on private B-reps and verify the transformed geometry.

A translation uses world centroids or named extrema. Mating uses oriented
planes. Coaxial alignment uses the actual axis, even on a partial cylinder.
Only a copy of the input is ever moved. No subshape numbers are persisted.
"""
from __future__ import annotations

import math

from agent.feature_references import _candidates, reference_part
from core.coordinates import AXES
from core.feature_plan import FeatureError
from core.spatial_checks import _bounds, _distance

_EPS = 1e-6
_ANGLE = 1e-7


def _bounds_anchor(shape, selector):
    from FreeCAD import Vector
    low, high = _bounds(shape)
    at = selector.get("at", ("center",) * 3)
    return Vector(*(a if k == "min" else b if k == "max" else (a+b)/2
                    for a, b, k in zip(low, high, at, strict=True)))


def _center(part, kind, coaxial):
    # A partial circular edge's length centroid is generally off axis.
    if coaxial and kind == "circle":
        return part.Curve.Center
    point = part.CenterOfMass
    if coaxial and kind == "cylinder":
        surface = part.Surface
        return surface.Center + surface.Axis * (point - surface.Center).dot(surface.Axis)
    return point


def _resolve(shape, spec, path, coaxial):
    if spec.get("kind") == "bounds":
        return _bounds_anchor(shape, spec), None
    part = reference_part(shape, spec, path)
    return _center(part, spec["kind"], coaxial), part


def _vector(part, kind):
    if kind == "plane":
        return part.normalAt(0, 0)
    if kind == "line":
        return part.Curve.Direction
    if kind == "circle":
        return part.Curve.Axis
    return part.Surface.Axis


def _rotation(a, b):
    """Minimum rotation, fixing the otherwise arbitrary half-turn axis."""
    from FreeCAD import Vector, Rotation

    cross = a.cross(b)
    sine = cross.Length
    cosine = max(-1.0, min(a.dot(b), 1.0))
    if sine > 1e-12:
        return Rotation(cross, math.degrees(math.atan2(sine, cosine)))
    if cosine > 0:
        return Rotation()
    basis = min((Vector(*AXES[k]) for k in "XYZ"), key=lambda e: abs(a.dot(e)))
    return Rotation(a.cross(basis), 180.0)


def _moved_part(shape, spec, before, center, direction, mode, path):
    """Locate the transformed subshape anew. A transform alone is not a measurement."""
    kind = spec["kind"]
    if kind == "bounds":
        if math.dist(_bounds_anchor(shape, spec), center) > _EPS:
            raise FeatureError("placement_mismatch", "World bounds anchor did not reach its target.", path)
        return None
    filters = {"kind": kind}
    if kind in ("circle", "cylinder"):
        filters["radius"] = (before.Curve if kind == "circle" else before.Surface).Radius
    matches = []
    for part in _candidates(shape, filters):
        if math.dist(_center(part, kind, mode == "coaxial"), center) > _EPS:
            continue
        axis = _vector(part, kind)
        if math.dist(axis, direction) > _ANGLE and (kind == "plane" or math.dist(-axis, direction) > _ANGLE):
            continue
        metric = "Area" if kind in ("plane", "cylinder") else "Length"
        if math.isclose(getattr(part, metric), getattr(before, metric), rel_tol=1e-8, abs_tol=1e-8):
            matches.append(part)
    if len(matches) != 1:
        raise FeatureError("placement_mismatch", "Cannot establish a unique placed face or edge at the "
                           "expected point and orientation. Narrow the source.", path)
    return matches[0]


def _mate(placed, fixed, face, other, normal, gap, path):
    from core.local_changes import _volume

    # A correct distance between two infinite planes is insufficient when
    # the actual trimmed faces miss or some other part overlaps the target.
    projected = face.copy()
    if gap:
        projected.translate(-normal * gap)
    overlap = projected.common(other)
    if overlap.isNull() or not overlap.isValid() or not overlap.Faces or not overlap.Area > 1e-8:
        raise FeatureError("placement_mismatch", "Selected planar regions do not overlap. "
                           "Check the in-plane offset and trimmed faces.", path)
    distance = _distance(placed, fixed)
    if not math.isclose(distance, gap, rel_tol=0, abs_tol=_EPS):
        raise FeatureError("placement_mismatch", f"Requested planar gap {gap:.9g} mm, actual "
                           f"minimum shape distance {distance:.9g} mm.", path)
    common = placed.common(fixed)
    if _volume(common, allow_empty=True) > 1e-8:
        raise FeatureError("placement_mismatch", "Solid interference prevents a planar mate.", path)


def place(node, shapes):
    """Solve, apply and check both endpoints in world coordinates."""
    from FreeCAD import Vector, Rotation

    path = node["id"]
    source = shapes[node["input"]]
    fixed = shapes[node["reference"]["node"]]
    ref = node["reference"]
    spec = node.get("source", {"kind": "bounds"})
    mode = node.get("align")
    try:
        target, other = _resolve(fixed, ref, path + ".reference", mode == "coaxial")
        if "anchor" in node:
            anchor, before = Vector(*node["anchor"]), None
        else:
            anchor, before = _resolve(source, spec, path + ".source", mode == "coaxial")
        direction = _vector(before, spec["kind"]) if before is not None else None
        offset = Vector(*node["offset"])
        rotation = Rotation()
        if mode == "mate":
            normal = other.normalAt(0, 0)
            if abs(normal.dot(offset)) > _EPS:
                raise FeatureError("invalid_value", "A mate offset lies in the target plane. Use gap for "
                                   "normal separation.", path + ".offset")
            direction = -normal
            rotation = _rotation(before.normalAt(0, 0), direction)
            target = target + normal * node.get("gap", 0.0)
        elif mode == "coaxial":
            # Selectors already checked parallelism. Their signed directions
            # specify which ends should face the same way after rotation.
            direction = Vector(*AXES[ref["direction"]])
            if direction.cross(offset).Length > _EPS:
                raise FeatureError("invalid_value", "A coaxial offset must lie along the target axis.",
                                   path + ".offset")
            rotation = _rotation(Vector(*AXES[spec["direction"]]), direction)
        center = target + offset
        delta = center - anchor
        if not all(math.isfinite(v) for v in delta):
            raise FeatureError("invalid_value", "Non-finite placement.", path + ".offset")
        moved = source.copy()
        if rotation.Angle:
            moved.rotate(anchor, rotation.Axis, math.degrees(rotation.Angle))
        moved.translate(delta)
        if not math.isclose(moved.Volume, source.Volume, rel_tol=1e-8, abs_tol=1e-7):
            raise FeatureError("placement_mismatch", "Rigid placement changed the input volume.", path)
        if "anchor" not in node:
            placed = _moved_part(moved, spec, before, center, direction, mode, path + ".source")
            if mode == "mate":
                _mate(moved, fixed, placed, other, normal, node.get("gap", 0.0), path + ".gap")
        return moved
    except FeatureError:
        raise
    except Exception as exc:
        raise FeatureError("placement_mismatch", "Could not verify the requested placement. "
                           "Check anchors, orientation and clearances.", path) from exc
