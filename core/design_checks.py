"""Compare explicit design requirements with world-space BREP measurements."""

from __future__ import annotations

import math
from functools import cached_property

from core.geometry_analyzer import extract_holes

_TOL = 1e-4  # absolute tolerance in mm (mm³ for volume)
_AXES = "XYZ"
_BORE_FIELDS = {
    "diameter",
    "count",
    "depth",
    "through",
    "axis",
    "pcd",
    "uniform",
    "centered",
    "center",
    "positions",
    "entry",
}


def _result(status, measured):
    return {"status": status, "measured": measured}


def _compare(ok, measured):
    return _result("pass" if ok else "fail", measured)


def _close(a, b):
    return math.isclose(a, b, abs_tol=_TOL, rel_tol=0)


def _fmt(value):
    return f"{value:.6f}".rstrip("0").rstrip(".") if abs(value) >= 5e-7 else "0"


def _axis(vector):
    if vector:
        for i, value in enumerate(vector):
            if abs(abs(value) - 1) < 1e-7 and all(
                abs(v) < 1e-7 for j, v in enumerate(vector) if j != i
            ):
                return _AXES[i]
    return None


class _Measurements:
    def __init__(self, shape):
        self.shape = shape
        self.used = set()
        self.pending = []
        self.located = []

    @cached_property
    def bounds(self):
        box = (
            self.shape.optimalBoundingBox(False, False)
            if hasattr(self.shape, "optimalBoundingBox")
            else self.shape.BoundBox
        )
        return [(getattr(box, a + "Min"), getattr(box, a + "Max")) for a in _AXES]

    @cached_property
    def info(self):
        from core.doc_analyzer import _extract_shape_info

        return _extract_shape_info(self.shape)

    @cached_property
    def cylinders(self):
        return [f for s in self.info.solids for f in s.faces if f.geom_type == "Cylinder"]

    @cached_property
    def holes(self):
        return sorted(extract_holes(self.info), key=lambda h: (h.axis, h.center, h.radius, h.depth))

    @cached_property
    def bore_uncertainty(self):
        if any(
            f.cylinder_side is None
            or (f.cylinder_side == "inner" and (not f.axial_range or not _axis(f.axis)))
            for f in self.cylinders
        ):
            return "存在斜孔或不完整圆柱面，无法可靠核对孔组"
        if any(
            f.geom_type not in {"Cylinder", "Plane", "Torus", "Sphere", "Cone"}
            for s in self.info.solids
            for f in s.faces
        ):
            return "存在无法识别的曲面，无法确认孔组"
        return ""

    def measure(self, spec):
        kind = spec["kind"]
        if kind == "unknown":
            return _result("unknown", "尚无对应测量方法")
        if kind == "bore_group":
            return self._bores(spec)
        if kind == "end_centers":
            return self._end_centers(spec)
        if kind == "face_span":
            return self._face_span(spec)
        expected = spec["value"]
        if kind == "solid_count":
            value = len(self.shape.Solids)
            return _compare(value == expected, f"{value} 个实体")
        if kind == "volume":
            value = self.shape.Volume
            return _compare(_close(value, expected), f"{_fmt(value)} mm³")
        if kind == "outer_diameter":
            return self._outer(spec)
        lo, hi = self.bounds[_AXES.index(spec["axis"])]
        value = {"extent": hi - lo, "min": lo, "max": hi, "center": (lo + hi) / 2}[kind]
        return _compare(_close(value, expected), f"{_fmt(value)} mm")

    def _end_faces(self, axis):
        """Bounds locate supporting planes, never their in-plane centres."""
        from core.doc_analyzer import _surface_type

        k = _AXES.index(axis)
        solids = self.shape.Solids
        if len(solids) != 1:
            return None, "无法唯一确定端面所属实体"
        bounds = self.bounds[k]
        ends = [[], []]
        axes = set()
        for face in solids[0].Faces:
            surface = _surface_type(face.Surface)
            if surface != "Plane":
                if surface not in {"Cylinder", "Sphere", "Cone", "Torus"}:
                    return None, "存在无法确认平面性的曲面"
                continue
            # Analysis summaries round normals and can use bounding centres.
            # For acceptance require the unrounded BREP normal and area centroid.
            normal = tuple(face.normalAt(0, 0))
            direction = _axis(normal)
            if direction:
                axes.add(direction)
            if direction != axis:
                continue
            point = tuple(face.CenterOfMass)
            side = int(normal[k] > 0)
            if _close(point[k], bounds[side]):
                ends[side].append(face)
        return ends, "、".join(sorted(axes)) or "无"

    def _end_centers(self, spec):
        axis, points = spec["axis"], spec["points"]
        if (len(points) != 2 or any(len(p) != 3 for p in points)
                or [a for a, x, y in zip(_AXES, *points) if x != y] != [axis]):
            return _result("unknown", "端面中心与指定轴向不一致")
        ends, observed = self._end_faces(axis)
        if ends is None:
            return _result("unknown", observed)
        if any(len(end) > 1 for end in ends):
            return _result("unknown", f"{axis} 轴端面有多个候选平面")
        if not all(ends):
            return _result("fail", f"未找到 {axis} 轴两端的平面，实测平面法向 {observed}")
        actual = [tuple(end[0].CenterOfMass) for end in ends]
        ok = all(_close(x, y) for p, q in zip(actual, sorted(points)) for x, y in zip(p, q))
        measured = "、".join("(" + ", ".join(map(_fmt, p)) + ")" for p in actual)
        return _compare(ok, f"{axis} 轴端面中心 {measured} mm")

    def _face_span(self, spec):
        """Measure the starting outline independently of cutouts on its face."""
        from FreeCAD import Vector
        import Part

        axis, distance = spec["axis"], spec["distance"]
        ends, observed = self._end_faces(axis)
        if ends is None:
            return _result("unknown", observed)
        side = int(distance < 0)
        if not ends[side]:
            return _result("fail", f"未找到 {axis} 轴起始平面，实测平面法向 {observed}")
        if len(ends[side]) > 1:
            return _result("unknown", f"{axis} 轴起始平面不唯一")
        wire = ends[side][0].OuterWire
        outline = Part.Face(wire)
        if not outline.isValid() or outline.Area <= 0:
            return _result("unknown", "无法还原起始端面的外轮廓")
        center = outline.CenterOfMass
        if spec["circular"]:
            curves = [edge.Curve for edge in wire.Edges]
            if not curves or any(not isinstance(c, Part.Circle) for c in curves):
                return _result("unknown", "无法确认起始端面的圆形外轮廓")
            if any(not _close((c.Center - center).Length, 0) or not _close(c.Radius, curves[0].Radius)
                   for c in curves) or not _close(wire.Length, math.tau * curves[0].Radius):
                return _result("fail", "起始端面外轮廓不是同一完整圆")
        else:
            # A centroid alone is not proof of a well-defined layout centre.
            rotated = outline.copy()
            rotated.rotate(center, Vector(*(int(a == axis) for a in _AXES)), 180)
            common = outline.common(rotated)
            if not common.isValid() or not _close(common.Area, outline.Area):
                return _result("unknown", "起始端面外轮廓没有可确认的对称中心")
        limits = self.bounds[_AXES.index(axis)]
        span = limits[1 - side] - limits[side]
        ok = _close(span, distance) and all(_close(x, y) for x, y in zip(center, spec["point"], strict=True))
        return _compare(ok, f"起始端面外轮廓中心 ({', '.join(map(_fmt, center))}) mm，{axis} 向延伸 {_fmt(span)} mm")

    @cached_property
    def outer_cylinders(self):
        # A boss or a fillet on a plate cannot establish the outside diameter.
        # Require a measured complete outer wall *and* the transverse envelope.
        matches = set()
        for f in self.cylinders:
            axis = _axis(f.axis)
            if f.cylinder_side != "outer" or not axis or not f.center or not f.radius:
                continue
            if all(
                _close(f.center[i] - f.radius, lo) and _close(f.center[i] + f.radius, hi)
                for i, (lo, hi) in enumerate(self.bounds)
                if _AXES[i] != axis
            ):
                matches.add((axis, round(2 * f.radius, 8)))
        return matches

    def _outer(self, spec):
        matches = self.outer_cylinders
        if "axis" in spec and any(axis == spec["axis"] for axis, _ in matches):
            matches = {m for m in matches if m[0] == spec["axis"]}
        if len(matches) != 1:
            if not self.cylinders and all(
                f.geom_type == "Plane" for s in self.info.solids for f in s.faces
            ):
                return _result("fail", "未检测到外圆柱面")
            return _result("unknown", "无法从完整外圆柱面确定唯一外径")
        ((axis, diameter),) = matches
        ok = _close(diameter, spec["value"]) and spec.get("axis", axis) == axis
        return _compare(ok, f"Ø{_fmt(diameter)} mm（{axis} 轴）")

    def _bores(self, spec):
        if not (spec.keys() & _BORE_FIELDS) or spec.keys() - _BORE_FIELDS - {"kind", "source"}:
            return _result("unknown", "孔组条件缺失或无法识别")
        if self.bore_uncertainty:
            return _result("unknown", self.bore_uncertainty)
        pool = {i: h for i, h in enumerate(self.holes) if i not in self.used}
        eligible = {
            i: h
            for i, h in pool.items()
            if ("axis" not in spec or _axis(h.axis) == spec["axis"])
            and ("diameter" not in spec or _close(2 * h.radius, spec["diameter"]))
            and ("depth" not in spec or _close(h.depth, spec["depth"]))
        }
        if "through" in spec:
            if any(h.through is None for h in eligible.values()):
                return _result("unknown", _summary(eligible.values()) + "，无法确认贯穿状态")
            eligible = {i: h for i, h in eligible.items() if h.through is spec["through"]}
        if "entry" in spec:
            entry = spec["entry"]
            k = _AXES.index(spec["axis"])
            side = int(entry["side"] == "max")
            if any(h.ends[side] == "unknown" for h in eligible.values()):
                return _result("unknown", "没有可靠的开口端测量")
            eligible = {i: h for i, h in eligible.items() if h.ends[side] == "open"
                        and _close(h.center[k] + (side - 0.5) * h.depth, entry["value"])}
        if not eligible:
            reason = _summary(pool.values()) if pool else "未检测到独立孔"
            if not pool and self.used:
                reason = f"已测 {len(self.used)} 孔，均已匹配其他孔组"
            return _compare(spec.get("count") == 0, reason + "，符合条件 0 孔")
        if "count" in spec and len(eligible) < spec["count"]:
            return _result("fail", _summary(eligible.values()) + "，数量不足")

        if "positions" in spec:
            matches = _position_candidates(eligible, spec)
            transverse = [i for i, axis in enumerate(_AXES) if axis != spec["axis"]]
            detail = "".join(_AXES[i] for i in transverse) + " "
            ids = [ids[0] for ids in matches if len(ids) == 1]
            display = ids if len(ids) == len(matches) else list(eligible)
            detail += "、".join(
                "(" + ", ".join(_fmt(eligible[j].center[i]) for i in transverse) + ")"
                for j in display[:6]
            ) + ("…" if len(display) > 6 else "") + " mm"
            if not all(matches):
                return _result("fail", detail + "，未找到指定孔位")
            if len(ids) != len(matches) or len(set(ids)) != len(ids):
                return _result("unknown", detail + "，无法唯一对应指定孔位")
            self.used.update(ids)
            row = _result("pass", _summary(eligible[i] for i in ids) + "，" + detail)
            if "entry" in spec:
                at = eligible[ids[0]].center[k] + (side - 0.5) * eligible[ids[0]].depth
                row["measured"] += f"，开口 {spec['axis']}={_fmt(at)} mm"
            if "count" in spec:
                self.located.append((row, set(eligible) - set(ids)))
            return row

        spatial = bool(spec.keys() & {"center", "centered", "pcd", "uniform"})
        if not spatial:
            # Resolve overlapping specifications together. A diameter-only
            # request must leave the single depth-constrained bore available.
            row = _result("unknown", "待核对孔组")
            self.pending.append((row, tuple(eligible), spec.get("count")))
            return row

        origin = tuple((lo + hi) / 2 for lo, hi in self.bounds)
        groups = _groups(eligible, spec, origin)
        rows = [(group, _layout([eligible[i] for i in group], spec, origin)) for group in groups]
        passed = [(g, row) for g, row in rows if row["status"] == "pass"]
        if passed and not (spec.keys() & {"pcd", "uniform", "count"}):
            # A centered array with an empty center is not sufficient
            # evidence of an individual bore at the specified position.
            passed = [(g, row) for g, row in passed if len(g) == 1]
            if not passed:
                return _result("unknown", _summary(eligible.values()) + "，仅阵列中心匹配")
        if len(passed) == 1:
            group, row = passed[0]
            self.used.update(group)
            return row
        if len(passed) > 1:
            return _result("unknown", f"有 {len(passed)} 个候选孔组，无法唯一定位")
        if len(rows) == 1:
            return rows[0][1]
        return _result("unknown", _summary(eligible.values()) + "，无法唯一划分孔组")

    def resolve_pending(self):
        owners = _assign_distinct([(ids, count or 1) for _, ids, count in self.pending])
        for row, extra in self.located:
            unclaimed = extra - self.used - owners.keys()
            if unclaimed:
                row.update(_result("fail", row["measured"] + f"，另有 {len(unclaimed)} 个未匹配孔"))
        for i, (row, ids, count) in enumerate(self.pending):
            matched = [self.holes[j] for j in ids if owners.get(j) == i]
            unclaimed = [self.holes[j] for j in ids if j not in owners]
            if not matched:
                row.update(_result("fail", "符合条件的孔已匹配其他孔组"))
            elif count is not None and unclaimed:
                row.update(_result("fail", _summary(matched + unclaimed) + "，数量不符"))
            else:
                row.update(_result("pass", _summary(matched)))


