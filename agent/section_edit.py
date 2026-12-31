"""Freeze the authorized material delta before touching a parameter or a document."""
from __future__ import annotations

from dataclasses import dataclass
import math

from core.local_changes import compare_changes
from core.section_checks import box_from, compare_layout, datum, length, locate, measure_section

LABEL = "指定切除区域以外的材料保持不变"


class Stop(ValueError):
    """A user-facing reason code for an edit that needs more information."""


def _near(a, b):
    return math.isclose(a, b, abs_tol=1e-6, rel_tol=0)


def _same(a, b):
    return all(_near(lo, x) and _near(hi, y) for (lo, hi), (x, y) in zip(a, b, strict=True))


def _region(ranges):
    return {"min": [lo for lo, _ in ranges], "max": [hi for _, hi in ranges]}


@dataclass(frozen=True)
class Revision:
    spec: dict
    layout: object
    changes: tuple
    regions: tuple
    original: object
    expected: object
    explicit_anchor: bool

    def confirm(self, shape):
        from agent.feature_model import _confirm_geometry
        _confirm_geometry(shape, self.expected)
        return compare_changes(self.original, shape, list(self.regions))

    def evidence(self, shape):
        row = dict(kind="preserve", source=LABEL, status="unknown", measured="无法确认修改范围")
        try:
            delta = self.confirm(shape)
            row.update(status="pass", measured=(
                f"指定范围内增加 {delta['added_volume']:.9g} mm³，去除 {delta['removed_volume']:.9g} mm³，"
                "与参考体双向材料差在容差内"))
        except Exception as exc:
            if getattr(exc, "diagnostic", {}).get("code") in ("stale_plan", "outside_regions"):
                row.update(status="fail", measured="实际改动超出指定截面或与授权的材料变化不符")
        return row

    def patch(self, plan, model=None):
        from agent.feature_model import _build, _confirm_geometry
        if model is None:
            model = _build(plan)
            _confirm_geometry(model.shape, self.original)
        return _patch(self, plan, model)


def reference(shape, spec, permission):
    """Reconstruct only named rectangular gaps, never the enclosing part."""
    if permission is None or "station" in spec or "width_tolerance" in spec:
        raise Stop("section_scope")
    layout = locate(shape, spec)
    if layout is None or len(layout.regions) > 8 or not layout.face:
        raise Stop("section_scope")
    if spec.get("face", layout.face) != layout.face or spec.get("count", len(layout.regions)) != len(layout.regions):
        raise Stop("section_scope")
    if (permission.side_reference or permission.anchor != "center") and layout.width != 0:
        raise Stop("section_scope")
    selected = layout.members(spec)
    positions = spec.get("positions")
    if max(selected) >= len(layout.regions) or positions and len(positions) != len(selected):
        raise Stop("section_scope")
    verdict = compare_layout(layout, spec)["status"]
    if verdict != "fail":
        raise Stop("section_satisfied" if verdict == "pass" else "section_scope")
    width = spec.get("width")
    if spec.get("equal") and width is None:
        if not permission.reference:
            raise Stop("section_anchor")
        if permission.reference > len(selected):
            raise Stop("section_scope")
        width = length(layout.span(permission.reference-1))
    w = layout.width
    low, high = layout.stock[w]
    after = list(layout.regions)
    changes, regions = [], []
    for j, i in enumerate(selected):
        old = layout.regions[i]
        a, b = old[w]
        size = length(old[w]) if width is None else width
        anchor = spec.get("datum", permission.anchor)
        value = layout.world(positions[j], spec) if positions else datum(old[w], anchor)
        start = value-datum((0, size), anchor)
        stop = start+size
        if _near(a, start) and _near(b, stop):
            continue
        # A width request is not permission to open a side, close a
        # previously open side, move the cut off the stock or change depth.
        if (start < low-layout.precision or stop > high+layout.precision
                or _near(start, low) != _near(a, low) or _near(stop, high) != _near(b, high)):
            raise Stop("section_scope")
        new = tuple((start, stop) if k == w else r for k, r in enumerate(old))
        changes.append((old, new))
        regions.extend((_region(old), _region(new)))
        after[i] = new
    if not changes or any(a[w][1]+layout.precision >= b[w][0] for a, b in zip(after, after[1:])):
        raise Stop("section_scope")
    # Even two equal regions may not be swapped by moving across a neighbour.
    for i, changed in enumerate(after):
        if any(i != j and min(changed[w][1], old[w][1]) >= max(changed[w][0], old[w][0])
               for j, old in enumerate(layout.regions)):
            raise Stop("section_scope")
    expected = shape.copy()
    for old, _ in changes:
        expected = expected.fuse(box_from(old)).removeSplitter()
    for _, new in changes:
        expected = expected.cut(box_from(new)).removeSplitter()
    compare_changes(shape, expected, regions)
    if measure_section(expected, spec)["status"] != "pass":
        raise Stop("section_scope")
    return Revision(dict(spec), layout, tuple(changes), tuple(regions), shape.copy(), expected,
                    permission.explicit_anchor or bool(positions))


