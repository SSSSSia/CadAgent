"""Resolve semantic references on a freshly built shape, independent of face/edge order."""
from __future__ import annotations

import math

from core.coordinates import AXES
from core.feature_plan import FeatureError

_FACES = ("plane", "cylinder")
_TYPES = {
    "plane": "Part::GeomPlane",
    "cylinder": "Part::GeomCylinder",
    "line": "Part::GeomLine",
    "circle": "Part::GeomCircle",
}


def _matches(part, selector):
    kind = selector["kind"]
    geometry = part.Surface if kind in _FACES else part.Curve
    if geometry.TypeId != _TYPES[kind]:
        return False
    if "radius" in selector and not math.isclose(
        geometry.Radius, selector["radius"], rel_tol=0, abs_tol=1e-7
    ):
        return False
    if "direction" not in selector:
        return True
    axis = AXES[selector["direction"]]
    if kind == "plane":
        # normalAt respects the face orientation, unlike Surface.Axis.
        return math.dist(part.normalAt(0, 0), axis) <= 1e-7
    direction = geometry.Direction if kind == "line" else geometry.Axis
    return min(math.dist(direction, axis), math.dist(-direction, axis)) <= 1e-7


def _boundaries(face):
    # A seam on a periodic surface can move when it is rebuilt. It is not
    # a physical boundary of the face, and must not become an anchor.
    for edge in face.Edges:
        if not edge.Degenerated and not edge.isSeam(face):
            yield edge


def _incidence(parts, boundaries):
    """Reverse incidence for this evaluation only, ignoring boundary orientation."""
    index = {}
    for parent in parts:
        for child in boundaries(parent):
            index.setdefault(child.hashCode(), []).append((child, parent))

    def parents(child):
        # Hashes only narrow the search. Check topology even on a collision.
        return (p for item, p in index.get(child.hashCode(), ()) if child.isSame(item))

    return parents


def _candidates(shape, reference):
    """Adjacency requires shared topology, never just coincident coordinates."""
    faces = shape.Faces
    adjacent = reference.get("adjacent")
    if reference["kind"] in _FACES:
        candidates = faces
        if adjacent and adjacent["kind"] in _FACES:
            owners = _incidence(faces, _boundaries)

            def neighbours(face):
                return (other for edge in _boundaries(face) for other in owners(edge)
                        if not other.isSame(face))
        else:
            neighbours = _boundaries
    else:
        owners = _incidence(faces, _boundaries)
        candidates = [edge for edge in shape.Edges if any(owners(edge))]
        if adjacent and adjacent["kind"] not in _FACES:
            touching = _incidence(candidates, lambda edge: edge.Vertexes)

            def neighbours(edge):
                return (other for vertex in edge.Vertexes for other in touching(vertex)
                        if not other.isSame(edge))
        else:
            neighbours = owners
    for part in candidates:
        if not _matches(part, reference):
            continue
        center = part.CenterOfMass  # Area for a face, arc length for an edge.
        if "position" in reference:
            distance = math.dist(center, reference["position"])
            if distance > reference["distance"] + 1e-9:
                continue
        if adjacent and not any(_matches(other, adjacent) for other in neighbours(part)):
            continue
        yield part


def reference_part(shape, reference, path):
    """Resolve exactly one live topological element without a persistent index."""
    matches = _candidates(shape, reference)
    target = next(matches, None)
    if target is None:
        raise FeatureError("missing_reference", "No matching face or edge. Check the reference node, "
                           "direction, position, distance, radius and adjacency.", path)
    if next(matches, None) is not None:
        raise FeatureError("ambiguous_reference", "Multiple matching faces or edges. Narrow the "
                           "position, direction, radius or adjacency filters.", path)
    return target


def reference_point(shape, reference, path):
    """Legacy graph and assembly selectors keep their centroid semantics."""
    return reference_part(shape, reference, path).CenterOfMass


def attach(node, shapes):
    """Translate an existing anchor or solve a paired placement on a copy."""
    if "source" in node or node["reference"]["kind"] == "bounds":
        from agent.placement import place
        return place(node, shapes)

    from FreeCAD import Vector

    reference = node["reference"]
    target = reference_point(shapes[reference["node"]], reference, f"{node['id']}.reference")
    source = shapes[node["input"]]
    anchor = node.get("anchor")
    if anchor is None:
        anchor = source.optimalBoundingBox(False, False).Center
    delta = [t + d - a for t, d, a in zip(target, node["offset"], anchor)]
    if not all(math.isfinite(value) for value in delta):
        raise FeatureError("invalid_value", "Attachment translation must be finite.", f"{node['id']}.offset")
    result = source.copy()
    result.translate(Vector(*delta))
    return result