def _position_candidates(pool, spec):
    """Return possible IDs per requested axis line. Never assume an axial midpoint."""
    axis, points = spec["axis"], spec["positions"]
    axes = set(_AXES) - {axis}
    if (axis not in _AXES or len(axes) != 2 or not 1 <= len(points) <= 64
            or len(points) != spec.get("count", len(points))
            or spec.keys() & {"center", "centered", "pcd", "uniform"}
            or any(set(point) != axes or any(type(v) not in (int, float) or not math.isfinite(v)
                                               for v in point.values()) for point in points)):
        raise ValueError("Invalid transverse hole positions")
    return [[i for i, hole in pool.items() if _axis(hole.axis) == axis
             and all(_close(hole.center[_AXES.index(a)], v) for a, v in point.items())]
            for point in points]


def _assign_distinct(claims):
    """Assign distinct items to (candidate IDs, demand) pairs, never partial groups."""
    owners = {}

    def assign(i, seen):
        if i in seen:
            return False
        seen.add(i)
        ids, _ = claims[i]
        for j in ids:
            if j not in owners:
                owners[j] = i
                return True
        for j in ids:
            if assign(owners[j], seen):
                owners[j] = i
                return True
        return False

    for i in sorted(range(len(claims)), key=lambda n: len(claims[n][0]) - claims[n][1]):
        previous = owners.copy()
        if not all(assign(i, set()) for _ in range(claims[i][1])):
            owners = previous
    return owners


