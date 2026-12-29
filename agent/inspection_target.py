"""Read-only, world-space inspection of a single, explicitly identified output."""
from __future__ import annotations

from dataclasses import dataclass

from agent.verification import _output
from core.contract_check import describe
from core.contract_files import digest


def _current():
    import FreeCAD
    import FreeCADGui

    doc, gui = FreeCAD.ActiveDocument, FreeCADGui.activeDocument()
    if (doc is None or not gui or gui.Document is not doc or isinstance(FreeCAD.getActiveTransaction(), tuple)
            or gui.getInEdit() is not None):
        raise ValueError("No stable document")
    # Inspect the tree object. Resolving a selected link/subelement to its
    # source silently changes its coordinate system and sometimes its document.
    selected = FreeCADGui.Selection.getSelectionEx("*", 0)
    name = ""
    if selected:
        if (len(selected) != 1 or selected[0].DocumentName != doc.Name
                or selected[0].SubElementNames):
            raise ValueError("Select one whole object")
        name = selected[0].ObjectName
        if not name:
            raise ValueError("Missing object")
    label, shape = _output(doc, name)
    obj = doc.getObject(label.partition(".")[2])
    if obj.isDerivedFrom("App::Link") or any(
            s in ("Invalid", "Touched") for s in getattr(obj, "State", ())):
        raise ValueError("Unsupported target")
    return doc, (doc.Uid, obj.ID, label), shape


@dataclass(frozen=True)
class InspectionTarget:
    document: object
    identity: tuple
    shape: object
    brep: bytes
    checksum: str
    info: dict

    @classmethod
    def capture(cls):
        import Part
        from agent.feature_model import _confirm_geometry

        doc, identity, live = _current()
        describe(live)
        text = live.copy().cleaned().exportBrepToString()
        data = text.encode("utf8")
        if not 0 < len(data) <= 32 * 1024 * 1024:
            raise ValueError("Unsupported size")
        # The exported artifact must be the exact input to the verifier.
        snapshot = Part.Shape()
        snapshot.importBrepFromString(text)
        _confirm_geometry(live, snapshot)
        return cls(doc, identity, snapshot, data, digest(data), describe(snapshot))

    def confirm(self):
        from agent.feature_model import _confirm_geometry

        doc, identity, shape = _current()
        if self.document is not doc or self.identity != identity:
            raise ValueError("Different target")
        _confirm_geometry(shape, self.shape)
