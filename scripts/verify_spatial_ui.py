"""Offline replies, real CadAgent workbench, Qt, B-rep, transaction and projection."""
from __future__ import annotations

import math
import re
import time


def verify_spatial_ui(panel, send, preview):
    import FreeCAD as App
    import FreeCADGui as Gui
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QImage
    from core.feature_plan import decode
    from core.session import ChatSession
    from core.snapshot import snapshot_count
    from ui.strings import t
    from verify_panel_ui import capture

    def switch_test_session():
        # Only in the fresh profile of verify_workbench. Do not wait for a
        # manual modal when moving between two synthetic chat fixtures.
        from unittest.mock import patch
        from PySide6.QtWidgets import QMessageBox
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            panel._on_new_session()
        assert panel._session.user_turn_count() == 0

    prior = App.ActiveDocument
    doc = App.newDocument("SpatialReview")
    switch_test_session()

    def graph(radius):
        return dict(params={"cutLength": 15, "width": 28}, nodes=[
            dict(id="stock", op="box", origin=[-14, -12, 2], size=["$width", 24, 24]),
            dict(id="channel", op="cylinder", origin=[0, 0, 5], radius=radius, height="$cutLength"),
            dict(id="body", op="cut", left="stock", right="channel")], output="body")

    def create(payload, radius=9):
        parameters = next(x["function"]["parameters"] for x in payload["tools"]
                          if x["function"]["name"] == "apply_features")
        assert parameters["required"] == ["intent", "plan"]
        return "apply_features", dict(intent=dict(
            assumptions=["外形取 28 × 24 × 24 mm，保留 3 mm 底壁。", "采用居中的圆形开口。"],
            solids=1, checks=[
                dict(kind="opening", at=[0, 0, 15], radius=9, axis="+Z", node="channel"),
                dict(kind="filled", at=[0, 0, 3.5], radius=1.4),
                dict(kind="connected", at=[-12, 0, 17], to=[12, 0, 17], radius=1.5),
                dict(kind="bounds", min=[-14, -12, 2], max=[14, 12, 26])]), plan=graph(radius))

    def invalid_witness(payload):
        nonlocal initial_intent
        from copy import deepcopy
        name, args = create(payload)
        initial_intent = deepcopy(args["intent"])
        args["intent"]["checks"][1]["at"][2] = 2
        return name, args

    def brief_retry(payload):
        functions = {t["function"]["name"]: t["function"]["parameters"] for t in payload["tools"]}
        assert "execute_code" not in functions and "verify_geometry" not in functions
        assert set(functions["apply_features"]["properties"]) == {"intent", "repair"}
        message = payload["messages"][-1]["content"]
        base = re.search(r"Draft ([a-f0-9]+) rejected", message)
        assert base and "invalid_intent" in message and "min/max" in message
        assert not doc.Objects
        return "apply_features", {"intent": initial_intent, "repair": {"base": base[1]}}

    def repair(payload, length=21):
        parameters = {x["function"]["name"]: x["function"]["parameters"] for x in payload["tools"]}
        assert "execute_code" not in parameters
        graph = parameters["apply_features"]
        assert set(graph["properties"]) == {"repair"} and graph["required"] == ["repair"]
        message = payload["messages"][-1]["content"]
        base = re.search(r"Draft ([a-f0-9]+) rejected", message)
        assert base and "spatial_mismatch" in message and "channel" in message
        return "apply_features", dict(repair=dict(base=base[1], params={"cutLength": length}))

    def verify(radius, planned):
        obj, = doc.Objects
        plan = decode(obj.CadAgentPlan)
        assert plan["params"] == {"cutLength": 21, "width": 28}
        assert obj.Shape.isValid() and len(obj.Shape.Solids) == 1
        assert math.isclose(obj.Shape.Volume, 28*24*24 - math.pi*radius**2*21, abs_tol=1e-6)
        for x, z, inside in [(0, 4.99, True), (0, 5.01, False), (0, 25.99, False),
                             (radius-.01, 10, False), (radius+.01, 10, True)]:
            assert obj.Shape.isInside(App.Vector(x, 0, z), 1e-7, False) is inside
        assert not panel._session.design_state
        report = panel._session.design_reports[-1]
        assert not report["coverage"]["complete"] and not report["rows"]
        data = report["intent"]
        assert data["stage"] == "document" and len(data["readings"]) == 5
        assert all(r["status"] == "pass" for r in data["readings"])
        assert panel.model_status.text() != "已核验"
        if planned:
            assert t("intent_measured", count=5) in panel.chat_display.toPlainText()
            assert report["host_summary"] and "defer_reply" not in report
        else:
            assert t("intent_hypothesis") in panel.chat_display.toPlainText(), panel.chat_display.toPlainText()
            assert t("read_agent") in panel.chat_display.toPlainText() and "Finished." in panel._reply_notes[-1]
        return data

    try:
        send("新建沿 +Z 开口的实体，底部保留材料，两侧连成一体。", [create], planned=True)
        first = verify(9, True)
        assert len(first["adjustments"]) == 1 and panel._loop.budget.calls == 1
        assert len(panel._session.code_history) == 1
        view = Gui.activeDocument().activeView()
        for _ in range(20):
            QApplication.processEvents()
            time.sleep(.025)
        w, h = view.getSize()
        points = [view.getPointOnScreen(v) for v in doc.Objects[0].Shape.tessellate(.05)[0]]
        assert all(0 <= x < w and 0 <= y < h for x, y in points)
        assert max(p[0] for p in points) - min(p[0] for p in points) > .1 * w
        capture(panel, preview, "intent-chat")
        panel.chat_display.anchorClicked.emit(QUrl("checks:" + str(len(panel._reports)-1)))
        QApplication.processEvents()
        assert panel.pages.currentIndex() == 1 and panel.btn_request.isVisible()
        text = panel.check_display.toPlainText()
        assert all(t(key) in text for key in ("intent_description", "intent_repair", "intent_live",
                                             "intent_path", "intent_connected", "intent_sources")), text
        assert "channel.height" in text and "21 mm" in text and t("design_covered") not in text
        assert panel.check_display.horizontalScrollBar().maximum() == 0
        capture(panel, preview, "intent-checks")
        if preview:
            picture = preview.with_name(preview.stem + "-intent-solid.png")
            assert not picture.exists()
            view.saveImage(str(picture), 900, 680, "Current")
            assert not QImage(str(picture)).isNull()
        print("PASS AI assumptions and document readings separated, local correction, single commit, auto-fit", flush=True)
        panel.pages.setCurrentIndex(0)
        initial = snapshot_count()
        send("新建沿 +Z 开口的实体，两侧连成一体，保留底部。请说明理由。", [lambda p: create(p, 10), repair])
        second = verify(10, False)
        assert not second["adjustments"] and panel._loop.budget.calls == 3
        assert len(panel._session.code_history) == 2 and snapshot_count() == initial+1
        restored = ChatSession.from_dict(panel._session.to_dict())
        panel._restore_chat_display(restored)
        assert panel._reports[-1]["historical"] and panel._reports[-1]["intent"] == second
        assert panel.model_status.text() != "已核验"
        print("PASS spatial failure, restricted repair via SSE, one new undo frame, history stays historical", flush=True)

        switch_test_session()
        App.closeDocument(doc.Name)
        doc = App.newDocument("DeferredChecks")
        initial_intent = None
        send("生成一个沿 +Z 开口的实体，两侧连成一体。", [invalid_witness, brief_retry], planned=True)
        verify(9, True)
        assert panel._loop.budget.calls == 2 and len(panel._session.code_history) == 1
        print("PASS all witnesses checked before build, compact correction, one graph publication", flush=True)

        switch_test_session()
        App.closeDocument(doc.Name)
        doc = App.newDocument("RejectedCandidate")
        previous = snapshot_count()
        send("生成一个沿 +Z 开口的实体。", [lambda p: create(p, 10), lambda p: repair(p, 16),
                                       lambda p: repair(p, 18)], success=False, planned=True)
        assert not doc.Objects and not panel._session.code_history and snapshot_count() == previous
        assert panel._loop.budget.calls == 3 and not panel._loop.drafts.base
        rejected = panel._session.design_reports[-1]
        assert rejected["intent"]["stage"] == "candidate" and rejected["host_summary"]
        assert panel.model_status.text() == "候选方案有偏差", panel.model_status.text()
        chat = panel.chat_display.toPlainText()
        assert chat.count("未发布模型") == 1 and "开口未通过核对" in chat and t("chat_report") in chat, chat
        assert panel.session_combo.currentText().startswith("生成一个沿 +Z 开口")
        cursor = panel.chat_display.document().find(t("chat_report"))
        assert not cursor.isNull()
        last_line = panel.chat_display.cursorRect(cursor).top()
        cursor.setPosition(cursor.selectionStart())
        assert abs(last_line - panel.chat_display.cursorRect(cursor).top()) < 3
        capture(panel, preview, "intent-stopped")
        panel.chat_display.anchorClicked.emit(QUrl("checks:" + str(len(panel._reports)-1)))
        QApplication.processEvents()
        assert panel.pages.currentIndex() == 1 and t("intent_candidate") in panel.check_display.toPlainText()
        assert t("intent_live") not in panel.check_display.toPlainText()
        assert panel.check_display.horizontalScrollBar().maximum() == 0
        capture(panel, preview, "intent-unpublished")
        print("PASS stop after three failed candidates, precise chat reason, no object, snapshot or extra request",
              flush=True)

        switch_test_session()
        panel.pages.setCurrentIndex(0)
        replaced = "新建一个开口朝 +Z 的实体。"

        def replacement(payload):
            assert not any(t["function"]["name"] == "export_step" for t in payload["tools"])
            assert payload["messages"][-1]["content"] == replaced
            return create(payload)

        send("新建一个开口朝 +X 的实体，并导出 STEP。", ["steering", replacement], steer=replaced, planned=True)
        final = verify(9, True)
        assert final["sources"] == ["开口朝 +Z"] and panel._reports[-1]["_request"] == replaced
        assert panel._session.user_turn_count() == 2 and len(panel._session.code_history) == 1
        assert panel._loop.budget.calls == 2 and not panel._loop._missing_outputs()
        print("PASS replacement retained both user turns, revoked prior export and used the new direction", flush=True)

        switch_test_session()
        App.closeDocument(doc.Name)
        doc = App.newDocument("CombinedRepair")

        def unbound(payload):
            name, args = create(payload, 10)
            args["plan"]["params"]["height"] = 24
            return name, args

        def combined(payload):
            message = payload["messages"][-1]["content"]
            assert "unused_parameter" in message and "private preview" in message
            assert '"kind":"opening"' in message and '"path_clearance":0' in message, message
            base = re.search(r"Draft ([a-f0-9]+) rejected", message)
            assert base and not doc.Objects and not panel._session.code_history
            return "apply_features", dict(repair=dict(base=base[1], params={"cutLength": 21}, edits=[
                dict(node="stock", path="size[2]", value="$height")]))

        send("新建沿 +Z 开口的实体。", [unbound, combined], planned=True)
        assert panel._loop.budget.calls == 2 and len(panel._session.code_history) == 1
        obj, = doc.Objects
        assert decode(obj.CadAgentPlan)["nodes"][0]["size"][2] == "$height"
        assert math.isclose(obj.Shape.Volume, 28*24*24 - math.pi*100*21, abs_tol=1e-6)
        assert not panel._loop.intent.adjustments and panel._loop.intent.fresh()
        print("PASS two independent faults delivered together over SSE, one combined patch, one committed shape",
              flush=True)

        switch_test_session()
        App.closeDocument(doc.Name)
        doc = App.newDocument("RetainProgress")
        tickets = []

        def multiple_faults(payload):
            name, args = create(payload, 10)
            args["intent"]["checks"][3]["max"][2] = 27
            args["intent"]["assumptions"][0] = "外形取 28 × 24 × 25 mm，保留 3 mm 底壁。"
            return name, args

        def trial(payload, recover=False):
            message = payload["messages"][-1]["content"]
            ticket = re.search(r"Draft ([a-f0-9]+) rejected", message)
            assert ticket and "spatial_mismatch" in message
            tickets.append(ticket[1])
            if recover:
                assert tickets[0] == tickets[1] and "Discarded trial" in message
                assert "Retained draft passed spatial indices" in payload["messages"][0]["content"]
            return "apply_features", dict(repair=dict(base=ticket[1],
                params={"cutLength": 22} if recover else {"width": 27},
                edits=[dict(node="stock", path="size[2]", value=25 if recover else 9)]))

        send("新建一个有 +Z 开口的实体，两侧连成一体。",
             [multiple_faults, trial, lambda p: trial(p, True)], planned=True)
        obj, = doc.Objects
        assert panel._loop.budget.calls == 3 and len(panel._session.code_history) == 1
        assert decode(obj.CadAgentPlan)["params"]["width"] == 28
        assert math.isclose(obj.Shape.Volume, 28*24*25 - math.pi*100*22, abs_tol=1e-6)
        assert panel._loop.intent.fresh() and not panel._loop.drafts.base
        print("PASS regressed trial discarded, same draft ticket used for recovery, one checked output", flush=True)
    finally:
        panel.pages.setCurrentIndex(0)
        App.closeDocument(doc.Name)
        if prior:
            App.setActiveDocument(prior.Name)
        switch_test_session()
