"""Compare material changes on private world-space B-reps. No document writes."""
from __future__ import annotations

import math

from core.coordinates import AXES
from core.feature_plan import FeatureError, PATTERN_OPS, compile_plan, decode

_LIMIT = 64


def validate_regions(regions):
    """Validate an explicit union of closed, axis-aligned boxes in world mm."""
    if not isinstance(regions, list) or not 1 <= len(regions) <= _LIMIT:
        raise FeatureError("invalid_regions", "Supply 1 to 64 world-space boxes.", "regions")
    for i, box in enumerate(regions):
        path = f"regions[{i}]"
        if not isinstance(box, dict) or box.keys() != {"min", "max"}:
            raise FeatureError("invalid_regions", "Each box needs only min and max.", path)
        try:
            if not all(isinstance(v, list) and len(v) == 3 and
                       all(type(n) in (int, float) and math.isfinite(n) for n in v)
                       for v in box.values()):
                raise ValueError
            lengths = [float(b) - float(a) for a, b in zip(box["min"], box["max"])]
            if min(lengths) <= 0 or not 0 < math.prod(lengths) < math.inf:
                raise ValueError
        except (ValueError, OverflowError):
            raise FeatureError("invalid_regions", "Use finite XYZ triples with min < max on each axis.",
                               path) from None


def _only_solids(shape):
    if shape.ShapeType == "Solid":
        return True
    if shape.ShapeType not in ("Compound", "CompSolid"):
        return False
    return all(_only_solids(child) for child in shape.childShapes())


def _volume(shape, *, allow_empty=False):
    if shape.isNull() or not shape.isValid() or not _only_solids(shape):
        raise ValueError("Invalid boolean operand or result.")
    # OCC returns a valid empty compound for A minus A. check(True) rejects
    # that particular empty representation as well as actual Boolean defects.
    if allow_empty and shape.ShapeType == "Compound" and not shape.Solids and shape.Volume == 0:
        return 0.0  # Empty compounds may be nested after successive cuts.
    shape.check(True)
    volumes = [s.Volume for s in shape.Solids]
    if not volumes or not all(0 < v < math.inf for v in volumes):
        raise ValueError("Invalid solid volume.")
    volume = math.fsum(volumes)
    if not math.isclose(volume, shape.Volume, rel_tol=1e-9):
        raise ValueError("Inconsistent solid volumes.")
    return volume


def _box(region, index):
    import Part
    from FreeCAD import Vector

    sizes = [b - a for a, b in zip(region["min"], region["max"])]
    try:
        box = Part.makeBox(*sizes, Vector(*region["min"]))
        if not math.isclose(_volume(box), math.prod(sizes), rel_tol=1e-9):
            raise ValueError
        return box
    except Exception as exc:
        raise FeatureError("invalid_regions", "Kernel cannot resolve this world-space box.",
                           f"regions[{index}]") from exc


def _difference(shape, tool, volume, overlap):
    delta = shape.cut(tool)
    amount = _volume(delta, allow_empty=True)
    # Tolerance here is only for integration roundoff. A positive residual
    # solid outside the allowed union always fails, regardless of its volume.
    if not math.isclose(volume, amount + overlap, abs_tol=1e-7, rel_tol=1e-9):
        raise ValueError("Boolean difference and intersection do not conserve volume.")
    return (delta if amount else None), amount


def residual_volume(delta, tools):
    """Measure material left after removing a union, one connected solid at a time.

    OCC may leave an empty sibling compound when a tool consumes one member.
    Feeding that mixed compound into the next Boolean can raise 'BOPAlgo'
    even though each remaining solid is valid. Validate before flattening.
    """
    if not _volume(delta, allow_empty=True):
        return 0.0
    remaining = delta.Solids
    for tool in tools:
        if not remaining:
            break
        next_parts = []
        for part in remaining:
            if not part.BoundBox.intersect(tool.BoundBox):
                next_parts.append(part)
                continue
            covered = _volume(part.common(tool), allow_empty=True)
            result, _ = _difference(part, tool, part.Volume, covered)
            if result is not None:
                next_parts.extend(result.Solids)
        remaining = next_parts
    return math.fsum(s.Volume for s in remaining)


def _contains(region, bounds):
    return all(a <= b <= c <= d for a, b, c, d in zip(
        region["min"], bounds["min"], bounds["max"], region["max"]
    ))


def _outside(solid, boxes):
    bounds = _bounds(solid)
    # Avoid tangential cuts when a tight world box already proves containment.
    if any(_contains(r, bounds) for r, _ in boxes):
        return 0.0
    # Each connected solid projects to a continuous interval on every axis.
    # A sub-tolerance gap may otherwise disappear in an OCC cut. Projection
    # can disprove coverage, but only the spatial cuts below can establish it.
    for i, axis in enumerate("XYZ"):
        edge, end = bounds["min"][i], bounds["max"][i]
        eps = 32 * math.ulp(max(1.0, abs(edge), abs(end)))
        for lo, hi in sorted((r["min"][i], r["max"][i]) for r, _ in boxes):
            if lo > edge + eps:
                break
            edge = max(edge, hi)
        if edge + eps < end:
            raise FeatureError("outside_regions", f"Uncovered material along {axis} near {edge:g} mm.",
                               "regions")
    # Sequential subtraction covers overlaps once and never authorizes gaps.
    return residual_volume(solid, (box for _, box in boxes))


