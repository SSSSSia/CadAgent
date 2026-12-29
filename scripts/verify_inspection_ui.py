"""Independent workbench checks. Only the native file choosers and text input are substituted."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
from unittest.mock import patch


def verify_inspection(panel, doc, stock, request, preview):
    import FreeCAD as App
    import FreeCADGui as Gui
    from FreeCAD import Vector
    from PySide6 import QtWidgets as W
    from agent.feature_model import _confirm_geometry
    from agent.inspection_target import InspectionTarget
    from core.contract_files import digest, load_brep
    from core.snapshot import snapshot_count
    from ui.strings import t
    from verify_panel_ui import capture

    obj, = doc.Objects
    saved = obj.Shape.copy()
    action, = [a for a in panel.btn_models.menu().actions() if a.data() == "contract_check"]

    def session():
        return (panel._session.message_count(), len(panel._session.code_history), snapshot_count(),
                panel._loop.budget.calls, panel.text_input.toPlainText(), panel.chat_display.toPlainText())

    panel.text_input.setPlainText("Unsent")
    state = session()
    Gui.Selection.clearSelection()
    item = InspectionTarget.capture()
    Gui.Selection.addSelection(doc.Name, obj.Name, "Face1")
    try:
        InspectionTarget.capture()
    except ValueError:
        pass
    else:
        raise AssertionError("A selected face was accepted as a whole output")
    Gui.Selection.clearSelection()
    Gui.Selection.addSelection(doc.Name, obj.Name)
    item.confirm()
    with tempfile.TemporaryDirectory(prefix="cad_check_ui_") as temp:
        directory = Path(temp)
        output = directory/"candidate.brep"
        saved_report = directory/"report.json"
        spec, original, wrong = [directory/p for p in ("target.json", "original.brep", "moved.brep")]
        spec.write_text(json.dumps(dict(version=1,
            requirements=[dict(kind="extent", axis="Y", value=21), dict(kind="volume", value=12024)],
            spatial=dict(solids=1, checks=[dict(kind="filled", at=[7, 7, 15], radius=.5)]),
            change=dict(operation="add", regions=[dict(min=[3, 6, 12], max=[11, 9, 18])]))), encoding="utf8")
        stock.exportBrep(str(original))
        moved = saved.copy()
        moved.translate(Vector(.01, 0, 0))
        moved.exportBrep(str(wrong))

        def exercise(dialog):
            dialog.show()
            W.QApplication.processEvents()
            assert panel._local_running and not dialog.save.isEnabled()

            def check(*paths):
                with patch.object(W.QFileDialog, "getOpenFileName", side_effect=[(str(p), "") for p in paths]):
                    dialog.load.click()

            def enter(text):
                with patch.object(W.QInputDialog, "getMultiLineText", return_value=(text, True)):
                    dialog.text.click()

            def save(button, path):
                with patch.object(W.QFileDialog, "getSaveFileName", return_value=(str(path), "")):
                    button.click()

            check("")
            assert dialog.result is None and t("contract_intro") == dialog.status.text()
            from ui.contract_worker import _invoke

            def slow(*args):
                return _invoke(*args, timeout=1)

            with patch("ui.contract_worker._invoke", side_effect=slow):
                enter(request)
            assert not dialog.result and t("contract_timeout") == dialog.detail.toPlainText()
            assert dialog.load.isEnabled() and not dialog.save.isEnabled()
            enter(request)
            assert dialog.result and dialog.result["status"] == "verified", dialog.detail.toPlainText()
            enter(request + "额外要求表面光滑。")
            assert not dialog.save.isEnabled() and t("contract_bad_request") == dialog.detail.toPlainText()
            save(dialog.export, output)
            restored, checksum = load_brep(output)
            _confirm_geometry(saved, restored)
            check(output)
            assert not dialog.result and t("contract_self") == dialog.detail.toPlainText()
            truncated = directory/"truncated.brep"
            truncated.write_bytes(output.read_bytes()[:-300])
            check(truncated)
            assert not dialog.result and t("contract_bad_file") == dialog.detail.toPlainText()
            check(wrong)
            assert dialog.result["status"] == "mismatch"
            assert dialog.result["rows"][0]["extra_mm3"] > 0
            assert "22.01" in dialog.detail.toPlainText() and "-7.99" in dialog.detail.toPlainText()
            capture(dialog, preview, "contract-mismatch")
            check(spec, original)
            result = dialog.result
            assert result and result["status"] == "verified", dialog.detail.toPlainText()
            assert len(result["rows"]) == 5 and abs(result["rows"][-1]["added_mm3"]-144) < 1e-6
            assert result["inputs"]["candidate_sha256"] == checksum == digest(output.read_bytes())
            assert result["inputs"]["before_sha256"] == digest(original.read_bytes())
            assert not dialog.detail.horizontalScrollBar().maximum()
            capture(dialog, preview, "contract-check")
            save(dialog.save, saved_report)
            assert json.loads(saved_report.read_text("utf8")) == result
            save(dialog.export, wrong)
            assert dialog.note.text() == t("contract_save_error")
            _confirm_geometry(moved, load_brep(wrong)[0])
            # An unrelated model becoming active inside a file picker must
            # invalidate the previous result and preclude any stale export.
            other = []

            def switch(*args, **kwargs):
                other.append(App.newDocument("ChangedInspection"))
                return str(directory/"stale.brep"), ""

            try:
                with patch.object(W.QFileDialog, "getSaveFileName", side_effect=switch):
                    dialog.export.click()
                assert other and not (directory/"stale.brep").exists()
                assert not dialog.result and not dialog.save.isEnabled() and not dialog.export.isEnabled()
                assert dialog.detail.toPlainText() == t("contract_changed")
            finally:
                for created in other:
                    App.closeDocument(created.Name)
                App.setActiveDocument(doc.Name)

        errors = []

        def run(dialog):
            try:
                exercise(dialog)
            except Exception as error:
                errors.append(error)
            finally:
                dialog.close()
                dialog.deleteLater()

        with patch.object(panel, "_exec_dialog", side_effect=run) as opened:
            action.trigger()
            opened.assert_called_once()
        if errors:
            raise errors[0]
        assert session() == state and not panel._local_running and doc.Objects == [obj]
        _confirm_geometry(obj.Shape, saved)
    Gui.Selection.clearSelection()
    panel.text_input.clear()
    print("PASS independent acceptance, export, spec, request, mismatch, self and switched target", flush=True)
