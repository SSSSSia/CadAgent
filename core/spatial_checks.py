"""Independent world-space measurements on the candidate or published B-rep.

No graph, generated code, stdout, view, or model-supplied measured value is
an input. Each check certifies a bounded region, not the entire design.
"""
from __future__ import annotations

import math

from core.spatial_relations import MATERIAL, PATHS, reverse_axis

EPS = 1e-6


def _bounds(shape):
    box = shape.optimalBoundingBox(False, False)
    low = [box.XMin, box.YMin, box.ZMin]
    high = [box.XMax, box.YMax, box.ZMax]
    if any(not math.isfinite(i) for i in low + high) or any(b <= a for a, b in zip(low, high)):
        raise ValueError("unreliable bounds")
    return low, high


def _distance(first, second):
    d = first.distToShape(second)[0]
    if not math.isfinite(d) or d < 0:
        raise ValueError("unreliable distance")
    return d


def _row(spec, ok, **measured):
    status = "unknown" if ok is None else "pass" if ok else "fail"
    return {"spec": spec, "status": status, "measured": measured}


class _Spatial:
    def __init__(self, shape):
        import Part
        from core.local_changes import _volume

        if shape.isNull() or not shape.isValid() or not 1 <= len(shape.Solids) <= 64 or len(shape.Faces) > 2048:
            raise ValueError("unsupported shape")
        # In particular, multiple interpenetrating solids cannot serve as
        # distinct connected components. Check before relying on indices.
        _volume(shape)
        self.shape = shape
        self.solids = shape.Solids
        self.low, self.high = _bounds(shape)
        self.margin = max(1.0, math.dist(self.low, self.high) / 10)
        self.surface = Part.makeCompound(shape.Faces)
        self.air = None
        tol = shape.getTolerance(1)
        if not math.isfinite(tol) or tol > 1e-4:
            raise ValueError("uncertain shape tolerance")
        self.tol = max(EPS, 2 * tol)

    def _owner(self, point):
        # A FreeCAD Compound is not a reliable classifier of nested voids.
        indices = [i for i, solid in enumerate(self.solids) if solid.isInside(point, self.tol, False)]
        if len(indices) > 1:
            raise ValueError("ambiguous material")
        return indices[0] if indices else None

    def _ball(self, at, radius, filled):
        import Part
        from FreeCAD import Vector

        if any(x <= a or x >= b for x, a, b in zip(at, self.low, self.high)):
            return False, None, {"location": "outside_bounds"}
        p = Vector(*at)
        clearance = _distance(self.surface, Part.Vertex(p))
        owner = self._owner(p)
        ok = (owner is not None) == filled and clearance + self.tol >= radius
        if not filled and any(min(x-a, b-x) + self.tol < radius for x, a, b in zip(at, self.low, self.high)):
            return False, None, {"location": "outside_bounds", "clearance": clearance}
        return ok, owner, {"material": owner is not None, "clearance": clearance}

    def air_components(self):
        """Compute the validated complement once for both classification and sampling."""
        import Part
        from FreeCAD import Vector

        if self.air is None:
            m = self.margin
            outer = Part.makeBox(*(b-a + 2*m for a, b in zip(self.low, self.high)),
                                 Vector(*(x-m for x in self.low)))
            air = outer.cut(self.shape)
            if air.isNull() or not air.isValid() or not air.Solids:
                raise ValueError("invalid complement")
            air.check(True)
            if not math.isclose(air.Volume + self.shape.Volume, outer.Volume, abs_tol=1e-6, rel_tol=1e-8):
                raise ValueError("incomplete complement")
            self.air = air.Solids
        return self.air

    def _sealed(self, at):
        """A bounded component of the complement proves isolation, even off axis."""
        from FreeCAD import Vector
        part, = (s for s in self.air_components() if s.isInside(Vector(*at), self.tol, False))
        return self.bounded_air(part)

    def bounded_air(self, part):
        low, high = _bounds(part)
        return all(a >= u-self.tol and b <= v+self.tol
                   for a, b, u, v in zip(low, high, self.low, self.high))

    def _ray(self, at, axis):
        import Part
        from FreeCAD import Vector

        end = at.copy()
        i = "XYZ".index(axis[1])
        end[i] = self.high[i] + self.margin if axis[0] == "+" else self.low[i] - self.margin
        return Part.makeLine(Vector(*at), Vector(*end))

    def _material_length(self, at, axis, owners=None):
        # Measure the sum of material intervals. Mere contact (even a line
        # coincident with a face) cannot establish a positive material span.
        ray = self._ray(at, axis)
        common = self.shape.common(ray)
        if common.isNull() or not common.isValid():
            raise ValueError("unreliable line intersection")
        length = 0.0
        for edge in common.Edges:
            if edge.Length <= self.tol:
                continue
            owner = self._owner(edge.valueAt((edge.FirstParameter + edge.LastParameter) / 2))
            if owner is not None:
                length += edge.Length
                if owners is not None:
                    owners.add(owner)
        if not math.isfinite(length) or length > ray.Length + self.tol:
            raise ValueError("unreliable material length")
        return length

    def _crossing(self, ray, start, *, filled=False):
        """Locate a conflicting interval along a failed path for diagnostics only.

        Skip grazing edges, tiny segments and ambiguous Boolean results.
        Never turn missing detail into a success or replace the primary reading.
        """
        try:
            import Part
            from FreeCAD import Vector

            conflict = ray.cut(self.shape) if filled else ray.common(self.shape)
            if conflict.isNull() or not conflict.isValid() or len(conflict.Edges) > 128:
                return {}
            origin = Vector(*start)

            def distance(point):
                return (point - origin).Length

            def ends(edge):
                return sorted((edge.valueAt(edge.FirstParameter), edge.valueAt(edge.LastParameter)), key=distance)

            spans = [ends(e) for e in conflict.Edges if e.Length > 10 * self.tol]
            for a, b in sorted(spans, key=lambda pair: distance(pair[0]))[:4]:
                mid = (a + b) * .5
                if ((self._owner(mid) is None) != filled or _distance(self.surface, Part.Vertex(mid)) <= self.tol
                        or any(_distance(self.surface, Part.Vertex(p)) > self.tol for p in (a, b))):
                    continue
                return {"void_span" if filled else "material_span": [list(a), list(b)]}
        except Exception:
            pass  # The distance check already failed. A span is optional.
        return {}

    def _sections(self, spec):
        at = spec["at"]
        inside, _, info = self._ball(at, 3 * self.tol, False)
        if not inside:
            return _row(spec, False, **info)
        lengths = {}
        conflicts = []
        for axis in (*spec["material"], *spec["clear"]):
            length = lengths[axis] = self._material_length(at, axis)
            if axis in spec["material"]:
                if length <= self.tol:
                    conflicts.append(axis)
            elif length > self.tol or _distance(self.surface, self._ray(at, axis)) <= self.tol:
                # A grazing contact does not prove a clear path either.
                conflicts.append(axis)
        return _row(spec, not conflicts, material_lengths=lengths, conflicts=conflicts)

    def _path(self, spec, radius):
        """A capsule must fit across the entire segment, including the end balls."""
        import Part
        from FreeCAD import Vector

        filled = spec["kind"] in MATERIAL
        start, end = spec["at"], spec["to"]
        ok, owner, first = self._ball(start, radius, filled)
        other_ok, other, second = self._ball(end, radius, filled)
        if not ok or not other_ok:
            return _row(spec, False, at=first, to=second)
        if math.dist(start, end) <= 10 * self.tol:
            return _row(spec, None, reason="below_tolerance")
        ray = Part.makeLine(Vector(*start), Vector(*end))
        clearance = _distance(self.surface, ray)
        # On a connected segment the material classification cannot change
        # without crossing a surface, at which the distance is zero.
        diagnostic = self._crossing(ray, start, filled=filled) if clearance <= self.tol else {}
        return _row(spec, owner == other and clearance + self.tol >= radius,
                    material=filled, path_clearance=clearance, length=ray.Length, **diagnostic)

    def measure(self, spec):
        kind = spec["kind"]
        if kind == "solids":
            return _row(spec, len(self.solids) == spec["count"], count=len(self.solids))
        if kind == "bounds":
            ok = all(abs(a-b) <= self.tol for a, b in zip(self.low+self.high, spec["min"]+spec["max"]))
            return _row(spec, ok, min=self.low, max=self.high)
        if kind == "sections":
            return self._sections(spec)
        if "radius" in spec and spec["radius"] <= 10 * self.tol:
            return _row(spec, None, reason="below_tolerance")
        # An unscaled point must be strictly in the intended region. Never
        # infer a dimension from it or replace an explicitly supplied radius.
        at, r = spec["at"], spec.get("radius", 10 * self.tol)
        if kind in PATHS:
            return self._path(spec, r)
        ok, owner, first = self._ball(at, r, kind in MATERIAL)
        if kind in ("filled", "void"):
            return _row(spec, ok, **first)
        if kind in ("connected", "separated"):
            other_ok, other, second = self._ball(spec["to"], r, True)
            result = dict(at=first, to=second)
            if not ok or not other_ok:
                return _row(spec, False, **result)
            if kind == "connected":
                return _row(spec, owner == other, same_solid=owner == other, **result)
            gap = _distance(self.solids[owner], self.solids[other]) if owner != other else 0.0
            return _row(spec, owner != other and abs(spec["gap"]-gap) <= self.tol, gap=gap, **result)
        # A near cap can violate the start ball and block the path. Still measure
        # the ray so a single correction can be proved against both failures.
        if not ok and not (kind == "opening" and first.get("material") is False):
            return _row(spec, False, **first)
        if kind in ("sealed_void", "open_void"):
            sealed = self._sealed(at)
            if not sealed:
                # Isolation is decided by complement topology. A straight exit
                # is supplemental evidence only. A winding exit has no axial ray.
                exits = []
                for axis in ("+X", "-X", "+Y", "-Y", "+Z", "-Z"):
                    try:
                        if _distance(self.surface, self._ray(at, axis)) > self.tol:
                            exits.append(axis)
                    except Exception:
                        continue
                if exits:
                    first["clear_exits"] = exits
            return _row(spec, sealed == (kind == "sealed_void"), sealed=sealed, **first)
        if kind == "opening":
            axis = spec["axis"]
            ray = self._ray(at, axis)
            clearance = _distance(self.surface, ray)
            if clearance <= self.tol:
                first.update(self._crossing(ray, at))
            missing = []
            walls = [sign + key for key in "XYZ" if key != axis[1] for sign in "+-"]
            if spec.get("backed"):
                walls.append(reverse_axis(axis))
            shared = set(range(len(self.solids)))
            lateral = {}
            for direction in walls:
                owners = set()
                length = self._material_length(at, direction, owners)
                shared.intersection_update(owners)
                if length <= self.tol:
                    missing.append(direction)
                if direction[1] == axis[1]:
                    first.update(back_axis=direction, back_material=length)
                else:
                    lateral[direction] = length
            first["lateral_material"] = lateral
            if spec.get("backed") and not shared and not missing:
                # A separate body behind a through opening is not evidence
                # of a floor. Do not infer which body owns the opening.
                return _row(spec, None, path_clearance=clearance, reason="disjoint_walls", **first)
            return _row(spec, ok and not missing and clearance + self.tol >= r, path_clearance=clearance,
                        missing_walls=missing, **first)
        raise ValueError("unsupported spatial check")


def failure_deltas(readings):
    """Compact private diagnostics. Index 0 is the count and checks start at 1."""
    return [{"index": i, "kind": r["spec"]["kind"], "status": r["status"], **r["measured"]}
            for i, r in enumerate(readings) if r["status"] != "pass"]


def measure_spatial(shape, brief):
    """Return one evidence row for every frozen hypothesis, even on kernel failure."""
    data = brief.data
    return measure_checks(shape, [{"kind": "solids", "count": data["solids"]}, *data["checks"]])


def measure_checks(shape, specs):
    """Measure individual already validated probes, independent of plan feasibility."""
    try:
        spatial = _Spatial(shape)
    except Exception:
        return [_row(spec, None, reason="unreliable_geometry") for spec in specs]
    rows = []
    for spec in specs:
        try:
            rows.append(spatial.measure(spec))
        except Exception:
            rows.append(_row(spec, None, reason="measurement_unavailable"))
    return rows