def compare_changes(before, after, regions=None):
    """Return both spatial differences and volumes. An unprovable check raises."""
    if regions is not None:
        validate_regions(regions)
    for name, shape in (("before", before), ("after", after)):
        try:
            _volume(shape)
        except Exception as exc:
            raise FeatureError("invalid_solid", f"Cannot confirm a valid {name} solid.", name) from exc
    try:
        boxes = [(r, _box(r, i)) for i, r in enumerate(regions or ())]
        overlap = _volume(before.common(after), allow_empty=True)
        result = {}
        for key, base, tool in (("added", after, before), ("removed", before, after)):
            delta, volume = _difference(base, tool, base.Volume, overlap)
            result[key], result[key + "_volume"] = delta, volume
            if boxes and delta is not None:
                for solid in delta.Solids:
                    try:
                        outside = _outside(solid, boxes)
                        if outside:
                            raise FeatureError("outside_regions", f"{outside:.8g} mm^3 {key} outside allowed regions.",
                                               "regions")
                    except FeatureError as exc:
                        # This is the whole connected component implicated in
                        # a violation, not necessarily the entire excess.
                        if exc.diagnostic["code"] == "outside_regions":
                            if locations := delta_locations(solid):
                                exc.affected_component = dict(direction=key, **locations[0])
                        raise
        return result
    except FeatureError:
        raise
    except Exception as exc:
        raise FeatureError("comparison_failed", "Could not confirm both material differences.",
                           "regions") from exc


def _bounds(shape):
    box = shape.optimalBoundingBox(False, False)
    return {"min": [box.XMin, box.YMin, box.ZMin], "max": [box.XMax, box.YMax, box.ZMax]}


def delta_locations(delta):
    """Largest per-solid world bounds for diagnostics only, never a verdict."""
    if delta is None:
        return []
    try:
        solids = sorted(delta.Solids, key=lambda s: s.Volume, reverse=True)[:8]
        result = []
        for solid in solids:
            bounds = _bounds(solid)
            lo, hi = bounds["min"], bounds["max"]
            if not all(math.isfinite(a) and math.isfinite(b) and a < b for a, b in zip(lo, hi)):
                return None
            result.append(dict(volume_mm3=solid.Volume, min_mm=lo, max_mm=hi))
        return result
    except Exception:
        return None


def _place(parts, node):
    """Carry only the affected material through a downstream rigid placement."""
    from FreeCAD import Vector

    for i in range(node.get("count", 1)):
        for part in parts:
            if node["op"] in PATTERN_OPS and i == 0:
                yield part
                continue
            copy = part.copy()
            if node["op"] == "translate":
                copy.translate(Vector(*node["offset"]))
            elif node["op"] == "rotate":
                copy.rotate(Vector(*node["origin"]), Vector(*AXES[node["axis"]]), node["angle"])
            elif node["op"] == "linear_pattern":
                copy.translate(Vector(*(i * d for d in node["step"])))
            else:
                angle = node["angle"]
                intervals = node["count"] - int(abs(angle) != 360)
                copy.rotate(Vector(*node["origin"]), Vector(*AXES[node["axis"]]), angle * i / intervals)
            yield copy


def _affected_parts(model, nodes, changed):
    # Boolean operations cannot change membership outside the affected
    # operands. Never widen a cutter's permission to the entire cut result.
    parts = {}
    for node in nodes:
        name, op = node["id"], node["op"]
        # An attachment's placement depends on the chosen centroid as well
        # as its own input. Use the resolved instances in the output frame.
        attached = op == "attach" and (parts[node["input"]] or parts[node["reference"]["node"]])
        if name in changed or attached:
            parts[name] = model.shapes[name].Solids
            if not parts[name]:
                return None
        elif op in ("cut", "union", "intersect"):
            parts[name] = parts[node["left"]] + parts[node["right"]]
        elif op == "add_arch":
            # With unchanged placement the added material is identical.
            parts[name] = parts[node["input"]]
        elif op in ("translate", "rotate") or op in PATTERN_OPS:
            source = parts[node["input"]]
            if len(source) * node.get("count", 1) > _LIMIT:
                return None
            parts[name] = list(_place(source, node)) if source else []
        else:
            parts[name] = []
        if len(parts[name]) > _LIMIT:
            return None
    return parts[nodes[-1]["id"]]


def infer_regions(previous, candidate):
    """Derive separate old/new boxes from a parameter-only edit, or None.

    None means that no useful local guard was inferred. Callers must keep
    any explicit user regions in force, even if inference is unavailable.
    """
    old, new = (decode(m.record) for m in (previous, candidate))
    if old["output"] != new["output"] or old["nodes"] != new["nodes"]:
        return None
    before, after = compile_plan(old), compile_plan(new)
    changed = {n["id"] for n, m in zip(before, after, strict=True) if n != m}
    if not changed:
        return None
    regions = []
    for model, nodes in ((previous, before), (candidate, after)):
        affected = _affected_parts(model, nodes, changed)
        if not affected:
            return None
        target = _bounds(model.shape)
        for part in affected:
            region = _bounds(part)
            if _contains(region, target):
                return None  # Resizing the stock or moving the entire part is not local.
            if region not in regions:
                regions.append(region)
    if len(regions) > _LIMIT:
        return None
    validate_regions(regions)
    return regions