def _summary(holes):
    holes = list(holes)
    parts = [f"{len(holes)} 孔"]
    for values, unit in (
        ({_fmt(2 * h.radius) for h in holes}, "Ø{} mm"),
        ({_axis(h.axis) for h in holes}, "{} 轴"),
        ({_fmt(h.depth) for h in holes}, "深 {} mm"),
    ):
        parts.append(unit.format("/".join(sorted(values)[:4]) + ("…" if len(values) > 4 else "")))
    states = {True: "通孔", False: "盲孔", None: "贯穿未知"}
    parts.append("/".join(sorted({states[h.through] for h in holes})))
    return "，".join(parts)


def _groups(pool, spec, origin):
    """Consider whole coplanar groups, never arbitrary subsets of a pattern."""
    planes = {}
    for i, h in pool.items():
        k = h.axis.index(1)
        planes.setdefault((k, round(h.center[k], 6)), []).append(i)
    result = set()
    for (k, _), ids in planes.items():
        result.add(tuple(ids))
        if len(ids) == 1 or len(ids) == spec.get("count"):
            continue
        axes = [j for j in range(3) if j != k]
        pivot = spec.get("center", origin)
        # A central bore and one or more bolt circles may have equal diameters.
        rings = {}
        for i in ids:
            p = pool[i].center
            radius = math.hypot(*(p[j] - pivot[j] for j in axes))
            rings.setdefault(round(radius, 6), []).append(i)
        if len(rings) > 1:
            for radius, group in rings.items():
                if (
                    len(group) > 1
                    or radius <= _TOL
                    or ("pcd" in spec and _close(2 * radius, spec["pcd"]))
                ):
                    result.add(tuple(group))
    if "count" in spec:
        exact = {group for group in result if len(group) == spec["count"]}
        if exact:
            return exact
    return result


