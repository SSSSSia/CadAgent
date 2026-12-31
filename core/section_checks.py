"""Prove straight recesses from the final solid, without consulting the plan.

Only a unique set of disjoint rectangular missing regions can be certified.
A plane request uses actual planar differences, never a projection or a sample
point. Coordinates are always world millimetres, ordered in positive axis order.
"""
from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations, product
import math

from core.local_changes import _volume
from core.section_requirements import AXES, valid_cut_section

DEFAULT_TOLERANCE = 1e-4  # mm, independent of kernel resolution
_MAX_FACES = 512
_MAX_INSTANCES = 32


class Uncertain(ValueError):
    """A reason safe to include in an unverified reading."""


def bounds(shape):
    box = shape.optimalBoundingBox(False, False)
    values = tuple((getattr(box, a+"Min"), getattr(box, a+"Max")) for a in AXES)
    if not all(-math.inf < lo <= hi < math.inf for lo, hi in values):
        raise Uncertain("无法取得可靠的世界坐标范围")
    return values


def length(interval):
    return interval[1]-interval[0]


def box_from(ranges):
    import Part
    from FreeCAD import Vector
    return Part.makeBox(*(length(v) for v in ranges), Vector(*(v[0] for v in ranges)))


def _precision(shape):
    # A dimension subtracts two limits. A difference of dimensions uses four.
    tolerance = shape.getTolerance(1)
    if not 0 < tolerance <= 1e-5:
        raise Uncertain("几何精度不足以核实边界")
    return max(1e-7, tolerance)*4


def rectangle(shape, plane=None):
    """All corners, straight edges, planar faces and measure must agree.

    A bounding box with the right area/volume alone is not evidence. Reject
    split, curved, skewed and partially refilled regions without approximating.
    """
    axes = [i for i in range(3) if i != plane]
    planar = plane is not None
    tol = _precision(shape)
    faces, edges, vertices = shape.Faces, shape.Edges, shape.Vertexes
    if (len(faces) != (1 if planar else 6) or len(vertices) != 2**len(axes)
            or len(edges) != (4 if planar else 12) or not shape.isValid()
            or any(f.Surface.TypeId != "Part::GeomPlane" or len(f.Edges) != 4 for f in faces)
            or any(e.Curve.TypeId != "Part::GeomLine" for e in edges)):
        raise Uncertain("切除区域不是独立的直线矩形，可能有相交、曲面或局部回填")
    ranges = bounds(shape)
    if min(length(ranges[i]) for i in axes) <= tol*2 or planar and length(ranges[plane]) > tol:
        raise Uncertain("截面范围接近几何精度极限")
    corners = list(product(*(ranges[i] for i in axes)))
    for vertex in vertices:
        point = tuple(vertex.Point[i] for i in axes)
        for j, corner in enumerate(corners):
            if math.dist(point, corner) <= tol:
                corners.pop(j)
                break
        else:
            raise Uncertain("切除区域未沿世界坐标轴对齐")
    expected = math.prod(length(ranges[i]) for i in axes)
    if not math.isclose(expected, shape.Area if planar else shape.Volume, rel_tol=1e-9, abs_tol=1e-9):
        raise Uncertain("切除区域的边界和面积或体积不一致")
    return ranges


def _slice(shape, envelope, axis, at, precision):
    from FreeCAD import Vector
    import Part

    lo, hi = envelope[axis]
    if not lo+precision < at < hi-precision:
        raise Uncertain("指定截面超出实体范围或与外边界重合")
    for face in shape.Faces:
        a, b = bounds(face)[axis]
        if max(abs(a-at), abs(b-at)) <= precision:
            raise Uncertain("指定截面与材料变化的边界重合")
    i, j = (n for n in range(3) if n != axis)
    points = []
    for s, t in ((0, 0), (1, 0), (1, 1), (0, 1)):
        p = [at]*3
        p[i], p[j] = envelope[i][s], envelope[j][t]
        points.append(Vector(*p))
    plane = Part.Face(Part.makePolygon([*points, points[0]]))
    gaps, remaining = plane.cut(shape), plane.common(shape)
    if (not gaps.isValid() or not remaining.isValid() or not remaining.Faces or
            not math.isclose(remaining.Area+gaps.Area, plane.Area, abs_tol=1e-7, rel_tol=1e-10)):
        raise Uncertain("截面的空白区与材料区无法相互核对")
    return gaps.Faces


