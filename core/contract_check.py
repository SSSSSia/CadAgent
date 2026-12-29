"""Read-only acceptance of a B-rep against independently supplied data.

No document, graph, provider, workbench, generated code or stdout is needed.
The result covers only the declared obligations. A caller is responsible for
keeping their specification independent of the candidate under test.
"""
from __future__ import annotations

import json
import math

from core.design_checks import measure_requirements
from core.design_intent import DesignBrief
from core.design_requirements import supported_requirement
from core.feature_plan import FeatureError
from core.local_changes import _volume, compare_changes, validate_regions
from core.operation_contract import construction
from core.spatial_checks import _bounds, measure_spatial

REFERENCE_TOL_MM3 = 1e-6


def _require(valid):
    if not valid:
        raise ValueError("Invalid acceptance data")


def _unique(pairs):
    result = dict(pairs)
    _require(len(result) == len(pairs))
    return result


def _finite(token):
    value = float(token)
    _require(math.isfinite(value))
    return value


def parse_spec(raw):
    """Versioned data only. No implicit points, scripts, tolerances or status fields."""
    _require(isinstance(raw, str) and 0 < len(raw) <= 65536)
    data = json.loads(raw, object_pairs_hook=_unique, parse_float=_finite, parse_constant=_finite)
    _require(isinstance(data, dict) and type(data.get("version")) is int and data["version"] == 1
             and not data.keys() - {"version", "requirements", "spatial", "change"})
    rows = data.get("requirements", [])
    _require(isinstance(rows, list) and len(rows) <= 64)
    _require(all(isinstance(r, dict) and supported_requirement(r) for r in rows))
    kinds = [r["kind"] for r in rows]
    _require(kinds.count("material") <= 1 and ("relation" not in kinds or "material" in kinds))
    _require(len({json.dumps(r, sort_keys=True) for r in rows}) == len(rows))
    brief = None
    if "spatial" in data:
        spatial = data["spatial"]
        _require(isinstance(spatial, dict) and spatial.keys() == {"solids", "checks"}
                 and isinstance(spatial["checks"], list))
        _require(all(isinstance(c, dict) and "node" not in c and all(
            not isinstance(c.get(k), str) for k in ("at", "to")) for c in spatial["checks"]))
        brief = DesignBrief.freeze("", [], dict(spatial, assumptions=[]))
    change = data.get("change")
    if "change" in data:
        _require(isinstance(change, dict) and change.keys() == {"regions", "operation"}
                 and change["operation"] in ("add", "remove", "change"))
        validate_regions(change["regions"])
    _require(rows or brief or change)
    return rows, brief, change


def parse_request(text):
    contract = construction(text)
    if not contract:
        return None
    return [{k: v for k, v in r.items() if k != "source"} for r in contract.rows], None, None


def describe(shape):
    _require(1 <= len(shape.Solids) <= 64 and len(shape.Faces) <= 2048)
    vol = _volume(shape)
    lo, hi = _bounds(shape)
    return dict(solids=len(shape.Solids), volume_mm3=vol, min_mm=lo, max_mm=hi)


def _axial_bores(shape):
    """Supplemental measurements. Never infer absence from unrecognized walls."""
    from core.design_checks import _Measurements

    try:
        analyzer = _Measurements(shape)
        if analyzer.bore_uncertainty or len(shape.Solids) != 1:
            return dict(status="unconfirmed")
        bores = [dict(axis="XYZ"[h.axis.index(1)], center_mm=list(h.center), diameter_mm=2*h.radius,
                      depth_mm=h.depth, through=h.through, ends=list(h.ends),
                      steps=[dict(diameter_mm=2*r, length_mm=d) for r, d in h.steps]) for h in analyzer.holes]
        return dict(status="measured", bores=bores)
    except Exception:
        return dict(status="unconfirmed")


def _locations(delta):
    """Compact physical locations, never used to decide equivalence."""
    if delta is None:
        return []
    try:
        solids = sorted(delta.Solids, key=lambda s: s.Volume, reverse=True)[:8]
        return [dict(volume_mm3=s.Volume, min_mm=lo, max_mm=hi) for s in solids for lo, hi in [_bounds(s)]]
    except Exception:
        return None


def _compare(reference, shape, change=None):
    """Independent material equivalence or a bounded, non-empty edit."""
    describe(reference)
    if change is None:
        delta = compare_changes(reference, shape)
        missing, extra = delta["removed_volume"], delta["added_volume"]
        ok = len(reference.Solids) == len(shape.Solids) and missing + extra <= REFERENCE_TOL_MM3
        return dict(kind="reference", status="pass" if ok else "fail", missing_mm3=missing,
                    extra_mm3=extra, expected_solids=len(reference.Solids), tolerance_mm3=REFERENCE_TOL_MM3,
                    largest_missing=_locations(delta["removed"]), largest_extra=_locations(delta["added"]))
    try:
        delta = compare_changes(reference, shape, change["regions"])
    except FeatureError as exc:
        if exc.diagnostic["code"] == "outside_regions":
            return dict(kind="change", status="fail", reason="outside_regions")
        raise
    added, removed = delta["added_volume"], delta["removed_volume"]
    ok = {"add": added > 0 and removed == 0, "remove": removed > 0 and added == 0,
          "change": added + removed > 0}[change["operation"]]
    return dict(kind="change", status="pass" if ok else "fail", operation=change["operation"],
                added_mm3=added, removed_mm3=removed)


def decision(rows):
    if not rows or any(r.get("status") not in ("pass", "fail", "unknown") for r in rows):
        return "unconfirmed"
    if any(r["status"] == "fail" for r in rows):
        return "mismatch"
    if any(r["status"] != "pass" for r in rows):
        return "unconfirmed"
    return "verified"


def check(shape, *, reference=None, contract=None, before=None):
    """Compare already loaded shapes. No missing or skipped row is a pass."""
    _require((contract is None) != (reference is None))
    info = describe(shape)
    info["axial_bores"] = _axial_bores(shape)
    if reference is not None:
        _require(before is None)
        readings = [_compare(reference, shape)]
        scope = "reference_material"
    else:
        specs, brief, change = contract
        _require((change is None) == (before is None))
        scope = "declared_checks"
        readings = []
        if specs:
            measured = measure_requirements(shape, specs)
            for spec, row in zip(specs, measured, strict=True):
                _require(row.get("measured"))
                readings.append(dict(row, kind=spec["kind"], spec=spec))
        if brief:
            spatial = measure_spatial(shape, brief)
            _require(len(spatial) == 1 + len(brief.data["checks"]))
            for row in spatial:
                _require(row.get("measured"))
                readings.append(dict(row, kind=row["spec"]["kind"]))
        if before is not None:
            readings.append(_compare(before, shape, change))
    return dict(status=decision(readings), scope=scope, geometry=info, rows=readings)
