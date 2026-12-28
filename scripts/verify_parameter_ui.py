"""Exercise parameter filters on verify_workbench's own temporary feature graph."""
from __future__ import annotations

from pathlib import Path


def verify_parameter_ui(panel, state, draft, screenshot=None):
    import FreeCAD
    from PySide6 import QtCore, QtGui, QtWidgets as W
    from ui.params_dialog import ParamsDialog
    from ui.strings import t

    doc = FreeCAD.ActiveDocument
    obj = doc.getObject(state["target"].partition(".")[2])
    baseline = (obj.Shape.hashCode(), obj.CadAgentPlan, doc.UndoCount)
    done, errors = [], []

    def interact():
        dialog = W.QApplication.activeModalWidget()
        try:
            assert isinstance(dialog, ParamsDialog)
            editor = dialog.editor
            table = dialog.table
            rows = {table.item(i, 0).text(): i for i in range(table.rowCount())}
            def visible():
                return {key for key, i in rows.items() if not table.isRowHidden(i)}

            assert editor.sources and not editor.prior.isVisible()
            assert table.horizontalHeader().visualIndex(2) < table.horizontalHeader().visualIndex(1)
            assert all(table.item(i, 3).text() == "mm" for i in rows.values())
            assert not table.item(0, 2).flags() & QtCore.Qt.ItemFlag.ItemIsEditable
            editor.search.setText("STOCK.size")
            assert visible() == {"height", "width"}
            editor.search.clear()
            editor.group.setCurrentIndex(editor.group.findData("node:tool"))
            assert visible() == {"radius"}
            editor.group.setCurrentIndex(0)
            for name, value in draft.items():
                i = rows[name]
                table.item(i, 1).setText(str(value))
                assert table.item(i, 2).text() == str(state["plan"]["params"][name])
            assert dialog._ok_button.isEnabled() and editor.prior.isVisible()
            editor.search.setText("$height")
            assert visible() == {"height"} and "隐藏" in editor.summary.text()
            editor.search.setFocus()
            event = QtGui.QKeyEvent(QtCore.QEvent.Type.KeyPress, QtCore.Qt.Key.Key_Return,
                                    QtCore.Qt.KeyboardModifier.NoModifier)
            W.QApplication.sendEvent(editor.search, event)
            assert dialog.isVisible() and dialog.result_params() is None
            assert dialog._preview() == draft
            editor.search.clear()
            editor.group.setCurrentIndex(editor.group.findData("changed"))
            assert visible() == set(draft)
            dialog._preview_button.click()
            assert dialog.details.currentIndex() == 1 and dialog._report.isVisible(), dialog.hint.text()
            assert t("feature_preview_report") in dialog._report.toPlainText()
            assert "偏差 2" in editor.prior.text(), editor.prior.text()
            if screenshot:
                dest = Path(screenshot)
                dest = dest.with_name(dest.stem + "-parameters.png")
                W.QApplication.processEvents()
                assert not dest.exists() and dialog.grab().save(str(dest), "PNG")
            editor.reset.click()
            assert not editor.changed and not editor.prior.isVisible()
            assert not dialog._ok_button.isEnabled() and not dialog._overlay.current()
            assert dialog.details.currentIndex() == 0 and not dialog.details.isTabEnabled(1)
            assert dialog._values() == state["plan"]["params"]
            editor.group.setCurrentIndex(0)
            table.item(rows["width"], 1).setText("NaN")
            editor.search.setText("height")
            assert not dialog._ok_button.isEnabled() and not dialog._preview_button.isEnabled()
            done.append(True)
        except Exception as exc:
            errors.append(exc)
        finally:
            if dialog:
                dialog.reject()

    QtCore.QTimer.singleShot(150, interact)
    panel.btn_params.click()
    if errors:
        raise errors[0]
    assert done and baseline == (obj.Shape.hashCode(), obj.CadAgentPlan, doc.UndoCount)
    print("PASS parameter search, unit, feature groups, hidden draft, previous targets, preview and reset", flush=True)