def _regions(shape, stock, spec):
    station, precision = spec.get("station"), _precision(shape)
    occupied = _volume(shape)
    if station:
        axis, at = AXES.index(station[0]), station[1]
        parts = _slice(shape, stock, axis, at, precision)
    else:
        axis = None
        block = box_from(stock)
        removed = block.cut(shape)
        missing = _volume(removed, allow_empty=True)
        if not math.isclose(missing+occupied, block.Volume, abs_tol=1e-6, rel_tol=1e-10):
            raise Uncertain("无法核对完整材料差")
        parts = removed.Solids
    if len(parts) > _MAX_INSTANCES:
        raise Uncertain("待核实区域数量超出范围")
    regions, elsewhere = [], []
    face = spec.get("face")
    for part in parts:
        precision = max(precision, _precision(part))
        if face:
            i, side = AXES.index(face[1]), int(face[0] == "+")
            if not _touch(bounds(part), stock, i, precision)[side]:
                elsewhere.append(bounds(part)[i])
                continue
        regions.append(rectangle(part, axis))
    if elsewhere:
        # Only ignore disjoint relief on the opposite face, wholly outside
        # the depth of the identified cuts. Never discard an intersecting gap.
        if (not regions or any(min(b, r[i][1])+precision >= max(a, r[i][0])
                               for r in regions for a, b in elsewhere)):
            raise Uncertain("指定入口面的切除区域无法和其他空腔分离")
    return regions, precision


def _touch(region, stock, axis, precision):
    return tuple(abs(a-b) <= precision for a, b in zip(region[axis], stock[axis]))


@dataclass(frozen=True)
class Layout:
    stock: tuple
    regions: tuple
    width: int
    along: int
    face: str
    precision: float
    station: tuple

    def members(self, spec):
        if "index" in spec:
            return (spec["index"]-1,)
        return tuple(range(len(self.regions)))

    def span(self, index):
        return self.regions[index][self.width]

    def touches(self, index, axis):
        return _touch(self.regions[index], self.stock, axis, self.precision)

    def world(self, value, spec):
        lo, hi = self.stock[self.width]
        if spec.get("relative") == "min":
            return lo+value
        if spec.get("relative") == "max":
            return hi-value
        return value


def _frames(stock, regions, spec, precision):
    """Choose directions solely from topology and the requested coordinate frame.

    Do not select a group by the dimension or position it was meant to have.
    """
    for width, along, depth in permutations(range(3)):
        if ("axis" in spec and AXES[width] != spec["axis"]
                or "along" in spec and AXES[along] != spec["along"]
                or "face" in spec and AXES[depth] != spec["face"][1]):
            continue
        entries = {_touch(r, stock, depth, precision) for r in regions}
        if len(entries) != 1:
            continue
        entry = next(iter(entries))
        if sum(entry) != 1:
            # A fully bounded window has no identifiable depth face. Only
            # an explicitly declared width and longitudinal frame can locate it.
            if ("axis" not in spec or "along" not in spec or "depth" in spec or "face" in spec
                    or any(entry) or not spec.get("through")):
                continue
        if not spec.get("along") and not all(all(_touch(r, stock, along, precision)) for r in regions):
            # Blind length needs an explicit longitudinal direction or both
            # independent transverse axes. Never guess from aspect ratio.
            if "axis" not in spec or "face" not in spec:
                continue
        if any(all(_touch(r, stock, width, precision)) for r in regions):
            continue
        ordered = sorted(regions, key=lambda r: r[width][0])
        if any(a[width][1] + precision >= b[width][0] for a, b in zip(ordered, ordered[1:])):
            continue
        face = ("-" if entry[0] else "+")+AXES[depth] if any(entry) else ""
        yield Layout(stock, tuple(ordered), width, along, face, precision, tuple(spec.get("station", ())))


def locate(shape, spec, *, cache=None):
    if not valid_cut_section(spec):
        raise Uncertain("截面约束不完整")
    return _locate(shape, spec, cache)


def select_along(shape, axis):
    """Locate a group on the old part, without inventing an expected size."""
    if axis not in AXES:
        raise Uncertain("需要明确指定选择方向")
    return _locate(shape, {"axis": axis}, None, select=True)


