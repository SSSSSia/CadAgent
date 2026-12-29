"""Exercise reviewed parameter proposals in an actual FreeCAD workbench dialog."""
from __future__ import annotations

import json
import math
from pathlib import Path
import tempfile
from unittest.mock import patch


def verify_review_ui(panel, doc, preview):
    import FreeCAD
    import FreeCADGui
    from PySide6 import QtWidgets as W
    from PySide6.QtCore import QTimer
    from agent.feature_model import _build, _confirm_geometry, editor_state
    from core.snapshot import snapshot_count
    from ui.params_dialog import ParamsDialog
    from ui.strings import t
    from verify_panel_ui import capture
    from verify_reviewed_edit import reference, review_fixture

    plan, spec = review_fixture()
    obj = _build(plan).publish(doc)
    original = editor_state(doc)
    view = FreeCADGui.activeDocument().activeView()
    view.viewAxonometric()
    view.fitAll()
    panel._update_params_label()
    previous = snapshot_count()
    calls = panel._session.message_count()
    panel.text_input.setPlainText("Draft stays here")
    failures, visited = [], []

    def turn(callback):
        def apply():
            dialog = W.QApplication.activeModalWidget()
            try:
                assert isinstance(dialog, ParamsDialog)
                actions = {a.data(): a for a in dialog._review.button.menu().actions() if a.data()}
                callback(dialog, actions)
                visited.append(callback.__name__)
            except Exception as error:
                failures.append(error)
            finally:
                if dialog and dialog.isVisible():
                    dialog.reject()

        assert panel.btn_params.isEnabled()
        QTimer.singleShot(120, apply)
        panel.btn_params.click()
        if failures:
            raise failures[0]
        assert visited and visited[-1] == callback.__name__

    def pick(action, name, *, save=False):
        field = "getSaveFileName" if save else "getOpenFileName"
        with patch.object(W.QFileDialog, field, return_value=(str(name), "")):
            action.trigger()

    def screenshot(dialog, suffix):
        suffix = "proposal-" + suffix
        capture(dialog, preview, suffix)
        if preview:
            png = preview.with_name(preview.stem + "-" + suffix + "-view.png")
            assert not png.exists()
            view.saveImage(str(png), 840, 520, "Current")
            assert png.stat().st_size > 1500

    with tempfile.TemporaryDirectory(prefix="proposal_form_") as directory:
        base = Path(directory)
        template, goal, proposal, receipt = [base/(f+".json") for f in ("template", "goal", "proposal", "receipt")]
        goal.write_text(json.dumps(spec), encoding="utf8")

        def textual(dialog, actions):
            for i in range(dialog.table.rowCount()):
                if dialog.table.item(i, 0).text() == "depth":
                    dialog.table.item(i, 1).setText("11")
            with patch.object(W.QInputDialog, "getMultiLineText", return_value=("创建长方体，最小角点(-38,-21,0)，XYZ尺寸76×42×18。从(-19,0,18)沿-Z钻直径8、深11的盲孔。从(19,0,18)沿-Z钻直径6、深8的盲孔。", True)):
                actions["text"].trigger()
            assert not dialog._ok_button.isEnabled()
            dialog._preview_button.click()
            assert dialog._ok_button.isEnabled() and t("design_material") in dialog._report.toPlainText()
            screenshot(dialog, "textual")
            with patch.object(W.QInputDialog, "getMultiLineText", return_value=("No full specification.", True)):
                actions["text"].trigger()
            assert not dialog._ok_button.isEnabled() and not dialog._overlay.current()
            assert t("contract_bad_request") in dialog._review.message.text()

        turn(textual)
        assert snapshot_count() == previous and editor_state(doc) == original

        def inspect(dialog, actions):
            assert not dialog._ok_button.isEnabled() and len(actions) == 5
            from PySide6.QtGui import QPalette
            from ui.theme import get_theme_colors
            W.QApplication.processEvents()
            colors = get_theme_colors()
            for field in (dialog.table, dialog._report):
                pal = field.palette()
                assert pal.color(QPalette.Base).name() == colors.input_bg
                assert pal.color(QPalette.Text).name() == colors.text
            pick(actions["export"], template, save=True)
            data = json.loads(template.read_bytes())
            assert data["changes"] == {} and data["parameters"]["depth"]["current"] == 6

            def propose(**values):
                proposal.write_text(json.dumps(dict(data, changes=values)), encoding="utf8")
                pick(actions["import"], proposal)

            cells = {dialog.table.item(i, 0).text(): dialog.table.item(i, 1)
                     for i in range(dialog.table.rowCount())}
            cells["depth"].setText("8")
            propose(depth=11)
            assert cells["depth"].text() == "8" and not dialog._ok_button.isEnabled()
            dialog.editor.reset.click()
            propose(depth=11)
            assert not dialog._ok_button.isEnabled()
            dialog._preview_button.click()
            assert dialog._ok_button.isEnabled() and t("review_visual") == dialog._review.message.text()
            assert dialog._review.approval.goal is None
            pick(actions["spec"], goal)
            assert not dialog._ok_button.isEnabled()
            # Modifying the file after load cannot switch the approved basis.
            goal.write_text("{}", encoding="utf8")
            propose(depth=11, offset=21)
            assert not dialog._ok_button.isEnabled()
            dialog._on_accept()
            assert dialog.isVisible()
            dialog._preview_button.click()
            msg = dialog._report.toPlainText()
            assert dialog._overlay.current() and t("contract_outside") in msg, msg or dialog.hint.text()
            assert "offset" in msg and t("design_pass") in msg and "(16," in msg
            assert not dialog._ok_button.isEnabled() and not dialog._review.approval
            assert snapshot_count() == previous and editor_state(doc) == original
            _confirm_geometry(obj.Shape, reference(6))
            screenshot(dialog, "rejected")
            propose(depth=11)
            assert not dialog._overlay.current() and not dialog._ok_button.isEnabled()
            assert cells["offset"].text() == "19"
            dialog._preview_button.click()
            assert dialog._ok_button.isEnabled(), dialog.hint.text()
            cells["depth"].setText("12")
            assert not dialog._overlay.current() and not dialog._ok_button.isEnabled()
            cells["depth"].setText("11")
            dialog._preview_button.click()
            assert dialog._ok_button.isEnabled() and dialog._review.approval
            assert not dialog._report.horizontalScrollBar().maximum()
            screenshot(dialog, "approved")
            dialog._ok_button.click()

        turn(inspect)
        assert snapshot_count() == previous+1 and panel.btn_undo.isEnabled()
        _confirm_geometry(obj.Shape, reference(11))
        assert panel._review_receipt["checks"]["status"] == "verified"
        assert panel._session.message_count() == calls and panel.text_input.toPlainText() == "Draft stays here"

        def export(dialog, actions):
            pick(actions["receipt"], receipt, save=True)
            saved = json.loads(receipt.read_bytes())
            assert saved["matches_preview"] and abs(saved["removed_mm3"] - 80*math.pi) < 1e-6
            assert saved["changes"] == {"depth": 11} and saved["added_mm3"] == 0
            pick(actions["import"], proposal)
            assert not dialog._ok_button.isEnabled() and t("review_stale") in dialog._review.message.text()
            assert editor_state(doc)["plan"]["params"]["depth"] == 11

        turn(export)
        panel.btn_undo.click()
        restored = FreeCAD.ActiveDocument
        assert snapshot_count() == previous and editor_state(restored)["record"] == original["record"]
        _confirm_geometry(restored.Objects[0].Shape, reference(6))
        panel.text_input.clear()
    print("PASS guarded parameter proposal, stale proposal, live receipt, one undo and no model call", flush=True)
