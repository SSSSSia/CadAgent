"""Pure geometry analysis — shape type inference, face detection, description.

Operates on plain data structures (dataclasses), no FreeCAD dependencies.
FreeCAD-specific extraction happens in core/doc_analyzer.py.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import NamedTuple

# ---------------------------------------------------------------------------
# Analysis thresholds (mm-based defaults, S2-B15 — importable/overridable in
# one place instead of buried in function signatures)
# ---------------------------------------------------------------------------
MIN_PLANAR_AREA_MM2 = 100.0        # planar face must exceed this area to report
HOLE_POSITION_TOLERANCE_MM = 1e-3  # hole-pattern position matching tolerance
SYMMETRY_TOLERANCE_MM = 1.0        # face-center mirror matching tolerance
SYMMETRY_AREA_TOLERANCE_MM2 = 1.0  # mirrored face area difference tolerance
WALL_MAX_THICKNESS_RATIO = 0.15    # wall thickness / largest bbox dimension
WALL_MIN_AREA_MM2 = 50.0           # planar face must exceed this to count as wall
ZERO_VOLUME_EPS = 1e-9             # |volume| below this counts as degenerate
TINY_VOLUME_RATIO = 1e-6           # volume/bbox-volume below this is suspicious
COMPLEX_FACE_COUNT = 20            # above this, call the shape "complex"


class TopologyIssue(NamedTuple):
    """A topology problem: stable machine code + human-readable message.

    Consumers must branch on ``code`` (never on message text) so rewording a
    message can never silently change classification (S2-B10).
    """
    code: str
    message: str

    def __str__(self) -> str:
        return self.message


@dataclass
class FaceInfo:
    geom_type: str
    area: float = 0.0
    normal: tuple | None = None
    radius: float | None = None
    center: tuple | None = None
    axis: tuple | None = None
    cone_half_angle: float | None = None
    cylinder_side: str | None = None  # inner/outer only for complete cylindrical walls
    axial_range: tuple[float, float] | None = None
    ends: tuple[str, str] = ("unknown", "unknown")  # low/high, in world coordinates


@dataclass(frozen=True)
class HoleInfo:
    """A measured, axis-aligned bore. Steps run from low to high coordinate."""
    center: tuple[float, float, float]
    axis: tuple[float, float, float]
    radius: float  # smallest radius across the bore
    depth: float
    through: bool | None
    steps: tuple[tuple[float, float], ...]  # (radius, length) per step
    ends: tuple[str, str] = ("unknown", "unknown")  # measured low/high opening evidence


@dataclass
class SolidInfo:
    faces: list[FaceInfo] = field(default_factory=list)


@dataclass
class ShapeInfo:
    bound_box: dict = field(default_factory=dict)  # XMin,XMax,YMin,YMax,ZMin,ZMax
    volume: float = 0.0
    faces: int = 0
    edges: int = 0
    vertices: int = 0
    center_of_mass: tuple | None = None
    solids: list[SolidInfo] = field(default_factory=list)
    shape_type: str = ""         # "Solid", "Compound", "Shell", etc.
    solid_count: int = 0         # number of disconnected solids


def infer_shape_type(info: ShapeInfo) -> str | None:
    """Best-effort shape classification. Labels are heuristic — all are
    prefixed with 'Likely' so the LLM does not treat them as facts."""
    solids = info.solids
    if len(solids) > 1:
        return "Likely multi-solid assembly"
    if len(solids) == 1:
        has_cylinder = False
        has_cone = False
        has_sphere = False
        has_helix = False
        all_planar = True
        for face in solids[0].faces:
            gt = face.geom_type
            if gt == "Cylinder":
                has_cylinder = True
                all_planar = False
            elif gt == "Cone":
                has_cone = True
                all_planar = False
            elif gt == "Sphere":
                has_sphere = True
                all_planar = False
            elif gt == "Helix":
                has_helix = True
                all_planar = False
            elif gt not in ("Plane",):
                all_planar = False
        # Simple primitives win over the face-count shortcut: a tessellated
        # cylinder used to be mislabeled "Complex boolean result" (S2-B16).
        if all_planar and len(solids[0].faces) == 6:
            return "Likely box"
        if has_helix:
            return "Likely threaded part"
        if has_cone and not has_cylinder and not has_sphere:
            return "Likely cone/frustum"
        if has_sphere and not has_cylinder and not has_cone:
            return "Likely sphere"
        if has_cylinder and not has_cone and not has_sphere and not any(
            f.cylinder_side == "inner" for f in solids[0].faces
        ):
            return "Likely cylinder"
    total_faces = sum(len(s.faces) for s in solids)
    if total_faces > COMPLEX_FACE_COUNT:
        return "Likely complex boolean result"
    return None


def detect_planar_faces(info: ShapeInfo, min_area: float = MIN_PLANAR_AREA_MM2) -> list[str]:
    plane_groups: list[tuple[tuple, list[float]]] = []
    for solid in info.solids:
        for face in solid.faces:
            if face.geom_type != "Plane":
                continue
            area = face.area
            if area < min_area:
                continue
            n_tuple = face.normal or (0.0, 0.0, 0.0)
            found = False
            for i, (gn, areas) in enumerate(plane_groups):
                dot = abs(gn[0] * n_tuple[0] + gn[1] * n_tuple[1] + gn[2] * n_tuple[2])
                if dot > 0.99:
                    plane_groups[i][1].append(area)
                    found = True
                    break
            if not found:
                plane_groups.append((n_tuple, [area]))

    result = []
    for normal, areas in plane_groups:
        count = len(areas)
        avg_area = sum(areas) / count
        n_str = f"({normal[0]:.2f},{normal[1]:.2f},{normal[2]:.2f})"
        if count >= 2:
            result.append(f"{count} parallel planes, normal={n_str}, avg area={avg_area:.1f} mm2")
        else:
            result.append(f"1 plane, normal={n_str}, area={avg_area:.1f} mm2")
    return result


def detect_conical_faces(info: ShapeInfo) -> list[str]:
    result = []
    seen: list[tuple[float, float]] = []
    for solid in info.solids:
        for face in solid.faces:
            if face.geom_type != "Cone":
                continue
            r = face.radius
            angle = face.cone_half_angle
            info_str = ""
            if r is not None:
                info_str += f"R={r:.1f}mm"
            if angle is not None:
                info_str += f", half-angle={angle:.1f}deg"
            if face.axis:
                info_str += f", axis=({face.axis[0]:.2f},{face.axis[1]:.2f},{face.axis[2]:.2f})"
            if face.center:
                info_str += f", apex=({face.center[0]:.1f},{face.center[1]:.1f},{face.center[2]:.1f})"
            key = (round(r, 1) if r else 0, round(angle, 1) if angle else 0)
            if key not in seen:
                seen.append(key)
                result.append(info_str)
    return result


def detect_spherical_faces(info: ShapeInfo) -> list[str]:
    result = []
    seen_radii: list[float] = []
    for solid in info.solids:
        for face in solid.faces:
            if face.geom_type != "Sphere":
                continue
            r = face.radius
            info_str = f"R={r:.1f}mm" if r is not None else "R=?"
            if face.center:
                info_str += f", center=({face.center[0]:.1f},{face.center[1]:.1f},{face.center[2]:.1f})"
            if r is not None and not any(abs(r - sr) < 0.1 for sr in seen_radii):
                seen_radii.append(r)
                result.append(info_str)
    return result


def detect_helical_faces(info: ShapeInfo) -> list[str]:
    count = 0
    for solid in info.solids:
        for face in solid.faces:
            if face.geom_type == "Helix":
                count += 1
    if count == 0:
        return []
    return [f"{count} helical face(s) detected — likely thread feature"]


def _check_circular_pattern(
    centers: list[tuple], tolerance: float
) -> tuple[float, int] | None:
    if len(centers) < 3:
        return None
    n = len(centers)
    cx = sum(c[0] for c in centers) / n
    cy = sum(c[1] for c in centers) / n
    cz = sum(c[2] for c in centers) / n
    dists = [((c[0]-cx)**2 + (c[1]-cy)**2 + (c[2]-cz)**2) ** 0.5 for c in centers]
    avg_dist = sum(dists) / n
    if avg_dist < tolerance:
        return None
    if all(abs(d - avg_dist) < tolerance for d in dists):
        return (avg_dist, n)
    return None


def _check_linear_pattern(
    centers: list[tuple], tolerance: float
) -> tuple[float, int] | None:
    if len(centers) < 2:
        return None
    c0, c1 = centers[0], centers[-1]
    dx, dy, dz = c1[0]-c0[0], c1[1]-c0[1], c1[2]-c0[2]
    line_len = (dx*dx + dy*dy + dz*dz) ** 0.5
    if line_len < tolerance:
        return None
    ux, uy, uz = dx/line_len, dy/line_len, dz/line_len
    projections = []
    for c in centers:
        vx, vy, vz = c[0]-c0[0], c[1]-c0[1], c[2]-c0[2]
        t = vx*ux + vy*uy + vz*uz
        px, py, pz = c0[0]+t*ux, c0[1]+t*uy, c0[2]+t*uz
        perp = ((c[0]-px)**2 + (c[1]-py)**2 + (c[2]-pz)**2) ** 0.5
        if perp > tolerance:
            return None
        projections.append(t)
    projections.sort()
    spacings = [projections[i+1] - projections[i] for i in range(len(projections)-1)]
    avg_spacing = sum(spacings) / len(spacings)
    if avg_spacing < tolerance:
        return None
    if all(abs(s - avg_spacing) < tolerance for s in spacings):
        return (avg_spacing, len(centers))
    return None


def _solid_holes(solid: SolidInfo) -> list[HoleInfo]:
    # Group by axis line, never by radius alone. Two blind holes opposite
    # each other stay distinct if material separates their axial intervals.
    axes: dict[tuple, list[FaceInfo]] = {}
    for f in solid.faces:
        if (f.geom_type != "Cylinder" or f.cylinder_side != "inner"
                or not f.axial_range or not f.radius or not f.center or not f.axis):
            continue
        i = max(range(3), key=lambda j: abs(f.axis[j]))
        key = (i, *(round(f.center[j], 6) for j in range(3) if j != i))
        axes.setdefault(key, []).append(f)

    result = []
    for (index, *_), walls in axes.items():
        segments: list[list[FaceInfo]] = []
        for wall in sorted(walls, key=lambda f: f.axial_range[0]):
            if (not segments
                    or abs(segments[-1][-1].axial_range[1] - wall.axial_range[0]) > 1e-6):
                segments.append([])
            segments[-1].append(wall)

        for group in segments:
            first, last = group[0], group[-1]
            ends = (first.ends[0], last.ends[1])
            if ends == ("closed", "closed"):
                continue  # enclosed void
            through = None
            if ends == ("open", "open"):
                through = True
            elif "closed" in ends and "open" in ends:
                through = False
            lo, hi = first.axial_range[0], last.axial_range[1]
            center = list(first.center)
            center[index] = (lo + hi) / 2
            steps = tuple((f.radius, f.axial_range[1] - f.axial_range[0]) for f in group)
            result.append(HoleInfo(
                center=tuple(center), axis=tuple(float(i == index) for i in range(3)),
                radius=min(r for r, _ in steps), depth=hi - lo, through=through, steps=steps, ends=ends,
            ))
    return result


def extract_holes(info: ShapeInfo) -> list[HoleInfo]:
    """Return measured cylindrical bores, merging adjacent counterbore stages.

    A missing or ambiguous measurement must never be treated as proof of
    passage. Only through=True confirms the full stock span on that axis.
    """
    return [hole for solid in info.solids for hole in _solid_holes(solid)]


def _coordinates(point: tuple) -> str:
    parts = (f"{x:.3f}".rstrip("0").rstrip(".") for x in point)
    return "(" + ",".join("0" if value == "-0" else value for value in parts) + ")"


def detect_hole_patterns(
    info: ShapeInfo,
    radius_tolerance: float = 1e-6,
    position_tolerance: float = HOLE_POSITION_TOLERANCE_MM,
) -> list[str]:
    """Describe bores and layout per solid, including isolated central holes."""
    result = []
    for solid in info.solids:
        groups: dict[tuple, list[HoleInfo]] = {}
        for hole in _solid_holes(solid):
            profile = tuple(
                (round(r / radius_tolerance) if radius_tolerance > 0 else r, round(length, 6))
                for r, length in hole.steps
            )
            plane = round(hole.center[hole.axis.index(1)], 6)
            groups.setdefault((hole.axis, plane, hole.through, profile), []).append(hole)

        for group in groups.values():
            hole = group[0]
            centers = [h.center for h in group]
            count = len(group)
            kind = {True: "through", False: "blind", None: "through status unknown"}[hole.through]
            desc = (f"{count} hole{'s' if count != 1 else ''}, Ø{2 * hole.radius:.3f}mm, "
                    f"{kind}, depth={hole.depth:.3f}mm, axis={'XYZ'[hole.axis.index(1)]}")
            if len(hole.steps) > 1:
                steps = ", ".join(f"Ø{2 * r:.3f}×{length:.3f}" for r, length in hole.steps[:8])
                if len(hole.steps) > 8:
                    steps += ", ..."
                desc += f", steps (low to high, mm)=[{steps}]"
            circle = _check_circular_pattern(centers, position_tolerance)
            if circle:
                center = tuple(sum(c[i] for c in centers) / count for i in range(3))
                i, j = [k for k, a in enumerate(hole.axis) if not a]
                angles = sorted(math.atan2(c[j] - center[j], c[i] - center[i]) for c in centers)
                intervals = [b - a for a, b in zip(angles, angles[1:] + [angles[0] + math.tau])]
                uniform = all(abs(a - math.tau / count) * circle[0] <= position_tolerance
                              for a in intervals)
                spacing = f"pitch={360 / count:.3f}deg" if uniform else "uneven angular spacing"
                desc = (f"Circular hole pattern: {desc}, PCD={circle[0] * 2:.3f}mm, "
                        f"pattern center={_coordinates(center)}, {spacing}")
            elif linear := _check_linear_pattern(centers, position_tolerance):
                desc = f"Linear hole pattern: {desc}, spacing={linear[0]:.3f}mm"
            positions = ", ".join(_coordinates(c) for c in sorted(centers)[:8])
            if count > 8:
                positions += f", ... +{count - 8}"
            result.append(f"{desc}, centers XYZ (mm)={positions}")
    return result


def _bore_summary(info: ShapeInfo) -> list[str]:
    holes = detect_hole_patterns(info)
    lines = [f"  {desc}" for desc in holes[:8]]
    if len(holes) > 8:
        lines.append(f"  ... {len(holes) - 8} additional hole groups omitted")
    cylinders = [f for s in info.solids for f in s.faces if f.geom_type == "Cylinder"]
    if any(f.cylinder_side is None or (f.cylinder_side == "inner" and not f.axial_range)
           for f in cylinders):
        lines.append("  Other cylindrical faces: hole count and through status unknown.")
    return lines


def detect_symmetry(
    info: ShapeInfo,
    tolerance: float = SYMMETRY_TOLERANCE_MM,
    area_tolerance: float = SYMMETRY_AREA_TOLERANCE_MM2,
) -> list[str]:
    com = info.center_of_mass
    if com is None:
        return []
    face_list: list[dict] = []
    for solid in info.solids:
        for face in solid.faces:
            if face.center is None:
                continue
            face_list.append({
                "geom_type": face.geom_type,
                "radius": face.radius,
                "center": face.center,
                "area": face.area,
                "matched": False,
            })
    if len(face_list) < 2:
        return []
    result = []
    planes = [("YZ", 0), ("XZ", 1), ("XY", 2)]
    for plane_name, axis_idx in planes:
        for fl in face_list:
            fl["matched"] = False
        symmetric_count = 0
        for i, fa in enumerate(face_list):
            if fa["matched"]:
                continue
            # Check if face lies on the symmetry plane (self-symmetric)
            on_plane = abs(fa["center"][axis_idx] - com[axis_idx]) < tolerance
            if on_plane:
                fa["matched"] = True
                symmetric_count += 1
                continue
            mirrored = list(fa["center"])
            mirrored[axis_idx] = 2 * com[axis_idx] - mirrored[axis_idx]
            mirrored_t = tuple(mirrored)
            for j, fb in enumerate(face_list):
                if j == i or fb["matched"]:
                    continue
                if fa["geom_type"] != fb["geom_type"]:
                    continue
                if fa["radius"] is not None and fb["radius"] is not None:
                    if abs(fa["radius"] - fb["radius"]) > 0.1:
                        continue
                if abs(fa["area"] - fb["area"]) > area_tolerance:
                    continue
                dist = sum(
                    (mirrored_t[k] - fb["center"][k]) ** 2 for k in range(3)
                ) ** 0.5
                if dist < tolerance:
                    fa["matched"] = True
                    fb["matched"] = True
                    symmetric_count += 2
                    break
        total = len(face_list)
        ratio = symmetric_count / total if total > 0 else 0
        if ratio > 0.8:
            result.append(
                f"Symmetric about {plane_name} plane "
                f"({symmetric_count}/{total} faces matched)"
            )
    return result


def detect_wall_thickness(
    info: ShapeInfo,
    max_thickness_ratio: float = WALL_MAX_THICKNESS_RATIO,
    min_area: float = WALL_MIN_AREA_MM2,
) -> list[str]:
    bb = info.bound_box
    max_dim = max(
        bb.get("XMax", 0) - bb.get("XMin", 0),
        bb.get("YMax", 0) - bb.get("YMin", 0),
        bb.get("ZMax", 0) - bb.get("ZMin", 0),
        1.0,
    )
    planes_info: list[tuple[tuple, tuple, float]] = []
    for solid in info.solids:
        for face in solid.faces:
            if face.geom_type != "Plane" or face.normal is None:
                continue
            if face.area < min_area or face.center is None:
                continue
            planes_info.append((face.normal, face.center, face.area))
    result = []
    seen_thicknesses: list[float] = []
    for i in range(len(planes_info)):
        ni, ci, _ = planes_info[i]
        for j in range(i + 1, len(planes_info)):
            nj, cj, _ = planes_info[j]
            dot = abs(ni[0]*nj[0] + ni[1]*nj[1] + ni[2]*nj[2])
            if dot < 0.99:
                continue
            dist = abs(
                (cj[0]-ci[0])*ni[0] + (cj[1]-ci[1])*ni[1] + (cj[2]-ci[2])*ni[2]
            )
            if dist < 0.1:
                continue
            ratio = dist / max_dim
            if ratio < max_thickness_ratio:
                if not any(abs(dist - st) < 0.5 for st in seen_thicknesses):
                    seen_thicknesses.append(dist)
                    result.append(
                        f"Thin wall: {dist:.1f}mm thick "
                        f"(normal=({ni[0]:.2f},{ni[1]:.2f},{ni[2]:.2f}))"
                    )
    return result


def detect_topology_issues(info: ShapeInfo) -> list[TopologyIssue]:
    """Detect topology problems as structured (code, message) pairs.

    Consumers branch on code — never on message text. Volume sanity:
    negative → NEGATIVE_VOLUME; zero with solids present → NO_VOLUME;
    tiny relative to the bounding box → TINY_VOLUME (S2-B8).
    """
    issues: list[TopologyIssue] = []
    if info.solid_count == 0:
        issues.append(TopologyIssue("NO_SOLID", "No solid components."))
    elif info.solid_count > 1:
        issues.append(
            TopologyIssue("MULTI_SOLID", f"{info.solid_count} separate solids.")
        )
    if info.shape_type == "Compound":
        issues.append(TopologyIssue("COMPOUND_SHAPE", "Compound shape."))
    if info.volume < 0:
        issues.append(
            TopologyIssue(
                "NEGATIVE_VOLUME", f"Negative volume ({info.volume:.1f} mm3)."
            )
        )
    elif info.solid_count >= 1 and abs(info.volume) <= ZERO_VOLUME_EPS:
        issues.append(
            TopologyIssue(
                "NO_VOLUME",
                f"Degenerate solid with zero volume ({info.volume:.3g} mm3).",
            )
        )
    else:
        bb = info.bound_box
        bb_vol = (
            (bb.get("XMax", 0) - bb.get("XMin", 0))
            * (bb.get("YMax", 0) - bb.get("YMin", 0))
            * (bb.get("ZMax", 0) - bb.get("ZMin", 0))
        )
        if (
            info.solid_count >= 1
            and bb_vol > 0
            and 0 < info.volume < bb_vol * TINY_VOLUME_RATIO
        ):
            issues.append(
                TopologyIssue(
                    "TINY_VOLUME",
                    f"Suspiciously small volume ({info.volume:.3g} mm3) "
                    f"relative to bounding box ({bb_vol:.3g} mm3).",
                )
            )
    return issues


def _topology_hints(issues: list[TopologyIssue]) -> list[str]:
    """Generate actionable hints based on topology codes."""
    hints = []
    codes = {i.code for i in issues}
    if "NO_SOLID" in codes:
        hints.append(
            "  >> Cannot be used in boolean ops (fuse/cut). "
            "Use Part.makeBox/makeCylinder instead of makePolygon+extrude."
        )
    if "NEGATIVE_VOLUME" in codes:
        hints.append(
            "  >> Inside-out geometry — check winding order or reverse construction."
        )
    if "NO_VOLUME" in codes:
        hints.append(
            "  >> Degenerate solid (zero volume) — rebuild with positive-volume "
            "primitives that actually overlap."
        )
    if "MULTI_SOLID" in codes:
        hints.append(
            "  >> Shapes must PHYSICALLY OVERLAP for fuse() to merge into one solid. "
            "Extend one shape INTO the other by at least 0.5mm. "
            "Re-calling fuse() on non-overlapping shapes will NOT help."
        )
    elif "COMPOUND_SHAPE" in codes and "NO_SOLID" not in codes:
        hints.append(
            "  >> Extract solid: if shape.Solids: shape = shape.Solids[0]"
        )
    return hints


def describe_shape(info: ShapeInfo) -> str:
    lines = []
    bb = info.bound_box
    lines.append(
        f"  Bounding box: "
        f"X[{bb.get('XMin', 0):.1f}~{bb.get('XMax', 0):.1f}] "
        f"Y[{bb.get('YMin', 0):.1f}~{bb.get('YMax', 0):.1f}] "
        f"Z[{bb.get('ZMin', 0):.1f}~{bb.get('ZMax', 0):.1f}]"
    )
    x_len = bb.get("XMax", 0) - bb.get("XMin", 0)
    y_len = bb.get("YMax", 0) - bb.get("YMin", 0)
    z_len = bb.get("ZMax", 0) - bb.get("ZMin", 0)
    lines.append(f"  Overall: {x_len:.1f} x {y_len:.1f} x {z_len:.1f} mm")
    if abs(info.volume) > 0.01:
        lines.append(f"  Volume: {info.volume:.1f} mm3")

    lines.append(
        f"  Faces: {info.faces}, "
        f"Edges: {info.edges}, "
        f"Vertices: {info.vertices}"
    )

    if info.center_of_mass:
        com = info.center_of_mass
        lines.append(f"  Center of mass: ({com[0]:.1f}, {com[1]:.1f}, {com[2]:.1f})")

    shape_type = infer_shape_type(info)
    if shape_type:
        lines.append(f"  Inferred type: {shape_type}")

    topo_issues = detect_topology_issues(info)
    if topo_issues:
        lines.append("  Topology warnings:")
        for issue in topo_issues:
            lines.append(f"    - {issue.message}")
        for hint in _topology_hints(topo_issues):
            lines.append(hint)
    elif info.solid_count == 1:
        lines.append("  Topology: single manifold solid (OK)")

    cylinders = []
    for solid in info.solids:
        for face in solid.faces:
            if face.geom_type == "Cylinder" and face.radius is not None:
                r = face.radius
                info_str = f"R={r:.1f}mm"
                if face.center:
                    info_str += f", center=({face.center[0]:.1f},{face.center[1]:.1f},{face.center[2]:.1f})"
                if face.axis:
                    info_str += f", axis=({face.axis[0]:.2f},{face.axis[1]:.2f},{face.axis[2]:.2f})"
                if not any(abs(r - c_r) < 0.1 for c_r, _ in cylinders):
                    cylinders.append((r, info_str))

    if cylinders:
        lines.append("  Detected cylindrical features:")
        for _, info_str in cylinders:
            lines.append(f"    - Cylinder {info_str}")

    planes = detect_planar_faces(info)
    if planes:
        lines.append("  Detected planar features:")
        for info_str in planes:
            lines.append(f"    - {info_str}")

    cones = detect_conical_faces(info)
    if cones:
        lines.append("  Detected conical features:")
        for desc in cones:
            lines.append(f"    - Cone {desc}")

    spheres = detect_spherical_faces(info)
    if spheres:
        lines.append("  Detected spherical features:")
        for desc in spheres:
            lines.append(f"    - Sphere {desc}")

    helices = detect_helical_faces(info)
    if helices:
        lines.append("  Detected thread features:")
        for desc in helices:
            lines.append(f"    - {desc}")

    lines.extend(_bore_summary(info))

    sym = detect_symmetry(info)
    if sym:
        lines.append("  Symmetry:")
        for desc in sym:
            lines.append(f"    - {desc}")

    walls = detect_wall_thickness(info)
    if walls:
        lines.append("  Thin-wall structures:")
        for desc in walls:
            lines.append(f"    - {desc}")

    return "\n".join(lines)


def describe_shape_concise(info: ShapeInfo) -> str:
    """Compact shape description for LLM context (~4 lines per object).

    Focuses on what the agent needs to verify: dimensions, volume,
    solid count, topology and bounded bore measurements. Omits symmetry
    and wall-thickness analysis.
    """
    bb = info.bound_box
    x_len = bb.get("XMax", 0) - bb.get("XMin", 0)
    y_len = bb.get("YMax", 0) - bb.get("YMin", 0)
    z_len = bb.get("ZMax", 0) - bb.get("ZMin", 0)

    lines = [
        f"  Type: {info.shape_type}, {info.solid_count} solid(s), "
        f"Vol: {info.volume:.1f} mm3",
        f"  Size: {x_len:.1f} x {y_len:.1f} x {z_len:.1f} mm",
    ]

    if info.center_of_mass:
        com = info.center_of_mass
        lines.append(f"  CoM: ({com[0]:.1f}, {com[1]:.1f}, {com[2]:.1f})")

    diameters = sorted({2 * f.radius for s in info.solids for f in s.faces
                        if f.cylinder_side == "outer" and f.radius}, reverse=True)
    if diameters:
        sizes = ", ".join(f"Ø{d:.3f}mm" for d in diameters[:8])
        lines.append(f"  Outer cylindrical surfaces: {sizes}{', ...' if len(diameters) > 8 else ''}")
    lines.extend(_bore_summary(info))

    topo_issues = detect_topology_issues(info)
    if topo_issues:
        lines.append(f"  Topology: {'; '.join(i.message for i in topo_issues)}")
    elif info.solid_count == 1:
        lines.append("  Topology: single manifold solid (OK)")

    return "\n".join(lines)