def _circle(points):
    """Fit from three well-separated points even for nonuniform spacing."""
    a = points[0]
    b = max(points, key=lambda p: math.dist(a, p))
    u, v = b[0] - a[0], b[1] - a[1]
    c = max(points, key=lambda p: abs(u * (p[1] - a[1]) - v * (p[0] - a[0])))
    x, y = c[0] - a[0], c[1] - a[1]
    det = 2 * (u * y - v * x)
    if abs(det) <= _TOL * math.hypot(u, v):
        return None
    d, e = u * u + v * v, x * x + y * y
    return (a[0] + (d * y - e * v) / det, a[1] + (u * e - x * d) / det)


def _layout(holes, spec, origin):
    count = len(holes)
    measured = _summary(holes)
    if "count" in spec and spec["count"] != count:
        return _result("fail", measured + "，数量不符")
    k = holes[0].axis.index(1)
    i, j = [n for n in range(3) if n != k]
    points = [(h.center[i], h.center[j]) for h in holes]
    pivot = tuple(sum(p[n] for p in points) / count for n in range(2))
    if "pcd" in spec or "uniform" in spec:
        if count >= 3:
            pivot = _circle(points)
            if pivot is None:
                return _result("fail", measured + "，孔心共线，未构成圆周")
        elif "center" in spec or spec.get("centered") is True:
            reference = spec.get("center", origin)
            pivot = (reference[i], reference[j])
        else:
            return _result("unknown", measured + "，缺少确定分布圆所需的孔心或圆心")
        distances = [math.dist(p, pivot) for p in points]
        radius = sum(distances) / count
        if radius <= _TOL or not all(_close(d, radius) for d in distances):
            return _result("fail", measured + "，孔心不在同一非零半径圆周")
        measured += f"，PCD {_fmt(2 * radius)} mm"
        if "pcd" in spec and not _close(2 * radius, spec["pcd"]):
            return _result("fail", measured + "，分布圆直径不符")
        if count > 1:
            angles = sorted(math.atan2(y - pivot[1], x - pivot[0]) for x, y in points)
            gaps = [b - a for a, b in zip(angles, angles[1:] + [angles[0] + math.tau])]
            uniform = all(abs(g - math.tau / count) * radius <= _TOL for g in gaps)
            measured += f"，等分 {_fmt(360 / count)}°" if uniform else "，角度不均"
            if "uniform" in spec and spec["uniform"] is not uniform:
                return _result("fail", measured + "，角度分布不符")
        elif "uniform" in spec:
            return _result("unknown", measured + "，单孔无法确认均布")
    center = list(holes[0].center)
    center[i], center[j] = pivot
    measured += "，中心 (" + ",".join(map(_fmt, center)) + ") mm"
    if "center" in spec and not all(
        _close(a, b) for a, b in zip(center, spec["center"], strict=True)
    ):
        return _result("fail", measured + "，中心位置不符")
    centered = all(_close(origin[n], center[n]) for n in (i, j))
    if "centered" in spec and spec["centered"] is not centered:
        return _result("fail", measured + "，与横向包围盒中心的关系不符")
    return _result("pass", measured)


