"""
doc_analyzer — extract geometry info from a FreeCAD document as text context.

Thin adapter layer: extracts FreeCAD shape data into plain data structures
and delegates analysis to core/geometry_analyzer.py.
"""
from __future__ import annotations

import math

import FreeCAD

from core.geometry_analyzer import (
    ShapeInfo, SolidInfo, FaceInfo,
    describe_shape,
)


def _surface_type(surf) -> str:
    """FreeCAD exposes Part::GeomCylinder etc. through TypeId, not geomType."""
    name = getattr(surf, "TypeId", None)
    if isinstance(name, str) and name.startswith("Part::Geom"):
        return name.removeprefix("Part::Geom")
    name = getattr(surf, "geomType", None)
    if callable(name):
        name = name()
    return name if isinstance(name, str) else type(surf).__name__


def _classify_cylinder(info: FaceInfo, face, solid, stock) -> None:
    """Collect evidence for untrimmed cylindrical walls in a single solid.

    Surface.Center may be the *tool's* origin outside the stock. Use the
    trimmed face bounds for the actual endpoints. Partial rims, fillets,
    cross-drilled walls and oblique faces are not reliable bore measurements.
    """
    if not (info.axis and info.center and info.radius):
        return
    u0, u1, v0, v1 = face.ParameterRange
    if not math.isclose(u1 - u0, math.tau, abs_tol=1e-7):
        return
    if not math.isclose(info.area, math.tau * info.radius * (v1 - v0), rel_tol=1e-7):
        return
    u, v = (u0 + u1) / 2, (v0 + v1) / 2
    point, normal = face.valueAt(u, v), face.normalAt(u, v)
    # The normal is orthogonal to the axis, so the axial offset cancels.
    dot = sum((p - c) * n for p, c, n in zip(point, info.center, normal))
    if abs(dot) < 0.99 * info.radius:
        return
    info.cylinder_side = "inner" if dot < 0 else "outer"
    index = max(range(3), key=lambda i: abs(info.axis[i]))
    if any(abs(a) > 1e-7 for i, a in enumerate(info.axis) if i != index):
        return
    axis = "XYZ"[index]
    bounds = face.BoundBox
    lo, hi = getattr(bounds, axis + "Min"), getattr(bounds, axis + "Max")
    center = list(info.center)
    center[index] = (lo + hi) / 2
    info.center = tuple(center)
    if dot > 0 or solid is None:
        return
    info.axial_range = (lo, hi)
    if stock is None:
        stock = solid.BoundBox

    def end_condition(coord, limit, direction):
        if math.isclose(coord, limit, rel_tol=0, abs_tol=1e-6):
            return "open"
        # A shoulder around a smaller bore is not a closed floor. Check
        # the material *on the axis* immediately beyond the end of the wall.
        probe = list(center)
        probe[index] = coord + direction * min(1e-4, abs(limit - coord) / 2)
        if solid.isInside(FreeCAD.Vector(*probe), 1e-7, False):
            return "closed"
        return "unknown"

    info.ends = (
        end_condition(lo, getattr(stock, axis + "Min"), -1),
        end_condition(hi, getattr(stock, axis + "Max"), 1),
    )