def _locate(shape, spec, cache, *, select=False):
    if len(shape.Faces) > _MAX_FACES or len(shape.Solids) != 1:
        raise Uncertain("需要一个可唯一定位的有效实体")
    # Per measure_requirements call only. Multiple inherited dimensions may
    # share an expensive material difference, never a verdict or a revision.
    key = (spec.get("face"), tuple(spec.get("station", ())))
    if cache is not None and key in cache:
        stock, regions, precision = cache[key]
    else:
        stock = bounds(shape)
        regions, precision = _regions(shape, stock, spec)
        if cache is not None:
            cache[key] = stock, regions, precision
    if not regions:
        return None
    frames = list(_frames(stock, regions, spec, precision))
    if len(frames) != 1:
        raise Uncertain("不能唯一确定切削方向和侧壁，请指定宽度方向、入口面或截面")
    layout = frames[0]
    if not select and not any(k in spec for k in ("count", "index", "equal", "positions")) and len(regions) > 1:
        raise Uncertain("有多处切削，无法确定目标")
    return layout


def datum(span, which):
    return span[0] if which == "min" else span[1] if which == "max" else sum(span)/2


def compare_layout(layout, spec):
    regions, w, u = layout.regions, layout.width, layout.along
    depth = 3-w-u
    selected = layout.members(spec)
    bad, uncertain = [], []

    def check(error, reason, tolerance=DEFAULT_TOLERANCE):
        if error > tolerance+layout.precision:
            bad.append(reason)
        elif error >= tolerance-layout.precision:
            uncertain.append(reason)

    if "count" in spec and spec["count"] != len(regions):
        bad.append("数量不符")
    if spec.get("equal") and len(regions) < 2 or max(selected) >= len(regions):
        bad.append("缺少指定实例")
    if "face" in spec and spec["face"] != layout.face:
        bad.append("入口面不符")
    positions = spec.get("positions", [])
    if positions and len(positions) != len(selected):
        bad.append("基准位置数量不符")
    widths = []
    readings = []
    for j, index in enumerate(selected):
        if index >= len(regions):
            continue
        span = layout.span(index)
        width, height = length(span), length(regions[index][depth])
        widths.append(width)
        label = "深" if layout.face else AXES[depth]+" 跨度"
        readings.append(f"第{index+1}处 {span[0]:.9g}–{span[1]:.9g}，宽 {width:.9g}，{label} {height:.9g}")
        if "width" in spec:
            check(abs(width-spec["width"]), "宽度不符", spec.get("width_tolerance", DEFAULT_TOLERANCE))
        if "depth" in spec:
            check(abs(height-spec["depth"]), "深度不符")
        if spec.get("closed") and any(layout.touches(index, w)):
            bad.append("侧边未保留")
        if spec.get("through") and not all(layout.touches(index, u)):
            bad.append("未沿指定方向贯通")
        if j < len(positions):
            check(abs(datum(span, spec["datum"])-layout.world(positions[j], spec)), "位置不符")
    if spec.get("equal") and widths:
        check(max(widths)-min(widths), "宽度不相等")
    scope = (f"仅 {AXES[u]}={layout.station[1]:.9g} 截面" if layout.station
             else f"沿 {AXES[u]} 实际切除全段")
    entry = f"，入口 {layout.face}" if layout.face else ""
    measured = f"{scope}{entry}，{AXES[w]} 范围（mm），" + "；".join(readings)
    if bad:
        return dict(status="fail", measured=measured+"，"+"、".join(dict.fromkeys(bad)))
    if uncertain:
        return dict(status="unknown", measured=measured+"，读数靠近公差边界，无法可靠判定")
    return dict(status="pass", measured=measured, section_reading={
        "axis": AXES[w], "spans_mm": [list(layout.span(i)) for i in selected],
        "precision_mm": layout.precision,
        "width_tolerance_mm": spec.get("width_tolerance", DEFAULT_TOLERANCE),
    })


def measure_section(shape, spec, *, cache=None):
    try:
        layout = locate(shape, spec, cache=cache)
        if layout is None:
            return dict(status="fail", measured="所查范围内没有对应的切除区域")
        return compare_layout(layout, spec)
    except Uncertain as exc:
        return dict(status="unknown", measured=str(exc))
    except Exception:
        return dict(status="unknown", measured="无法核实最终实体的切除区域", evidence_error="unavailable")
