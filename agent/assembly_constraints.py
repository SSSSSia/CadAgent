"""Rigid link placements with semantic anchors, live FreeCAD expressions and audited updates.

Points and selectors use the coordinates of each source document, including
placements of its containers. An attached member uses its parent's frame for
the XYZ offset and relative rotation. Native links retain the part placement.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
from itertools import combinations
import json
import math
from pathlib import Path

from agent.assembly import assembly_target, require_saved_source
from agent.document_edit import current_edit
from agent.feature_model import _confirm_geometry
from agent.feature_references import reference_point
from agent.verification import _output
from core.assembly_plan import ANGLES, TRANSLATION, compile_assembly
from core.coordinates import AXES

_RECORD = "CadAgentAssembly"
_SIGNATURE = "CadAgentBinding"
_OFFSET = "CadOffset"
_TOL = 1e-6


@dataclass
class Member:
    spec: dict
    key: str
    obj: object
    shape: object
    parent_frame: object
    world: object
    pose: object
    offset: object
    expression: str
    anchors: tuple | None


@dataclass(frozen=True)
class AssemblyReport:
    links: int
    mates: int
    max_error_mm: float
    pairs_checked: int = 0
    overlaps: tuple = ()

    @property
    def pairs_unchecked(self):
        return self.links * (self.links - 1) // 2 - self.pairs_checked


def _same(a, b):
    # FreeCAD 1.1 marks an App::Link touched when isSame is called on the
    # live Rotation proxy. Compare detached values so verification stays read-only.
    return (a.Base-b.Base).Length <= _TOL and a.copy().Rotation.isSame(b.copy().Rotation, 1e-8)


def _point(shape, spec, path):
    from FreeCAD import Vector

    if isinstance(spec, dict):
        return reference_point(shape, spec, path)
    return Vector(*spec)


def _rotation(spec):
    from FreeCAD import Rotation, Vector

    mate = spec.get("mate", {})
    if "align" not in mate:
        return Rotation(*(spec[k] for k in ANGLES))
    anchor = Vector(*AXES[mate["at"]["direction"]])
    origin = Vector(*AXES[mate["from"]["direction"]])
    axis = -anchor if mate["align"] == "opposed" else anchor
    return Rotation(anchor, mate["twist"]).multiply(Rotation(origin, axis))


def _source(obj, spec):
    if obj is None or getattr(obj, "Name", "") != spec["object"]:
        raise ValueError(f"Missing source object for {spec['id']}. Use internal names of open documents.")
    require_saved_source(obj)
    if not Path(obj.Document.FileName).is_file():
        raise ValueError(f"Save the source file for {spec['id']} before linking it.")
    if obj.Document.Partial:
        raise ValueError(f"Fully open the source for {spec['id']} to confirm its parent placement.")
    if not obj.isDerivedFrom("Part::Feature") or obj.TypeId == "App::Link":
        raise ValueError("Select a solid feature or PartDesign body, not a link or a container.")
    _, shape = _output(obj.Document, obj.Name)
    frame = obj.getGlobalPlacement().multiply(obj.Placement.inverse())
    return shape, frame


def _solve(plan, objects=None):
    import FreeCAD as app

    members, docs = {}, app.listDocuments()
    for i, spec in enumerate(plan["links"], 1):
        name = spec["id"]
        if objects is None:
            doc = docs.get(spec["document"])
            if doc is None:
                raise ValueError(f"Open source document {spec['document']} first.")
            obj = doc.getObject(spec["object"])
        else:
            obj = objects[name]
        shape, frame = _source(obj, spec)
        delta = app.Vector(*(spec[k] for k in TRANSLATION))
        rotation = _rotation(spec)
        anchors, expression = None, ""
        if "mate" in spec:
            mate = spec["mate"]
            parent = members[mate["to"]]
            here = _point(shape, mate["from"], name + ".mate.from")
            there = _point(parent.shape, mate["at"], name + ".mate.at") + delta
            relative = app.Placement(there - rotation.multVec(here), rotation)
            world = parent.world.multiply(relative)
            offset = parent.parent_frame.inverse().multiply(relative).multiply(frame)
            expression = f"{parent.key}.LinkPlacement * {_OFFSET}"
            anchors = here, there
        else:
            world = app.Placement(delta, rotation)
            offset = world.multiply(frame)
        pose = world.multiply(frame)
        if not all(math.isfinite(v) for v in (*pose.Base, *pose.Rotation.Q, *offset.Base, *offset.Rotation.Q)):
            raise ValueError(f"Nonfinite placement for {name}.")
        members[name] = Member(spec, f"Member{i:03}", obj, shape, frame, world, pose,
                               offset, expression, anchors)
    return members


def _identity(obj):
    return [obj.Document.Uid, obj.Name, obj.ID]


def _frames(obj):
    """Pin the outermost placement container, even for a partially loaded link."""
    frames = [obj]
    while parent := frames[-1].getParentGeoFeatureGroup():
        if parent in frames or parent.Document is not obj.Document:
            raise ValueError("Cannot resolve the part's placement chain.")
        frames.append(parent)
    return frames


def _pose(placement):
    return [*placement.Base, *placement.Rotation.Q]


def _placement(data):
    from FreeCAD import Placement, Rotation, Vector
    if (not isinstance(data, list) or len(data) != 7
            or not all(type(x) in (float, int) and math.isfinite(x) for x in data)):
        raise ValueError("Invalid stored assembly pose.")
    return Placement(Vector(*data[:3]), Rotation(*data[3:]))


def _save_meta(meta, plan, members):
    prior = {name: {"source": list(map(_identity, _frames(m.obj))),
                    "pose": _pose(m.pose), "offset": _pose(m.offset)}
             for name, m in members.items()}
    record = json.dumps({"version": 1, "plan": plan, "bindings": prior}, separators=(",", ":"), allow_nan=False)
    setattr(meta, _RECORD, record)
    setattr(meta, _SIGNATURE, hashlib.sha256(record.encode()).hexdigest())


def _read(doc):
    """Use the linked objects after reopen. Their document Names may have changed."""
    meta = doc.getObject("CadAssembly") if doc else None
    raw = getattr(meta, _RECORD, "")
    if (not raw or meta.TypeId != "App::VarSet" or meta.ExpressionEngine
            or hashlib.sha256(raw.encode()).hexdigest() != getattr(meta, _SIGNATURE, "")):
        raise ValueError("Missing or changed assembly definition. Select a managed assembly.")
    data = json.loads(raw)
    if data.get("version") != 1:
        raise ValueError("Unknown assembly version.")
    plan = compile_assembly(data["plan"])
    if len(doc.Objects) != len(plan["links"]) + 1:
        raise ValueError("The assembly object list has changed.")
    objects, keys = {}, {}
    for i, spec in enumerate(plan["links"], 1):
        name = spec["id"]
        prior = data["bindings"][name]
        keys[name] = f"Member{i:03}"
        link = doc.getObject(keys[name])
        if (link is None or link.TypeId != "App::Link" or not link.LinkTransform
                or link.ElementCount or link.LinkCopyOnChange != "Disabled" or link.LinkExecute
                or math.dist(link.ScaleVector, (1, 1, 1)) > 1e-9
                or not _same(link.LinkPlacement, _placement(prior["pose"]))):
            raise ValueError(f"Missing, modified or moved assembly member {name}.")
        objects[name] = obj = link.LinkedObject
        if not getattr(obj, "Document", None) or obj.Document is doc:
            raise ValueError(f"Missing source for {name}.")
        frames = _frames(obj)
        if (list(map(_identity, frames)) != prior["source"]
                or getattr(meta, f"Frame{i:03}", None) is not frames[-1]):
            raise ValueError(f"Source identity changed for {name}.")
        expected = []
        if "mate" in spec:
            parent = keys[spec["mate"]["to"]]
            expected = [("LinkPlacement", f"{parent}.LinkPlacement * {_OFFSET}")]
            if (_OFFSET not in link.PropertiesList
                    or not _same(getattr(link, _OFFSET), _placement(prior["offset"]))):
                raise ValueError(f"Relative placement changed for {name}.")
        if list(link.ExpressionEngine) != expected:
            raise ValueError(f"Constraint expressions changed for {name}.")
    return plan, _solve(plan, objects)


def _interference(shapes, budget=128):
    """Count only separated bounds or valid OCC intersections as conclusive.

    Touching faces alone have zero interference volume. Limit expensive
    booleans on large stacks and explicitly leave other pairs unchecked.
    """
    overlaps, checked = [], 0
    for (a, left), (b, right) in combinations(shapes.items(), 2):
        if not left.BoundBox.intersect(right.BoundBox):
            checked += 1
            continue
        if not budget:
            continue
        budget -= 1
        try:
            common = left.common(right)
            if common.isNull() or not common.isValid():
                continue
            volumes = [s.Volume for s in common.Solids]
            if any(not math.isfinite(v) or v <= 0 for v in volumes):
                continue
            volume = math.fsum(volumes)
            if not math.isclose(volume, common.Volume, abs_tol=1e-6, rel_tol=0):
                continue
        except Exception:
            continue
        checked += 1
        if volume > 1e-6:
            overlaps.append((a, b, volume))
    return checked, tuple(overlaps)


def _check(doc, members, *, interference=False):
    """Measure each live link, including transformed material and anchor residual."""
    frames, errors, measured = {}, [], {}
    count = 0
    for name, member in members.items():
        link = doc.getObject(member.key)
        actual = link.LinkPlacement
        if not _same(actual, member.pose):
            raise ValueError(f"Placement of {name} is out of date. Check the source and use /assembly update.")
        frames[name] = frame = actual.multiply(member.parent_frame.inverse())
        errors.append((actual.Base-member.pose.Base).Length)
        if member.anchors:
            count += 1
            here, there = member.anchors
            parent = frames[member.spec["mate"]["to"]]
            errors.append((frame.multVec(here)-parent.multVec(there)).Length)
            if errors[-1] > _TOL:
                raise ValueError(f"Mate residual exceeds tolerance for {name}.")
        expected = member.shape.copy()
        expected.Placement = member.world.multiply(expected.Placement)
        measured[name] = _output(doc, link.Name)[1]
        _confirm_geometry(measured[name], expected)
    checked, overlaps = _interference(measured) if interference else (0, ())
    return AssemblyReport(len(members), count, max(errors), checked, overlaps)


def verify_assembly(doc, *, interference=False):
    _, members = _read(doc)
    return _check(doc, members, interference=interference)


def preview_assembly(plan):
    """Resolve proposed references without creating links, transactions or files."""
    _solve(compile_assembly(plan))


def create_assembly(plan):
    """Resolve all links before creating a new independent managed document."""
    import FreeCAD as app

    plan = compile_assembly(plan)
    members = _solve(plan)
    with assembly_target(app, plan["name"]) as doc:
        meta = doc.addObject("App::VarSet", "CadAssembly")
        meta.Label = "CadAgent · Assembly"
        for prop in (_RECORD, _SIGNATURE):
            meta.addProperty("App::PropertyString", prop, "CadAgent")
            meta.setEditorMode(prop, 1)
        for i, (name, member) in enumerate(members.items(), 1):
            # App::Link alone can load just a nested part on reopen, dropping
            # the placement of its ancestors from getGlobalPlacement().
            prop = f"Frame{i:03}"
            meta.addProperty("App::PropertyXLink", prop, "CadAgent")
            setattr(meta, prop, _frames(member.obj)[-1])
            meta.setEditorMode(prop, 1)
            link = doc.addObject("App::Link", member.key)
            link.LinkedObject = member.obj
            link.LinkTransform = True
            link.Label = name
            if member.expression:
                link.addProperty("App::PropertyPlacement", _OFFSET, "CadAgent")
                setattr(link, _OFFSET, member.offset)
                link.setEditorMode(_OFFSET, 1)
                link.setExpression("LinkPlacement", member.expression)
            else:
                link.LinkPlacement = member.pose
        _save_meta(meta, plan, members)
        doc.recompute()
        verify_assembly(doc)
        if edit := current_edit():
            edit.validate_assembly = lambda: verify_assembly(doc)
    return doc


def update_assembly(doc):
    """Re-resolve live references, never silently replace a user's manual pose."""
    import FreeCAD as app

    if not doc or app.ActiveDocument is not doc:
        raise ValueError("Activate the assembly first.")
    plan, members = _read(doc)
    with assembly_target(app, doc.Name, doc):
        for member in members.values():
            link = doc.getObject(member.key)
            if member.expression:
                setattr(link, _OFFSET, member.offset)
            else:
                link.LinkPlacement = member.pose
        _save_meta(doc.CadAssembly, plan, members)
        doc.recompute()
        result = verify_assembly(doc)
        if edit := current_edit():
            edit.validate_assembly = lambda: verify_assembly(doc)
    return result
