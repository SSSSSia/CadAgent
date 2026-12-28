"""Camera-only tool for the active FreeCAD 3D view."""
from __future__ import annotations

import json


VIEW_ORIENTATIONS = {
    "current": None,
    "top": "viewTop",
    "bottom": "viewBottom",
    "front": "viewFront",
    "back": "viewRear",
    "left": "viewLeft",
    "right": "viewRight",
    "isometric": "viewIsometric",
}


def set_view(args_json: str) -> str:
    """Change the camera only. Called on the GUI thread via tool_dispatch."""
    try:
        args = json.loads(args_json)
    except (TypeError, ValueError):
        return "ERROR: set_view expects a JSON object."
    if not isinstance(args, dict) or args.keys() - {"orientation", "fit"}:
        return "ERROR: set_view accepts only orientation and fit."
    orientation = args.get("orientation", "current")
    fit = args.get("fit", True)
    if not isinstance(orientation, str) or orientation not in VIEW_ORIENTATIONS:
        return "ERROR: Choose an orientation from " + ", ".join(VIEW_ORIENTATIONS) + "."
    if not isinstance(fit, bool):
        return "ERROR: fit must be true or false."

    # Keep schema imports usable outside FreeCAD. Only dispatch needs the GUI.
    try:
        import FreeCADGui
        gui_doc = FreeCADGui.activeDocument()
        if gui_doc is None:
            return "ERROR: No active document. Open a document with a 3D view."
        view = gui_doc.activeView()
        if view is None or not callable(getattr(view, "fitAll", None)):
            return "ERROR: No active 3D view."
        method = VIEW_ORIENTATIONS[orientation]
        if method:
            getattr(view, method)()
        if fit:
            view.fitAll()
    except (ImportError, AttributeError, ReferenceError, RuntimeError) as exc:
        return f"ERROR: Cannot set the 3D view. {exc}"
    return f"OK: View orientation={orientation}, fit={str(fit).lower()}. Geometry unchanged."
