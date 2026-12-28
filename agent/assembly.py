"""Build an assembly document from App::Link placements.

The planning functions are pure. ``assemble_links`` is the FreeCAD
execution layer injected into ``execute_code``.
"""
from __future__ import annotations

from contextlib import contextmanager
import math
from pathlib import Path
import re
import tempfile

from agent.document_edit import DocumentEdit, current_edit

_NUMBER_KEYS = ("x", "y", "z", "yaw", "pitch", "roll")


def normalize_link(spec: dict) -> dict:
    """Return a canonical link spec. Angles are degrees."""
    if not isinstance(spec, dict):
        raise ValueError("each link must be a dict with document and object")
    if set(spec) - {"document", "object", "label", *_NUMBER_KEYS}:
        raise ValueError("Unknown link field. Use named links with ids for a constrained assembly.")
    document = str(spec.get("document") or "").strip()
    obj = str(spec.get("object") or spec.get("label") or "").strip()
    if not document or not obj:
        raise ValueError("each link needs 'document' and 'object'")
    out = {"document": document, "object": obj}
    for key in _NUMBER_KEYS:
        raw = spec.get(key, 0)
        try:
            out[key] = float(raw)
            if isinstance(raw, bool) or not math.isfinite(out[key]):
                raise ValueError
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"link {key} must be a number, got {raw!r}") from exc
    return out


def normalize_links(specs) -> list[dict]:
    if not isinstance(specs, (list, tuple)) or not specs:
        raise ValueError("links must be a non-empty list")
    return [normalize_link(spec) for spec in specs]


def link_object_name(source_name: str, index: int) -> str:
    """FreeCAD object names cannot contain spaces or punctuation."""
    safe = re.sub(r"\W+", "_", source_name).strip("_") or "Part"
    return f"Link_{safe}_{index}"


def assemble_with(name, specs, lookup_object, open_assembly, add_link):
    """Place each source object as a link. Callables hide FreeCAD.

    ``lookup_object(document, object)`` returns the source or None.
    ``open_assembly(name)`` returns the assembly document.
    ``add_link(document, link_name, source, pose)`` writes one link.
    ``pose`` is ``(x, y, z, yaw, pitch, roll)`` in millimetres and degrees.
    """
    links = normalize_links(specs)
    asm_name = str(name or "").strip() or "Assembly"
    sources = []
    for link in links:
        source = lookup_object(link["document"], link["object"])
        if source is None:
            raise ValueError(
                f"object {link['object']!r} was not found in document "
                f"{link['document']!r}"
            )
        sources.append(source)
    document = open_assembly(asm_name)
    created = []
    for index, (link, source) in enumerate(zip(links, sources), start=1):
        link_name = link_object_name(link["object"], index)
        pose = (
            link["x"], link["y"], link["z"],
            link["yaw"], link["pitch"], link["roll"],
        )
        add_link(document, link_name, source, pose)
        created.append(link_name)
    return asm_name, created


def require_saved_source(source) -> None:
    """FreeCAD refuses App::Link when the source document has never been saved."""
    document = getattr(source, "Document", None)
    file_name = getattr(document, "FileName", "") if document is not None else ""
    if file_name:
        return
    doc_name = getattr(document, "Name", "") or "document"
    raise ValueError(
        f"document {doc_name!r} is not saved. FreeCAD can only link a saved "
        "document. Save it, then call assemble_links again."
    )