def _sources(plan, model):
    """Map world-space removals back to box inputs by geometry, never by name or nominal size."""
    from agent.cut_review import _parents, _placed_regions, _transport
    from core.feature_plan import compile_plan
    from core.section_checks import rectangle

    nodes = compile_plan(plan)
    parents = _parents(nodes)
    by_id = {n["id"]: n for n in nodes}
    cuts = [n for n in nodes if n["op"] == "cut"]
    if not 0 < len(cuts) <= 8:
        raise Stop("section_driver")
    for cut in cuts:
        tool = by_id[cut["right"]]
        seed = by_id[tool["input"]] if tool["op"] == "linear_pattern" else tool
        if seed["op"] != "box":
            continue
        removals = _placed_regions(nodes, parents, model.shapes, cut)
        cutters = _transport(nodes, parents, model.shapes, cut["id"], model.shapes[tool["id"]])
        for group, cutter in zip(removals, cutters, strict=True):
            if len(group.Solids) != len(cutter.Solids) or len(group.Solids) > 8:
                raise Stop("section_driver")
            tools = [(solid, rectangle(solid)) for solid in cutter.Solids]
            for solid in group.Solids:
                missing = rectangle(solid)
                matching = [(obj, box) for obj, box in tools if all(
                    a-1e-6 <= x <= y <= b+1e-6 for (a, b), (x, y) in zip(box, missing))]
                if len(matching) != 1:
                    raise Stop("section_driver")
                obj, box = matching[0]
                yield missing, box, seed, obj.Placement.Rotation


def _patch(revision, plan, model):
    from FreeCAD import Vector
    from core.coordinates import BOX_ANCHORS
    from core.feature_bindings import bindings, solve_binding

    sources = list(_sources(plan, model))
    raw = {n["id"]: n for n in plan["nodes"]}
    fields = {(r["node"], r["path"]): r["value"] for r in bindings(plan)}
    patch, requested = {}, {}
    w = revision.layout.width
    for old, new in revision.changes:
        matches = [item for item in sources if _same(item[0], old)]
        if len(matches) != 1:
            raise Stop("section_driver")
        _, box, seed, rotation = matches[0]
        # Lateral clipping has multiple possible causes. Do not offset or
        # grow a tool merely because its intersection with material is small.
        if not all(_near(a, b) for a, b in zip(old[w], box[w])):
            raise Stop("section_scope")
        vec = rotation.inverted().multVec(Vector(*(float(i == w) for i in range(3))))
        local, = [k for k in range(3) if abs(abs(vec[k])-1) < 1e-9]
        name = seed["id"]
        centered = BOX_ANCHORS[raw[name].get("anchor", "min")][local]
        sign = 1 if vec[local] > 0 else -1
        anchor = "center" if centered else "min" if sign > 0 else "max"
        delta = sign*(datum(new[w], anchor)-datum(old[w], anchor))
        for field, diff in (("size", length(new[w])-length(old[w])), ("origin", delta)):
            if _near(diff, 0):
                continue
            key = (name, f"{field}[{local}]")
            if key not in fields:
                raise Stop("section_driver")
            target = fields[key]+diff
            if key in requested and not _near(requested[key], target):
                raise Stop("section_driver")
            requested[key] = target
            (driver, value), = solve_binding(plan, *key, target).items()
            if driver in patch and not _near(patch[driver], value):
                raise Stop("section_driver")
            # A width-only edit cannot silently choose a second independent
            # location driver. An explicit center/edge lock can require both.
            if field == "origin" and not revision.explicit_anchor and driver not in patch:
                raise Stop("section_anchor")
            patch[driver] = value
    if not patch:
        raise Stop("section_driver")
    revised = {**plan, "params": {**plan["params"], **patch}}
    # Even a hidden or clipped change elsewhere is not authorized. Check the
    # resulting scalar inputs as well as the final bidirectional material test.
    for row in bindings(revised):
        key = row["node"], row["path"]
        if not _near(row["value"], requested.get(key, fields[key])):
            raise Stop("section_driver")
    return patch