def measure_requirements(shape, specs: list[dict]) -> list[dict]:
    """Return one verdict per requirement. Specific groups claim their bores first."""
    measurements = _Measurements(shape)
    section_cache = {}
    rows = [None] * len(specs)

    def priority(i):
        spec = specs[i]
        if not isinstance(spec, dict):
            return False, False, 0
        # Resolve explicit positions and array geometry before broad counts.
        spatial = bool(spec.keys() & {"pcd", "uniform", "center", "centered"})
        return "positions" in spec, spatial, len(spec.keys() & _BORE_FIELDS)

    for i in sorted(range(len(specs)), key=priority, reverse=True):
        try:
            if specs[i].get("kind") == "cut_section":
                from core.section_checks import measure_section
                rows[i] = measure_section(shape, specs[i], cache=section_cache)
            elif specs[i].get("kind") == "material":
                from core.material_checks import measure_material
                bores = [s for s in specs if s.get("kind") == "bore_group"]
                rows[i] = measure_material(shape, specs[i], bores)
            elif specs[i].get("kind") == "relation":
                from core.reference_points import measure_relation
                rows[i] = measure_relation(shape, specs[i]["relation"], specs)
            else:
                rows[i] = measurements.measure(specs[i])
        except Exception as exc:
            # Failure of one optional measurement must not hide other results.
            rows[i] = _result("unknown", f"缺少可靠测量依据（{type(exc).__name__}）")
            rows[i]["evidence_error"] = "unavailable"
    measurements.resolve_pending()
    return rows