@contextmanager
def assembly_target(app, name, existing=None):
    """An isolated target, committed only after the complete tool has succeeded.

    For external links FreeCAD requires a FileName on both documents. Assign a
    fresh path to the owner in memory. Save the completed assembly only once.
    Never assign a path to a source or save an existing user document.
    """
    pending = current_edit()
    edit = pending or DocumentEdit(app, existing)
    if edit.assembly is not None:
        raise ValueError("Use a separate edit for each assembly.")
    if pending is None:
        edit.begin()
    try:
        doc = existing
        if doc is None:
            from core.paths import data_root

            parent = Path(data_root()) / "assemblies"
            parent.mkdir(exist_ok=True, parents=True)
            safe = re.sub(r"\W+", "_", name).strip("_")[:64] or "Assembly"
            if re.fullmatch(r"(?i:CON|PRN|AUX|NUL|COM\d|LPT\d)", safe):
                safe = "Assembly_" + safe
            doc = app.newDocument(name)
            edit.assembly = doc
            folder = Path(tempfile.mkdtemp(prefix="cad_", dir=parent))
            edit.assembly_path = folder / f"{safe}.FCStd"
            doc.FileName = str(edit.assembly_path)
        elif not doc.FileName:
            raise ValueError("Save the existing assembly before changing links.")
        edit.assembly = doc
        yield doc
        edit.check_scope()
        if pending is None:
            edit.commit()
    except BaseException:
        if pending is None:
            edit.rollback()
        else:
            # Catching this exception in a generated code block must not
            # accidentally publish a partial assembly.
            edit.assembly_failed = True
        raise


def _document(app, name):
    try:
        return app.getDocument(name)
    except (RuntimeError, NameError):
        return None


def _legacy_source(app, link):
    doc = _document(app, link["document"])
    key = link["object"]
    source = doc.getObject(key) if doc else None
    if doc and source is None:
        matches = [o for o in doc.Objects if o.Label == key]
        if len(matches) > 1:
            raise ValueError("Ambiguous source label. Specify the internal object name.")
        source = matches[0] if matches else None
    if source is None:
        raise ValueError(f"Object {key!r} was not found in {link['document']!r}.")
    require_saved_source(source)
    return source


def assemble_links(name, specs):
    """Create or reuse legacy absolute links. Named ids opt into rigid constraints."""
    import FreeCAD as app

    name = str(name or "").strip() or "Assembly"
    if isinstance(specs, (list, tuple)) and any(
        isinstance(spec, dict) and ("mate" in spec or "id" in spec) for spec in specs
    ):
        from agent.assembly_constraints import create_assembly
        return create_assembly({"name": name, "links": list(specs)})

    existing = _document(app, name)
    objects = {obj.Name: obj for obj in existing.Objects} if existing else {}
    if any(obj.TypeId != "App::Link" for obj in objects.values()):
        raise ValueError(f"Document {name!r} already holds non-link objects. Pick a new assembly name.")
    items = []
    for index, spec in enumerate(normalize_links(specs), 1):
        source = _legacy_source(app, spec)
        if source.Document is existing:
            raise ValueError("An assembly cannot link itself.")
        key = link_object_name(spec["object"], index)
        if key in objects:
            old = objects[key]
            if (old.LinkedObject is not source or old.ExpressionEngine
                    or "CadAgentPose" not in old.PropertiesList
                    or not old.CadAgentPose.isSame(old.Placement, 1e-8)):
                raise ValueError(f"Link {key} was changed or is user-owned. Use a new assembly.")
        x, y, z, yaw, pitch, roll = (spec[k] for k in _NUMBER_KEYS)
        pose = app.Placement(app.Vector(x, y, z), app.Rotation(yaw, pitch, roll))
        items.append((key, source, pose))

    with assembly_target(app, name, existing) as doc:
        placed = []
        for key, source, pose in items:
            link = objects.get(key)
            if link is None:
                link = doc.addObject("App::Link", key)
                link.LinkedObject = source
                link.Label = key
                link.addProperty("App::PropertyPlacement", "CadAgentPose", "CadAgent")
                link.setEditorMode("CadAgentPose", 1)
            link.Placement = pose
            link.CadAgentPose = pose
            placed.append((link, source, pose))
        doc.recompute()

        def verify():
            for link, source, pose in placed:
                if (link.LinkedObject is not source or "Invalid" in link.State or "Touched" in link.State
                        or not link.Placement.isSame(pose, 1e-8) or not link.CadAgentPose.isSame(pose, 1e-8)):
                    raise ValueError(f"Invalid assembly link {link.Name}.")

        verify()
        if edit := current_edit():
            edit.validate_assembly = verify
    return doc
