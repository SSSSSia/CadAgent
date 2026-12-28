"""Copy a managed assembly to a fresh owner so XLink paths are rebased by FreeCAD."""
from __future__ import annotations

from pathlib import Path
import tempfile

from agent.assembly_constraints import verify_assembly
from agent.document_edit import DocumentEdit, current_edit


def save_assembly_copy(doc, parent):
    """Save the links only. The source parts stay in their original files.

    FreeCAD 1.1 can retain the previous owner's relative paths on Save As.
    Copying into a document whose final FileName is known before the first
    XLink is attached lets FreeCAD compute the correct relative paths.
    """
    import FreeCAD as app

    if not doc or doc is not app.ActiveDocument or current_edit() is not None:
        raise ValueError("Activate the source assembly and finish any other edit first.")
    if not parent or not Path(parent).is_dir():
        raise ValueError("Choose an existing destination folder.")
    verify_assembly(doc)
    edit = DocumentEdit(app, None)
    edit.begin()
    try:
        dest = app.newDocument("AssemblyCopy")
        edit.assembly = dest
        # Do not expand only one side of a Windows short path. FreeCAD
        # computes XLink paths using the document's original path spelling.
        folder = Path(tempfile.mkdtemp(prefix="Assembly_", dir=Path(parent).absolute()))
        edit.assembly_path = folder / "Assembly.FCStd"
        dest.FileName = str(edit.assembly_path)
        # The graph is in parent-first order. Shallow copies retain source
        # document identities and leave the underlying solids untouched.
        for obj in doc.Objects:
            dest.copyObject(obj, False)
        dest.recompute()
        verify_assembly(dest)
        edit.commit()
    except BaseException:
        edit.rollback()
        raise
    return dest