def updated_material(rows, revision, request):
    """Advance an inherited rectangular cut only after two independent proofs."""
    from copy import deepcopy
    from agent.feature_model import _confirm_geometry
    from core.material_checks import material_reference
    from core.material_requirements import valid_material

    references = [r for r in rows if r["kind"] == "material"]
    if len(references) != 1:
        return rows
    old, = references
    bores = [r for r in rows if r["kind"] == "bore_group"]
    _confirm_geometry(revision.original, material_reference(old, bores))
    target = deepcopy(old)
    w = revision.layout.width
    for before, after in revision.changes:
        matches = [r for r in target["regions"] if r["type"] == "box" and r.get("operation") == "cut"
                   and _same(before, tuple(zip(r["low"], r["high"])))]
        if len(matches) != 1:
            raise Stop("section_scope")
        matches[0]["low"][w], matches[0]["high"][w] = after[w]
    if not valid_material({k: v for k, v in target.items() if k not in ("source", "inherited")}):
        raise Stop("section_scope")
    _confirm_geometry(revision.expected, material_reference(target, bores))
    target["source"] = request
    return [target if r is old else r for r in rows]


def try_private(model, evaluation, review, intent, issue):
    """One isolated attempt on an unpublished design, sharing the spatial trial budget."""
    from agent import feature_model
    from agent.build_events import notify
    from agent.design_state import bare
    from core.design_checks import measure_requirements
    from core.feature_plan import decode
    from core.section_change import Authority
    from core.spatial_checks import measure_spatial

    if (not issue or issue["status"] != "fail" or evaluation is None
            or review.guarded or review.live or review.baseline or review.creation_record
            or review.section_trial_used or intent and intent.trial_used
            or review.collecting or review.requirements.incomplete):
        return
    target = issue["target"]
    specs = [bare(r) for r in review.requirements.rows]
    other = [s for s in specs if s != target]
    if (len(other) != len(specs)-1 or any(s["kind"] == "cut_section" for s in other)
            or any(r["status"] != "pass" for r in measure_requirements(model.shape, other))):
        return
    # No numeric reference, no automatic choice of master, center or side.
    if target.get("equal") and "width" not in target:
        review.section_stop = "section_anchor"
        return
    if "positions" not in target and "width" not in target:
        return
    try:
        revision = reference(model.shape, target, Authority())
        plan = decode(model.record)
        patch = revision.patch(plan, model)
    except Exception:
        return
    review.section_trial_used = True
    if intent:
        intent.trial_used = True
    try:
        revised = {**plan, "params": {**plan["params"], **patch}}
        trial = feature_model._build(revised, submitted=True, evaluation=evaluation.fork(),
                                     requirements=review.requirements.rows)
        notify("measure")
        revision.confirm(trial.shape)
        feature_model.check_candidate(trial, review)
        if intent:
            readings = measure_spatial(trial.shape, intent.brief)
            if not readings or any(r["status"] != "pass" for r in readings):
                notify("trial_discarded")
                return
            intent.readings = readings
        trial.local_summary = ("Corrected a measured section on an unpublished candidate. "
                               "Rechecked the original requirements and both material differences.")
        return trial
    except Exception:
        # The first rejection and its private graph remain authoritative.
        notify("trial_discarded")
        return
