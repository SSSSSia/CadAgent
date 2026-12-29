"""Prove a single prismatic projection and its permitted material delta on a live shape."""
from __future__ import annotations

from dataclasses import dataclass
import math

from core.feature_bindings import bindings, solve_binding
from core.local_changes import _volume
from core.projection_edit import ProjectionChange
from core.spatial_checks import _bounds

LABEL = "伸出段的截面、根部和其余材料"
_TOL = 1e-6


def _near(x, y):
    return math.isclose(x, y, abs_tol=_TOL, rel_tol=0)


def _validate(shape):
    if len(shape.Solids) != 1 or len(shape.Faces) > 256 or not 0 <= shape.getTolerance(1) <= _TOL:
        raise ValueError("Unsupported shape or precision")
    return _volume(shape)


@dataclass(frozen=True)
class Projection:
    change: ProjectionChange
    root: float
    expected: object

    def target(self):
        spec = self.change
        return dict(kind=spec.boundary, axis=spec.axis, value=self.root + spec.sign * spec.new)

    def evidence(self, shape):
        from agent.feature_model import _confirm_geometry

        spec = self.change
        result = dict(kind="preserve", source=LABEL, status="unknown", measured="无法核实局部伸出区域")
        try:
            _validate(shape)
            end = _bounds(shape)[int(spec.sign > 0)]["XYZ".index(spec.axis)]
            length = (end - self.root) * spec.sign
            _confirm_geometry(shape, self.expected)
            if _near(length, spec.new):
                result.update(status="pass", measured=f"实测伸出 {length:.9g} mm，双向材料差在容差内")
            else:
                result.update(status="fail", measured=f"实测伸出 {length:.9g} mm")
        except Exception as exc:
            if getattr(exc, "diagnostic", {}).get("code") == "stale_plan":
                result.update(status="fail", measured="实际材料与保留原截面后生成的参考体不符")
        return result

    def patch(self, plan, *, preview=None):
        """Equal values are not equal roles. Only a unique physical effect wins."""
        change = self.change
        candidates = [row for row in bindings(plan) if row["driver"] and (
            row["path"].startswith("size[") or row["path"] in ("height", "distance"))
            and _near(abs(row["value"]), change.old)]
        if not candidates or len(candidates) > 6 or len(candidates) > 1 and preview is None:
            return None
        match = None
        for row in candidates:
            patch = solve_binding(plan, row["node"], row["path"],
                                  math.copysign(change.new, row["value"]), isolated=True)
            if len(candidates) == 1:
                return patch
            # An unavailable comparison leaves the choice unresolved. A failed
            # rebuild cannot silently narrow the field of eligible parameters.
            status = self.evidence(preview(patch))["status"]
            if status == "fail":
                continue
            if status != "pass" or match is not None:
                return None
            match = patch
        return match


def updated_material(rows, original, projection, request):
    """Advance exactly one inherited endpoint after independent before/after proofs.

    Do not clear a stale material target to permit an edit. Both reconstructed
    revisions must match the original solid and its independently swept delta.
    """
    from copy import deepcopy
    from agent.feature_model import _confirm_geometry
    from core.material_checks import material_reference

    records = [r for r in rows if r["kind"] == "material"]
    if len(records) != 1:
        return rows
    previous, = records
    bores = [r for r in rows if r["kind"] == "bore_group"]
    spec, root = projection.change, projection.root
    index = "XYZ".index(spec.axis)
    old = root + spec.sign * spec.old
    new = root + spec.sign * spec.new
    proposals = []
    try:
        _confirm_geometry(original, material_reference(previous, bores))
        for i, region in enumerate(previous["regions"]):
            if region.get("operation") == "cut":
                continue
            if region["type"] == "box":
                source, tip = ("low", "high") if spec.sign > 0 else ("high", "low")
            elif region["type"] == "cylinder":
                if any(not _near(a, b) for j, (a, b) in enumerate(zip(region["start"], region["end"]))
                       if j != index):
                    continue
                source, tip = (("start", "end") if _near(region["start"][index], root) else ("end", "start"))
            else:
                continue
            if _near(region[source][index], root) and _near(region[tip][index], old):
                proposals.append((i, tip))
        (i, tip), = proposals
        revised = deepcopy(previous)
        revised["regions"][i][tip][index] = new
        _confirm_geometry(projection.expected, material_reference(revised, bores))
    except (ValueError, TypeError, KeyError, RuntimeError, ArithmeticError, IndexError):
        return rows
    revised["source"] = request
    return [revised if r is previous else r for r in rows]


def reference(shape, change):
    """Reject multiple tips, stepped/tapered sections, unsupported roots and wrong old spans."""
    import Part
    from FreeCAD import Vector
    from agent.feature_model import _confirm_geometry

    volume = _validate(shape)
    i = "XYZ".index(change.axis)
    bounds = _bounds(shape)
    tip = bounds[int(change.sign > 0)][i]
    root = tip - change.sign * change.old
    if not bounds[0][i] + _TOL < root < bounds[1][i] - _TOL:
        raise ValueError("No separate support")
    unit = Vector(*(change.sign if j == i else 0 for j in range(3)))

    def planes(position):
        for face in shape.Faces:
            if isinstance(face.Surface, Part.Plane) and face.normalAt(0, 0).dot(unit) > 1-1e-10:
                box = face.optimalBoundingBox(False, False)
                if all(_near(getattr(box, change.axis + k), position) for k in ("Min", "Max")):
                    yield face

    end, = planes(tip)
    # The shoulder must already exist in the original solid. An arbitrary
    # slice across a larger feature must not become its newly invented root.
    if not any(planes(root)):
        raise ValueError("No exposed shoulder")
    section = end.copy()
    section.translate(-change.old*unit)
    original = section.extrude(change.old*unit)
    _validate(original)
    lo, hi = [list(v) for v in bounds]
    lo = [x-1 for x in lo]
    hi = [x+1 for x in hi]
    (lo if change.sign > 0 else hi)[i] = root
    slab = Part.makeBox(*(b-a for a, b in zip(lo, hi)), Vector(*lo))
    _confirm_geometry(shape.common(slab), original)
    support = shape.cut(slab)
    _validate(support)
    contact = support.common(section)
    if contact.isNull() or not contact.isValid() or not _near(contact.Area, section.Area):
        raise ValueError("Incomplete root contact")
    _confirm_geometry(support.fuse(original), shape)
    expected = support.fuse(section.extrude(change.new*unit))
    if not _near(_validate(expected), volume + section.Area*(change.new-change.old)):
        raise ValueError("Unreliable projection volume")
    return Projection(change, root, expected)
