"""Direct modeling in the isolated workbench. Only the model replies are scripted."""
from __future__ import annotations

import json
import math
import re
import time
from unittest.mock import patch


def verify_direct_ui(panel, send, preview):
    import FreeCAD as App
    import FreeCADGui as Gui
    import Part
    from FreeCAD import Vector
    from PySide6.QtWidgets import QApplication, QMessageBox

    from core.snapshot import snapshot_count
    from ui import panel as panel_module
    from verify_panel_ui import capture

    def new_session():
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            panel._on_new_session()
        assert panel._session.user_turn_count() == 0 and not panel.precise_mode.isChecked()

    request = "帮我设计一个小物件"
    source = ("stock = Part.makeBox(48, 26, 16)\n"
              "tool = Part.makeCylinder(4, 20, FreeCAD.Vector(13, 10, -2))\n"
              "final, = stock.cut(tool).Solids\n"
              "cq_show(final, 'Result')")

    def native(payload):
        tool, = payload["tools"]
        assert tool["function"]["name"] == "execute_code"
        assert "intent" not in tool["function"]["parameters"]["properties"]
        return "execute_code", {"code": source}

    def react(code):
        return '<tool name="execute_code">' + json.dumps({"code": code}) + '</tool>'

    def repair(payload):
        assert not payload.get("tools")
        assert "ERROR:" in payload["messages"][-1]["content"]
        return react(source)

    def check_shape(doc):
        obj, = doc.Objects
        shape = obj.Shape
        shape.check(True)
        assert obj.ViewObject.Visibility and shape.isValid() and len(shape.Solids) == 1
        assert math.isclose(shape.Volume, (48 * 26 - math.pi * 4**2) * 16, abs_tol=1e-6)
        axis = Part.makeLine(Vector(13, 10, -1), Vector(13, 10, 17))
        assert not shape.common(axis).Edges
        line = Part.makeLine(Vector(-1, 10, 8), Vector(49, 10, 8))
        assert sorted(round(v.Point.x, 6) for v in shape.common(line).Vertexes) == [0, 9, 17, 48]
        assert snapshot_count() == 1 and len(panel._session.code_history) == 1
        assert panel.btn_undo.isEnabled()

    prior = App.ActiveDocument
    doc = App.newDocument("DirectCreation")
    try:
        new_session()
        send(request, [native], planned=True)
        assert panel._loop.budget.calls == 1 and panel._loop.budget.extractions == 0
        check_shape(doc)
        chat = panel.chat_display.toPlainText()
        summary = panel._session.get_last_assistant_text()
        assert chat.count(request) == 1 and "初稿" in summary and chat.count(summary) == 1, chat
        assert re.search(r"48\s*×\s*26\s*×\s*16\s*mm", summary), summary
        assert not panel._session.design_reports
        assert not panel.result_badge.isVisible() and "已更新文档中的几何形体" not in chat
        assert not any(word in chat for word in ("方案假设", "逐项核对", "预检", "已核验", "execute_code")), chat
        # Let the FreeCAD camera animation finish without calling view or fit commands.
        view = Gui.activeDocument().activeView()
        for _ in range(20):
            QApplication.processEvents()
            time.sleep(.025)
        direction = view.getViewDirection()
        assert all(abs(c) > .1 for c in (direction.x, direction.y, direction.z)), direction
        w, h = view.getSize()
        vertices, _ = doc.Objects[0].Shape.tessellate(.04)
        pixels = [view.getPointOnScreen(v) for v in vertices]
        assert all(0 <= x < w and 0 <= y < h for x, y in pixels)
        assert max(x for x, _ in pixels) - min(x for x, _ in pixels) > .1 * w
        capture(panel, preview, "direct-chat")
        if preview:
            path = preview.with_name(preview.stem + "-direct-solid.png")
            assert not path.exists()
            view.saveImage(str(path), 900, 680, "Current")
        print("PASS direct creation, one request, volume, bore, automatic view and undo", flush=True)

        new_session()
        App.closeDocument(doc.Name)
        doc = App.newDocument("DirectRetry")
        real_dispatch = panel_module.dispatch_panel_tool
        attempts = []

        def observe(loop, name, args):
            result = real_dispatch(loop, name, args)
            attempts.append((name, result.startswith("ERROR:"), len(doc.Objects), snapshot_count()))
            return result

        bad = react("cq_show(Part.makeBox(9, 8, 7), 'Temporary')\nraise ValueError('discard trial')")
        with patch.object(panel_module, "dispatch_panel_tool", observe):
            send(request, [bad, repair], planned=True)
        assert attempts == [("execute_code", True, 0, 0), ("execute_code", False, 1, 1)], attempts
        assert panel._loop.mode == "react" and panel._loop.budget.calls == 2
        check_shape(doc)
        assert "已更新文档中的几何形体" in panel.chat_display.toPlainText()
        capture(panel, preview, "direct-retry")
        print("PASS direct ReAct retry, failed trial rolled back before second call, one result", flush=True)

        # A tall off-center solid clips if fitAll runs while the camera still
        # looks down Z. Do not call fitAll manually before checking projection.
        new_session()
        App.closeDocument(doc.Name)
        doc = App.newDocument("TallDraft")
        send(request, [("execute_code", dict(code="cq_show(Part.makeBox(22, 17, 110))"))], planned=True)
        view = Gui.activeDocument().activeView()
        for _ in range(20):
            QApplication.processEvents()
            time.sleep(.025)
        w, h = view.getSize()
        pixels = [view.getPointOnScreen(v.Point) for v in doc.Objects[0].Shape.Vertexes]
        assert all(0 <= x < w and 0 <= y < h for x, y in pixels), (w, h, pixels)
        assert max(y for _, y in pixels) - min(y for _, y in pixels) > .25 * h
        assert abs(view.getViewDirection().z) < .9
        print("PASS first fit uses final projection for tall geometry", flush=True)
        if prior is None:
            new_session()
            App.closeDocument(doc.Name)
            doc = None
            assert not App.listDocuments()
            states = []

            def observe_empty(loop, name, args):
                result = real_dispatch(loop, name, args)
                states.append((len(App.listDocuments()), snapshot_count()))
                return result

            try:
                with patch.object(panel_module, "dispatch_panel_tool", observe_empty):
                    send(request, [bad, repair], planned=True)
                assert states == [(0, 0), (1, 1)], states
                check_shape(App.ActiveDocument)
                panel.btn_undo.click()
                assert len(App.listDocuments()) == 1 and not App.ActiveDocument.Objects
                assert not snapshot_count() and not panel._session.code_history
                print("PASS welcome page trial discarded and first draft undone to an empty document", flush=True)
            finally:
                doc = App.ActiveDocument
    finally:
        if doc is not None:
            App.closeDocument(doc.Name)
        if prior:
            App.setActiveDocument(prior.Name)
        new_session()