def _extract_face_info(face, solid=None, stock=None) -> FaceInfo:
    surf = face.Surface
    geom_type = _surface_type(surf)
    area = face.Area if hasattr(face, "Area") else 0.0
    normal = None
    center = None
    axis = None
    cone_half_angle = None

    if geom_type == "Plane" and hasattr(face, "normalAt"):
        n = face.normalAt(0, 0)
        normal = (round(n.x, 2), round(n.y, 2), round(n.z, 2))

    # Radius-based surfaces (Cylinder, Sphere, Cone, Torus)
    radius = getattr(surf, "Radius", None)
    if radius is not None:
        c = getattr(surf, "Center", None)
        if c is not None:
            center = (c.x, c.y, c.z)
        a = getattr(surf, "Axis", None)
        if a is not None:
            axis = (a.x, a.y, a.z)

    # Cone-specific: half-angle
    if geom_type == "Cone":
        sa = getattr(surf, "SemiAngle", None)
        if sa is not None:
            cone_half_angle = round(abs(math.degrees(sa)), 2)
        apex = getattr(surf, "Apex", None)
        if apex is not None:
            center = (apex.x, apex.y, apex.z)

    # Plane center point (for symmetry and wall-thickness detection)
    if geom_type == "Plane" and center is None:
        if hasattr(face, "CenterOfMass"):
            c = face.CenterOfMass
            center = (c.x, c.y, c.z)
        elif hasattr(face, "BoundBox"):
            bb = face.BoundBox
            center = (
                (bb.XMin + bb.XMax) / 2,
                (bb.YMin + bb.YMax) / 2,
                (bb.ZMin + bb.ZMax) / 2,
            )

    info = FaceInfo(
        geom_type=geom_type, area=area, normal=normal,
        radius=radius, center=center, axis=axis,
        cone_half_angle=cone_half_angle,
    )
    if geom_type == "Cylinder":
        try:
            _classify_cylinder(info, face, solid, stock)
        except Exception:
            # Optional measurement failure must not invalidate the entire
            # document or turn an unverified cylinder into a through-hole.
            info.ends = ("unknown", "unknown")
    return info


def _extract_solid_info(solid) -> SolidInfo:
    # BoundBox traverses the BREP. Recomputing it for each hole is quadratic.
    stock = getattr(solid, "BoundBox", None)
    return SolidInfo(faces=[_extract_face_info(f, solid, stock) for f in solid.Faces])


def _extract_shape_info(shape) -> ShapeInfo:
    bb = shape.BoundBox
    com = getattr(shape, "CenterOfMass", None)
    solid_list = shape.Solids
    return ShapeInfo(
        bound_box={
            "XMin": bb.XMin, "XMax": bb.XMax,
            "YMin": bb.YMin, "YMax": bb.YMax,
            "ZMin": bb.ZMin, "ZMax": bb.ZMax,
        },
        volume=shape.Volume,
        faces=len(shape.Faces),
        edges=len(shape.Edges),
        vertices=len(shape.Vertexes),
        center_of_mass=(com.x, com.y, com.z) if com is not None else None,
        shape_type=shape.ShapeType,
        solid_count=len(solid_list),
        solids=[_extract_solid_info(solid) for solid in solid_list],
    )


def analyze_document(doc=None, concise: bool = False) -> str:
    """提取 FreeCAD 文档的几何信息，返回文本描述。

    Args:
        doc: FreeCAD Document (defaults to ActiveDocument).
        concise: If True, produce a compact summary (~4 lines per object)
                 instead of the full detailed analysis.  Used in
                 execute_code tool results to reduce LLM context bloat.
    """
    if doc is None:
        doc = FreeCAD.ActiveDocument
    if doc is None:
        return "(No active document)"

    lines = [f"Current document: '{doc.Name}', objects:"]

    for obj in doc.Objects:
        if not hasattr(obj, "Shape") or obj.Shape is None:
            continue
        if obj.Shape.isNull():
            continue

        lines.append(f"- '{obj.Label}' (type: {obj.TypeId})")
        record = getattr(obj, "CadAgentPlan", "")
        if record and getattr(obj, "Name", "").startswith("cqobj_"):
            from core.feature_plan import describe_plan
            try:
                lines.append(describe_plan(record))
            except (ValueError, TypeError, RecursionError):
                lines.append("Unreadable feature plan. Check the live geometry.")
        info = _extract_shape_info(obj.Shape)
        if concise:
            from core.geometry_analyzer import describe_shape_concise
            lines.append(describe_shape_concise(info))
        else:
            lines.append(describe_shape(info))

    return "\n".join(lines)


def analyze_all_documents() -> str:
    """Analyze all open FreeCAD documents and return combined context."""
    docs = FreeCAD.listDocuments()
    if not docs:
        return "(No documents open)"

    active_name = FreeCAD.ActiveDocument.Name if FreeCAD.ActiveDocument else ""
    lines = []
    for name, doc in docs.items():
        marker = " [ACTIVE]" if name == active_name else ""
        lines.append(f"=== Document: '{name}'{marker} ===")
        doc_analysis = analyze_document(doc)
        for line in doc_analysis.split("\n")[1:]:
            lines.append(line)
        lines.append("")

    return "\n".join(lines)
