"""Document context and viewport updates for the panel's GUI-thread tool calls."""
from __future__ import annotations

import FreeCAD
import FreeCADGui

from agent.tools import dispatch_tool
from agent.document_edit import reviewing
from agent.tool_defs import GEOMETRY_EDIT_TOOLS
from core.doc_analyzer import analyze_all_documents, analyze_document
from core.logger import log_warning


def document_context() -> str:
    """Read the same live document context at turn start and after edits."""
    try:
        doc = FreeCAD.ActiveDocument
        if doc is None:
            return ""
        if len(FreeCAD.listDocuments()) > 1:
            return analyze_all_documents()
        return analyze_document(doc)
    except Exception as exc:
        log_warning(f"Document analysis failed: {exc}")
        return ""


def _visible_shapes() -> dict[str, dict[str, int]] | None:
    """Snapshot shape identity and placement without retaining live OCC objects.

    Object counts and bounding boxes alone miss edits such as drilling a hole.
    Code can create a document or modify one other than the active document.
    """
    try:
        result = {}
        for name, doc in FreeCAD.listDocuments().items():
            stamps = {}
            for obj in doc.Objects:
                if not getattr(getattr(obj, "ViewObject", None), "Visibility", True):
                    continue
                shape = getattr(obj, "Shape", None)
                if shape is not None and not shape.isNull():
                    stamps[obj.Name] = shape.hashCode()
            result[name] = stamps
        return result
    except Exception as exc:
        # Tracking is optional. Never prevent a tool call or treat a failed
        # snapshot as evidence that every open document is brand new.
        log_warning(f"Could not inspect visible geometry: {exc}")
        return None


def _orient_before_fit(view, direction=None):
    """Fit the final projection, even when FreeCAD animates its view commands."""
    try:
        from pivy import coin
        eye = FreeCAD.Vector(*(direction or (1, -1, 1)))
        rotation = FreeCAD.Rotation(FreeCAD.Vector(), FreeCAD.Vector(0, 0, 1), eye, "ZYX")
        view.getCameraNode().orientation.setValue(coin.SbRotation(*rotation.Q))
    except (ImportError, AttributeError, TypeError, RuntimeError, ValueError):
        # Older hosts may lack the Coin bindings. Retain native view commands.
        if direction:
            view.setCameraOrientation(FreeCAD.Rotation(
                FreeCAD.Vector(), FreeCAD.Vector(0, 0, 1), FreeCAD.Vector(*direction), "ZYX"))
        else:
            view.viewIsometric()


def _first_view(view, name, before, intent):
    """Choose an initial angle only when the target had no visible geometry."""
    if before.get(name):
        return
    if (intent and getattr(intent, "direct", False) is True and intent.live
            and intent.live["target"].partition(".")[0] == name):
        if name not in before or view.getViewDirection().z <= -.999999:
            _orient_before_fit(view)
    elif (intent and getattr(intent, "derived", False) is True and intent.live
            and intent.live["target"].partition(".")[0] == name):
        from agent.request_context import requested_outputs
        from ui.concept_view import viewing_direction
        if "set_view" in requested_outputs(intent.request):
            return
        if name in before and view.getViewDirection().z > -.999999:
            return  # An existing document already has a custom orientation.
        _orient_before_fit(view, viewing_direction(intent.readings))
    elif name not in before:
        view.viewIsometric()


def _fit_changed_views(before: dict[str, dict[str, int]], intent=None) -> None:
    for name, shapes in (_visible_shapes() or {}).items():
        if not shapes or shapes == before.get(name):
            continue
        try:
            gui_doc = FreeCADGui.getDocument(name)
            view = gui_doc.activeView() if gui_doc else None
            if view is None:
                continue
            try:
                _first_view(view, name, before, intent)
            except Exception as exc:
                log_warning(f"Could not orient initial view for {name}: {exc}")
            view.fitAll()
        except Exception as exc:
            log_warning(f"Failed to adjust 3D view for {name}: {exc}")


def update_panel_features(state: dict, changes: dict, *, regions=None, approval=None) -> str:
    """Apply a manual edit to the model identified when the dialog opened."""
    from agent.tools import update_feature_parameters
    before = _visible_shapes()
    options = {}
    if regions is not None:
        options["regions"] = regions
    if approval is not None:
        options["approval"] = approval
    result = update_feature_parameters(state, changes, **options)
    if before is not None and result.startswith("OK:") and getattr(result, "edited", True):
        _fit_changed_views(before)
    return result


def preview_panel_features(state: dict, changes: dict, design_state=None) -> dict:
    """Recheck old requirements only for the same document and output object."""
    from agent.feature_model import preview_changes
    if not design_state or any(
        not state.get(key) or design_state.get(key) != state[key] for key in ("target", "identity")
    ):
        design_state = None
    return preview_changes(state, changes, design_state=design_state)


def design_target_is_open(state: dict) -> bool:
    """Check the saved object's identity across documents, independently of focus."""
    if not state or not state.get("target") or not state.get("identity"):
        return False
    doc_name, _, name = state["target"].partition(".")
    try:
        doc = FreeCAD.listDocuments().get(doc_name)
        obj = doc.getObject(name) if doc else None
        return obj is not None and f"{doc.Uid}:{obj.ID}" == state["identity"]
    except (ReferenceError, RuntimeError):
        return False


def dispatch_panel_tool(loop, name: str, args: str) -> str:
    """Frame each successful edit immediately and refresh context before the next call."""
    editing = name in GEOMETRY_EDIT_TOOLS
    if (editing and getattr(loop, "local_edit", False) is True
            and getattr(loop, "local_creation", False) is not True):
        from ui.panel_params import _active_target
        try:
            _active_target()
        except (AttributeError, ValueError, RuntimeError, ReferenceError) as exc:
            return f"ERROR: {exc}"
    before = _visible_shapes() if editing else None
    with reviewing(loop.review if editing else None, getattr(loop, "drafts", None) if editing else None,
                   getattr(loop, "intent", None) if editing else None):
        result = dispatch_tool(name, args)
    # One API reply may contain multiple calls. Advance the live baseline
    # here so the next call sees this commit, not the entire batch's input.
    if editing and loop.review and getattr(result, "edited", False):
        loop.review.on_edit(result.target)
        result.reviewed = True
    if before is not None and result.startswith("OK:"):
        _fit_changed_views(before, getattr(loop, "intent", None))
    if editing or name == "undo_last":
        # A failed exec may already have changed the document. Undo restores
        # its own camera and can also replace the document with a new name.
        loop.update_document_context(document_context())
    return result
