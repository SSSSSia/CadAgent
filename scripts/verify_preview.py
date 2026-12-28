"""FreeCAD GUI check for verify_workbench's isolated, synthetic document only."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import time


def verify_preview(panel, state, changes, preview=None):
    """Exercise ƒ(x) without accepting a change. A nonzero difference is required."""
    import FreeCAD
    import FreeCADGui
    import pivy.coin  # noqa: F401 — register SWIG types before getSceneGraph()
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication

    from agent.tools import get_code_history
    from core.snapshot import snapshot_count
    from ui.params_dialog import ParamsDialog
    from ui.strings import t

    doc = FreeCAD.ActiveDocument
    name, _, key = state["target"].partition(".")
    assert doc.Name == name and changes
    obj = doc.getObject(key)
    assert f"{doc.Uid}:{obj.ID}" == state["identity"]
    view = FreeCADGui.getDocument(name).activeView()
    graph = view.getSceneGraph()

    def baseline():
        return deepcopy((
            [item.Name for item in doc.Objects], obj.Shape.hashCode(), obj.Shape.Volume,
            obj.CadAgentPlan, obj.ViewObject.Visibility, obj.ViewObject.Transparency,
            doc.UndoCount, doc.RedoCount, get_code_history(), snapshot_count(),
            panel._session.design_state, panel._session.design_reports,
        ))

    def settle():
        until = time.monotonic() + 0.35
        while time.monotonic() < until:
            QApplication.processEvents()
            time.sleep(0.01)

    original = baseline()
    errors, shown = [], []

    def interact(switch):
        dialog = QApplication.activeModalWidget()
        other = None
        try:
            assert isinstance(dialog, ParamsDialog), type(dialog)
            cells = {dialog.table.item(i, 0).text(): dialog.table.item(i, 1)
                     for i in range(dialog.table.rowCount())}
            assert not dialog._preview_button.isEnabled()
            for field, value in changes.items():
                cells[field].setText(str(value))
            assert dialog._preview_button.isEnabled(), dialog.hint.text()
            dialog._preview_button.click()
            settle()
            overlay = dialog._overlay
            assert overlay.current() and dialog._legend.isVisible(), dialog.hint.text()
            assert overlay.node.getNumChildren() > 2 and baseline() == original
            previous = panel._session.design_state
            if previous.get("constraints") and previous.get("identity") == state["identity"]:
                assert dialog._report.isVisible()
                assert t("feature_preview_report") in dialog._report.toPlainText()
                assert t("design_revision", revision=previous["revision"]) in dialog._report.toPlainText()
            node = overlay.node
            if switch:
                other = FreeCAD.newDocument("PreviewScope")
                FreeCAD.setActiveDocument(other.Name)
                settle()
                assert graph.findChild(node) < 0 and not dialog._legend.isVisible()
                assert not dialog._ok_button.isEnabled()
            else:
                if preview:
                    dest = Path(preview)
                    assert dest.suffix.lower() == ".png" and not dest.exists()
                    view.saveImage(str(dest), 900, 680, "Current")
                    assert not QImage(str(dest)).isNull()
                    panel_path = dest.with_name(dest.stem + "-report.png")
                    assert not panel_path.exists() and dialog.grab().save(str(panel_path), "PNG")
                field = next(iter(changes))
                cells[field].setText("NaN")
                assert graph.findChild(node) < 0 and not dialog._preview_button.isEnabled()
                cells[field].setText(str(changes[field]))
                dialog._preview_button.click()
                assert overlay.current(), dialog.hint.text()
                node = overlay.node
            shown.append(node)
        except Exception as exc:
            errors.append(exc)
        finally:
            if dialog:
                dialog.reject()
            if other:
                FreeCAD.setActiveDocument(name)
                FreeCAD.closeDocument(other.Name)

    for switch in (False, True):
        QTimer.singleShot(200, lambda mode=switch: interact(mode))
        panel.btn_params.click()
        if errors:
            raise errors[0]
        assert shown and graph.findChild(shown.pop()) < 0
        assert baseline() == original
    print("PASS temporary Coin difference, invalidation, cancel and document switch without edits", flush=True)
