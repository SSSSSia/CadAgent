"""Drive the real modal feature diagram from the workbench in an offline test."""
from __future__ import annotations


def verify_process(panel, preview, attempts=False):
    import FreeCAD
    from PySide6 import QtWidgets as W, QtCore
    from ui.process_dialog import ProcessDialog
    from verify_panel_ui import capture

    doc = FreeCAD.ActiveDocument
    obj = doc.Objects[0]
    before = (doc.UndoCount, obj.Shape.hashCode(), obj.CadAgentPlan, panel._session.message_count())
    done, errors = [], []

    def inspect():
        dialog = W.QApplication.activeModalWidget()
        try:
            assert isinstance(dialog, ProcessDialog)
            if attempts:
                assert dialog.link_attempts and len(dialog.attempts) == 3
                dialog.tabs.setCurrentIndex(1)
                assert "missing_parameter" in dialog.attempt_view.toPlainText()
                assert "target_mismatch" in dialog.attempt_view.toPlainText()
                assert "node:body" in dialog.attempt_view.toHtml()
                capture(dialog, preview, "attempts")
                dialog.attempt_view.anchorClicked.emit(QtCore.QUrl("node:body"))
                assert dialog.tabs.currentIndex() == 0
            else:
                assert dialog.focus_name == "result"
                assert len(dialog.nodes) == 3 and len(dialog.paths) == 2
                assert "stock" in dialog.detail.toPlainText() and "tool" in dialog.detail.toPlainText()
                dialog.detail.anchorClicked.emit(QtCore.QUrl("node:tool"))
                assert dialog.focus_name == "tool" and "radius" in dialog.detail.toPlainText()
                from PySide6.QtGui import QMouseEvent
                target = dialog.view.viewport()
                point = dialog.view.mapFromScene(dialog.nodes["result"].sceneBoundingRect().center())
                assert target.rect().contains(point)
                for kind, buttons in ((QtCore.QEvent.MouseButtonPress, QtCore.Qt.LeftButton),
                                      (QtCore.QEvent.MouseButtonRelease, QtCore.Qt.NoButton)):
                    event = QMouseEvent(kind, QtCore.QPointF(point), QtCore.QPointF(target.mapToGlobal(point)),
                                        QtCore.Qt.LeftButton, buttons, QtCore.Qt.NoModifier)
                    W.QApplication.sendEvent(target, event)
                assert dialog.focus_name == "result"
                dialog.choose.setCurrentText("stock")
                assert "height" in dialog.detail.toPlainText() and "result" in dialog.detail.toPlainText()
                dialog.zoom(.8)
                dialog.fit()
                capture(dialog, preview, "graph")
            done.append(True)
        except Exception as exc:
            errors.append(exc)
        finally:
            if dialog:
                dialog.reject()

    panel.btn_activity.trigger()
    W.QApplication.processEvents()
    assert panel.btn_process.isVisible() and panel.btn_process.isEnabled()
    QtCore.QTimer.singleShot(150, inspect)
    panel.btn_process.click()
    panel.btn_back.click()
    panel.pages.setCurrentIndex(0)
    if errors:
        raise errors[0]
    assert done and before == (doc.UndoCount, obj.Shape.hashCode(), obj.CadAgentPlan, panel._session.message_count())
    print("PASS read-only dependency graph, select and inspect " + ("attempts" if attempts else "drivers"), flush=True)
