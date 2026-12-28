"""Map current, host-measured requirements to transient BREP face indices.

Never parse an assistant reply, persist face indices, or use a location as
verification. A fresh, matching measurement is required even for a mismatch.
"""
from __future__ import annotations

from functools import cached_property
import re

from core.design_checks import _Measurements, _axis, _close
from core.design_requirements import supported_requirement
from ui.report_state import report_rows, summarize_report

_PLANES = {"min", "max", "center", "extent", "end_centers", "face_span"}
_SUPPORTED = _PLANES | {"outer_diameter", "bore_group"}
_METADATA = {"source", "inherited", "measured", "status", "evidence_error"}


def _specs(report):
    if not isinstance(report, dict) or not isinstance(report.get("target"), str) or not report["target"]:
        return
    if any(report.get(key, False) is not False for key in ("historical", "stale", "restored", "restore_failed")):
        return
    if summarize_report(report)["state"] not in ("partial", "verified", "failed"):
        return
    for index, (row, status) in enumerate(report_rows(report)):
        kind = row.get("kind")
        if not isinstance(kind, str) or kind not in _SUPPORTED or status == "unknown":
            continue
        if row.get("evidence_error") or not isinstance(row.get("measured"), str) or not row["measured"].strip():
            continue
        if not isinstance(row.get("source"), str) or not row["source"].strip():
            continue
        # Missing holes have no reliable face. Do not pick a nearby wall.
        if kind == "bore_group" and status != "pass":
            continue
        spec = {k: v for k, v in row.items() if k not in _METADATA}
        if supported_requirement(spec):
            yield index, row, spec


def linkable_rows(report):
    """Cheap eligibility for links, using original row order before sorting."""
    return frozenset(i for i, _, _ in _specs(report))


class _Topology:
    def __init__(self, shape):
        self.shape = shape
        self.measure = _Measurements(shape)
        self.faces = shape.Faces

    @cached_property
    def walls(self):
        # Geometry analysis traverses solid faces, whose index can differ from
        # the object's actual FaceN. Resolve the latter by OCC identity below.
        analysis = self.measure.info.solids[0].faces
        return [(face, obs) for face, obs in zip(self.shape.Solids[0].Faces, analysis, strict=True)
                if obs.geom_type == "Cylinder" and obs.cylinder_side and _axis(obs.axis)]

    def _bores(self, spec):
        m = self.measure
        if m.pending:
            # A broad claim can be satisfied by one arbitrary member. Link
            # only if every candidate belongs to this independently proven set.
            _, eligible, count = m.pending[0]
            if len(eligible) != (count or 1):
                return []
            ids = eligible
        else:
            ids = sorted(m.used)
        if not ids or len(ids) > 128:
            return []
        walls = []
        for idx in ids:
            hole = m.holes[idx]
            k = hole.axis.index(1)
            lo = hole.center[k] - hole.depth / 2
            for radius, length in hole.steps:
                group = [face for face, obs in self.walls
                         if obs.cylinder_side == "inner" and _axis(obs.axis) == "XYZ"[k]
                         and obs.axial_range and _close(obs.radius, radius)
                         and all(_close(hole.center[j], obs.center[j]) for j in range(3) if j != k)
                         and _close(obs.axial_range[0], lo) and _close(obs.axial_range[1], lo + length)]
                if len(group) != 1:
                    return []
                walls.extend(group)
                lo += length
        return walls

    def _outer(self, spec):
        m = self.measure
        return [face for face, obs in self.walls if obs.cylinder_side == "outer"
                and ("axis" not in spec or _axis(obs.axis) == spec["axis"])
                and all(_close(obs.center[j] - obs.radius, lo) and _close(obs.center[j] + obs.radius, hi)
                        for j, (lo, hi) in enumerate(m.bounds) if "XYZ"[j] != _axis(obs.axis))]

    def _planes(self, spec):
        ends, _ = self.measure._end_faces(spec["axis"])
        if not ends:
            return []
        kind = spec["kind"]
        if kind == "face_span":
            return ends[int(spec["distance"] < 0)]
        if kind in ("min", "max"):
            return ends[int(kind == "max")]
        return ends[0] + ends[1] if all(ends) else []

    def locate(self, row, spec):
        m = self.measure
        # Resolve independently of other claims. A subset that cannot be
        # determined in isolation is deliberately left unlinked.
        m.used.clear()
        m.located.clear()
        m.pending.clear()
        fresh = m.measure(spec)
        if m.pending:
            m.resolve_pending()
        if fresh.get("status") != row["status"] or fresh.get("measured") != row["measured"]:
            return ()
        if spec["kind"] == "bore_group":
            matches = self._bores(spec)
        elif spec["kind"] == "outer_diameter":
            matches = self._outer(spec)
        else:
            matches = self._planes(spec)
        if not matches or len(matches) > 128:
            return ()
        indices = tuple(i for i, face in enumerate(self.faces) if any(face.isSame(f) for f in matches))
        return indices if len(indices) == len(matches) else ()


def resolve_faces(shape, report, index=None):
    """Return report-index to zero-based face indices for an unchanged single solid."""
    if len(shape.Solids) != 1:
        return {}
    topology = _Topology(shape)
    matched = {}
    for i, row, spec in _specs(report):
        if index is not None and i != index:
            continue
        try:
            indices = topology.locate(row, spec)
        except (AttributeError, ValueError, ArithmeticError, KeyError, IndexError, TypeError, RuntimeError):
            continue
        if indices:
            matched[i] = indices
    return matched


def related_rows(shape, mapping, names):
    """An edge can bound more than one face. Return every related requirement."""
    selected = set()
    faces = shape.Faces
    edges = shape.Edges
    for name in names:
        match = re.fullmatch(r"(Face|Edge)([1-9][0-9]{0,8})", name) if isinstance(name, str) else None
        if not match:
            continue
        i = int(match[2]) - 1
        if match[1] == "Face" and i < len(faces):
            selected.add(i)
        elif match[1] == "Edge" and i < len(edges):
            selected.update(j for j, face in enumerate(faces) if any(e.isSame(edges[i]) for e in face.Edges))
    return tuple(i for i, ids in mapping.items() if selected.intersection(ids))
