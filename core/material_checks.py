"""Build a private reference from literal world coordinates and compare both cuts.

Never consult the generated code, its parameters, the feature graph, or object
names. Only fully specified regions and located circular cuts can be certified.
"""
from __future__ import annotations

import math

from core.material_requirements import revolution_section, valid_material

_AXES = "XYZ"
_VOLUME_TOL = 1e-4


def _direction(axis, length):
    from FreeCAD import Vector
    return Vector(*(length if a == axis else 0 for a in _AXES))


def _point(axis, coord, position):
    from FreeCAD import Vector
    return Vector(*(coord if a == axis else position[a] for a in _AXES))


def _box(low, high):
    import Part
    from FreeCAD import Vector
    return Part.makeBox(*(b - a for a, b in zip(low, high)), Vector(*low))


def _solid(shape):
    if (shape.isNull() or not shape.isValid() or not shape.Solids
            or not math.isfinite(shape.Volume) or shape.Volume <= 0):
        raise ValueError("Invalid reference solid")
    return shape


def _revolve(face, region):
    from FreeCAD import Vector
    angle = region["angle"]
    axis = _direction(region["axis"], 1 if angle > 0 else -1)
    shape = face.revolve(Vector(*region["origin"]), axis, abs(angle))
    shape.check(True)
    # Integrate r dA over the polygon. This independent volume catches a
    # degenerate kernel sweep even if both boolean differences appear empty.
    points = revolution_section(region)
    moment = math.fsum((r + s) * (r * b - s * a)
                       for (r, a), (s, b) in zip(points, points[1:] + points[:1])) / 6
    volume = abs(math.radians(angle) * moment)
    if not volume or not math.isclose(volume, shape.Volume, rel_tol=1e-9, abs_tol=_VOLUME_TOL):
        raise ValueError("Invalid swept volume")
    return shape


def _stock(regions):
    import Part
    from FreeCAD import Vector

    result = None
    for r in regions:
        op = r["type"]
        if op in ("prism", "revolution"):
            points = [Vector(*p) for p in r["vertices"]]
            face = Part.Face(Part.makePolygon([*points, points[0]]))
            feature = (_revolve(face, r) if op == "revolution"
                       else face.extrude(_direction(r["axis"], r["distance"])))
        elif op == "cylinder":
            origin = Vector(*r["start"])
            delta = Vector(*r["end"]) - origin
            feature = Part.makeCylinder(r["radius"], delta.Length, origin, delta)
        elif op == "box":
            feature = _box(r["low"], r["high"])
        else:
            axis = r["axis"]
            k = _AXES.index(axis)
            base = regions[0]
            sign = 1 if r["side"] == "max" else -1
            face = base["high" if sign > 0 else "low"][k]
            if op == "pocket":
                spans = {**r["ranges"], axis: sorted((face, face - sign * r["depth"]))}
                feature = _box([spans[a][0] for a in _AXES], [spans[a][1] for a in _AXES])
            else:
                feature = Part.makeCylinder(r["diameter"] / 2, r["height"],
                                            _point(axis, face, r["position"]), _direction(axis, sign))
        _solid(feature)
        if result is None:
            result = feature
            continue
        old = result.Volume
        subtract = op == "pocket" or r.get("operation") == "cut"
        result = _solid(result.cut(feature) if subtract else result.fuse(feature))
        if subtract and old - result.Volume <= _VOLUME_TOL:
            raise ValueError("No measurable material removed by the requested operation")
        if op in ("boss", "pocket") and abs(abs(result.Volume - old) - feature.Volume) > _VOLUME_TOL:
            raise ValueError("Interacting local features need separate evidence")
    return result


def _drill(stock, groups):
    import Part
    bounds = stock.optimalBoundingBox(False, False)
    if sum(len(g.get("positions", ())) for g in groups) > 64:
        raise ValueError("Too many bores")
    for group in groups:
        if (not group.get("positions") or "diameter" not in group or "through" not in group
                or group.get("count", len(group["positions"])) != len(group["positions"])):
            raise ValueError("Incomplete drilling target")
        axis = group["axis"]
        if group["through"]:
            lo = getattr(bounds, axis + "Min")
            hi = getattr(bounds, axis + "Max")
            start, sign, depth = lo - 1, 1, hi - lo + 2
        else:
            entry = group["entry"]
            sign = 1 if entry["side"] == "min" else -1
            start, depth = entry["value"] - sign, group["depth"] + 1
        for position in group["positions"]:
            tool = Part.makeCylinder(group["diameter"] / 2, depth,
                                     _point(axis, start, position), _direction(axis, sign))
            prior = stock.Volume
            stock = _solid(stock.cut(tool))
            if stock.Volume >= prior:
                raise ValueError("Cut does not meet the reference stock")
    return stock


def material_reference(spec, bores):
    """A private shape for fully located literal material. Never infer missing data."""
    if not valid_material({k: v for k, v in spec.items() if k not in ("source", "inherited")}):
        raise ValueError("Incomplete material specification")
    return _drill(_stock(spec["regions"]), bores)


def measure_material(shape, spec, bores):
    """Do not infer intended hole positions or sizes from the candidate."""
    try:
        reference = material_reference(spec, bores)
        from core.local_changes import compare_changes, delta_locations
        changes = compare_changes(reference, shape)
        if len(shape.Solids) != len(reference.Solids):
            return dict(status="fail", measured=f"预期 {len(reference.Solids)} 个实体，实测 {len(shape.Solids)} 个")
        missing = changes["removed_volume"]
        extra = changes["added_volume"]
        error = abs(reference.Volume - shape.Volume)
        if abs(missing - extra - (reference.Volume - shape.Volume)) > _VOLUME_TOL:
            return dict(status="unknown", measured="材料差集与实体体积差不一致")
        ok = max(missing + extra, error) <= _VOLUME_TOL
        regions = {} if ok else dict(largest_missing=delta_locations(changes["removed"]),
                                     largest_extra=delta_locations(changes["added"]))
        return dict(status="pass" if ok else "fail", missing_mm3=missing, extra_mm3=extra, **regions,
                    volume_mm3=shape.Volume, measured=f"缺料 {missing:.6f} mm³，多料 {extra:.6f} mm³，实测体积 {shape.Volume:.6f} mm³")
    except (KeyError, ValueError, TypeError):
        return dict(status="unknown", measured="无法独立确定完整材料、切削位置或有效差集")
    except Exception as exc:
        return dict(status="unknown", measured=f"无法确认材料差集（{type(exc).__name__}）")
