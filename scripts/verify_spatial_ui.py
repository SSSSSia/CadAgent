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
        fields = graph["properties"]["repair"]["properties"]
        assert set(fields) == {"base", "params", "edits"}
        assert list(fields["params"]["properties"]) == ["cutLength"]
        literal = fields["edits"]["items"]["properties"]
        assert literal["node"]["enum"] == ["channel"] and "height" not in literal["path"]["enum"]
        assert literal["value"]["type"] == "number"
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
        from verify_open_design import verify_conflict_ui
        assert panel.chat_display.document().isEmpty() and panel.welcome.isVisible()
        assert not panel.banner.isVisible() and not panel.result_badge.isVisible()
        assert panel.precise_mode.isChecked()
        assert panel.new_chat.isEnabled() and panel.text_input.placeholderText() == t("panel_precise_input")
        capture(panel, preview, "welcome")
        for through in (False, True):
            verify_conflict_ui(panel, send, preview, doc, through=through)
            switch_test_session()
            App.closeDocument(doc.Name)
            doc = App.newDocument("SpatialReview")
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
        doc = App.newDocument("ExteriorAccess")
        vent = dict(nodes=[
            dict(id="base", op="box", origin=[-10, 0, 2], size=[40, 40, 40]),
            dict(id="inner", op="cylinder", origin=[10, 20, 7], radius=13, height=30),
            dict(id="cavity", op="cut", left="base", right="inner"),
            dict(id="side", op="cylinder", origin=[9, 20, 28], axis="-X", radius=3, height=25),
            dict(id="out", op="cut", left="cavity", right="side")], output="out")
        access = dict(kind="open_void", at="@inner")

        def extra_condition(payload):
            return "apply_features", dict(plan=vent, intent=dict(solids=1, assumptions=[], checks=[
                access, dict(kind="opening", at="@inner", axis="-X")]))

        def keep_access(payload):
            message = payload["messages"][-1]["content"]
            ticket = re.search(r"Draft ([a-f0-9]+) rejected", message)
            assert ticket and "planned material" in message and "No geometry measured" in message, message
            assert not doc.Objects and not panel._session.code_history
            return "apply_features", dict(repair=dict(base=ticket[1]),
                                          intent=dict(solids=1, assumptions=[], checks=[access]))

        send("创建单一实体，内腔与外界连通。", [extra_condition, keep_access], planned=True)
        obj, = doc.Objects
        assert decode(obj.CadAgentPlan) == vent and len(panel._session.code_history) == 1
        assert panel._loop.budget.calls == 2 and panel._loop.intent.fresh() and not panel._loop.intent.adjustments
        reading = panel._loop.intent.readings[1]
        assert reading["spec"]["kind"] == "open_void" and reading["status"] == "pass"
        assert reading["measured"]["sealed"] is False and len(obj.Shape.Solids) == 1
        for z, inside in ((22, True), (28, False)):
            assert obj.Shape.isInside(App.Vector(-9, 20, z), 1e-7, False) is inside
        print("PASS exterior access, preflight rejects extra straight path, graph preserved, one commit", flush=True)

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
        assert panel.model_status.text() == t("panel_unpublished"), panel.model_status.text()
        assert panel.btn_details.isVisible() and panel.pages.count() == 2
        panel.btn_details.click()
        assert panel.steps_display.isVisible() and not panel.btn_details.isVisible()
        panel.btn_back.click()
        assert panel.chat_display.isVisible() and panel.btn_details.isVisible()
        chat = panel.chat_display.toPlainText()
        assert chat.count("未发布模型") == 1 and "开口未通过核对" in chat and t("chat_report") in chat, chat
        assert panel.session_combo.currentText().startswith("生成一个沿 +Z 开口")
        cursor = panel.chat_display.document().find(t("chat_report"))
        assert not cursor.isNull()
        last_line = panel.chat_display.cursorRect(cursor).top()
        cursor.setPosition(cursor.selectionStart())
        assert abs(last_line - panel.chat_display.cursorRect(cursor).top()) < 3
        assert "试改" in chat and "未采用" in chat and chat.count("复测") == 2
        assert chat.index("6 mm 材料阻挡") < chat.index("5 mm 材料阻挡") < chat.index("3 mm 材料阻挡")
        assert panel.result_badge.isVisible() and panel.result_badge.text() == t("panel_unpublished")
        assert t("panel_revise") in chat and "revise:0" in panel.chat_display.toHtml()
        assert not panel.chat_display.horizontalScrollBar().maximum()
        capture(panel, preview, "intent-stopped")
        unchanged = panel._session.message_count()
        panel.text_input.setPlainText("保留这份草稿")
        panel.chat_display.anchorClicked.emit(QUrl("revise:0"))
        assert panel.text_input.toPlainText() == "保留这份草稿" and panel.draft_hint.isVisible()
        panel.text_input.clear()
        panel.chat_display.anchorClicked.emit(QUrl("revise:0"))
        assert panel.text_input.toPlainText() == "生成一个沿 +Z 开口的实体。"
        assert panel.text_input.textCursor().atEnd() and not panel.draft_hint.isVisible()
        assert not panel._turn_active and not doc.Objects and panel._session.message_count() == unchanged
        assert panel._loop.budget.calls == 3 and snapshot_count() == previous
        capture(panel, preview, "edit-request")
        panel.text_input.clear()
        panel.chat_display.anchorClicked.emit(QUrl("checks:" + str(len(panel._reports)-1)))
        QApplication.processEvents()
        assert panel.pages.currentIndex() == 1 and t("intent_candidate") in panel.check_display.toPlainText()
        assert t("intent_live") not in panel.check_display.toPlainText()
        assert panel.check_display.horizontalScrollBar().maximum() == 0
        assert t("intent_material_span") in panel.check_display.toPlainText()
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
            assert '"material_span"' in message, message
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

        switch_test_session()
        App.closeDocument(doc.Name)
        doc = App.newDocument("FixedPointRepair")
        _verify_anchor_ui(panel, send, doc)

        switch_test_session()
        App.closeDocument(doc.Name)
        doc = App.newDocument("ReferencePoints")
        # Keep coverage of the model-backed path when the declared input
        # also qualifies for a fully local build.
        from unittest.mock import patch
        with patch("agent.contract_plan.prepare_creation", return_value=None):
            _verify_reference_ui(panel, send, doc)

        from verify_cut_sections import verify_section_contract, verify_section_ui
        for textual in (False, True):
            switch_test_session()
            App.closeDocument(doc.Name)
            doc = App.newDocument("Sections")
            doc = verify_section_ui(panel, send, preview, doc, textual=textual)

        switch_test_session()
        App.closeDocument(doc.Name)
        doc = App.newDocument("SectionContract")
        verify_section_contract(panel, send, preview, doc)

        switch_test_session()
        App.closeDocument(doc.Name)
        doc = App.newDocument("PairedPlacement")
        _verify_placement_ui(panel, send, preview, doc)

        switch_test_session()
        App.closeDocument(doc.Name)
        doc = App.newDocument("SeparateBudgets")
        _verify_recovery_ui(panel, send, doc)

        switch_test_session()
        App.closeDocument(doc.Name)
        doc = App.newDocument("FunctionalClearance")
        _verify_clearance_ui(panel, send, preview, doc)

        switch_test_session()
        App.closeDocument(doc.Name)
        doc = App.newDocument("LinkedGeometry")
        _verify_linked_ui(panel, send, preview, doc)
        switch_test_session()
        App.closeDocument(doc.Name)
        doc = App.newDocument("DeclaredConstruction")
        _verify_contract_ui(panel, send, preview, doc)
        switch_test_session()
        App.closeDocument(doc.Name)
        doc = App.newDocument("SignedEndCondition")
        _verify_termination_ui(panel, send, preview, doc)
        switch_test_session()
        App.closeDocument(doc.Name)
        doc = App.newDocument("ScopedInputs")
        _verify_numbered_ui(panel, send, doc)
        switch_test_session()
        App.closeDocument(doc.Name)
        doc = App.newDocument("OpenDesign")
        from verify_open_design import verify_open_ui, verify_react_ui
        verify_open_ui(panel, send, preview, doc)
        switch_test_session()
        App.closeDocument(doc.Name)
        doc = App.newDocument("AlternateConstruction")
        from verify_open_design import verify_replan_ui
        verify_replan_ui(panel, send, doc)
        switch_test_session()
        App.closeDocument(doc.Name)
        doc = App.newDocument("TextModel")
        verify_react_ui(panel, send, preview, doc)
        switch_test_session()
        App.closeDocument(doc.Name)
        doc = App.newDocument("ReviewedEdit")
        from verify_review_ui import verify_review_ui
        try:
            verify_review_ui(panel, doc, preview)
        finally:
            doc = App.ActiveDocument
    finally:
        panel.pages.setCurrentIndex(0)
        App.closeDocument(doc.Name)
        if prior:
            App.setActiveDocument(prior.Name)
        switch_test_session()


def _verify_anchor_ui(panel, send, doc):
    """A conflicting brief must not hide a misplaced operation on the same retry."""
    import FreeCAD as App
    import Part
    from core.feature_plan import decode
    from core.snapshot import snapshot_count

    before = snapshot_count()

    def conflict(payload):
        schema = next(f["function"]["parameters"] for f in payload["tools"]
                      if f["function"]["name"] == "apply_features")
        assert "checks" not in schema["properties"]["intent"]["required"]
        return "apply_features", dict(intent=dict(assumptions=[], solids=1, checks=[
            dict(kind="opening", at=[0, 0, 0], axis="-Y"),
            dict(kind="sealed_void", at=[0, 0, 0])]), plan=dict(output="final", nodes=[
                dict(id="source", op="box", size=[24, 30, 18], anchor="center"),
                dict(id="tool", op="box", size=[8, 25, 8], origin=[7, -5.5, 0], anchor="center"),
                dict(id="final", op="cut", left="source", right="tool")]))

    def fix(payload):
        message = payload["messages"][-1]["content"]
        base = re.search(r"Draft ([a-f0-9]+) rejected", message)
        assert base and "invalid_intent" in message and "plan prediction" in message
        assert not doc.Objects and snapshot_count() == before
        schema = next(f["function"]["parameters"] for f in payload["tools"]
                      if f["function"]["name"] == "apply_features")
        assert {"intent", "repair"} <= set(schema["properties"])
        assert "edits" in schema["properties"]["repair"]["properties"]
        return "apply_features", dict(intent=dict(assumptions=["开口截面取 8 × 8 mm。"], solids=1),
                                      repair=dict(base=base[1], edits=[dict(node="tool", path="origin",
                                          value=["@source.center.X", -5.5, "@source.center.Z"])]))

    send("创建从 (0,0,0) 朝 -Y 开口的实体", [conflict, fix], planned=True)
    obj, = doc.Objects
    assert panel._loop.budget.calls == 2 and panel._loop.intent.fresh() and not panel._loop.drafts.base
    assert snapshot_count() == before + 1 and len(panel._session.code_history) == 1
    assert panel._loop.intent.brief.data["checks"] == [dict(kind="opening", at=[0, 0, 0], axis="-Y")]
    assert decode(obj.CadAgentPlan)["nodes"][1]["origin"][0] == "@source.center.X"
    reference = Part.makeBox(24, 30, 18, App.Vector(-12, -15, -9)).cut(
        Part.makeBox(8, 23, 8, App.Vector(-4, -16, -4)))
    assert obj.Shape.isValid() and len(obj.Shape.Solids) == 1
    assert math.isclose(obj.Shape.Volume, 24*30*18 - 8*22*8, abs_tol=1e-6)
    for excess in (reference.cut(obj.Shape), obj.Shape.cut(reference)):
        assert not excess.isNull() and excess.isValid() and not excess.Solids and abs(excess.Volume) < 1e-6
    print("PASS joint graph and brief repair via SSE, fixed world coordinate and two material differences", flush=True)


def _verify_reference_ui(panel, send, doc):
    from ui.strings import t

    def graph(payload):
        tool = next(f["function"] for f in payload["tools"] if f["function"]["name"] == "apply_features")
        brief = tool["parameters"]["properties"]["intent"]
        assert set(brief["properties"]) == set(brief["required"]) == {"solids", "assumptions"}
        return "apply_features", dict(intent=dict(solids=1, assumptions=[]),
            plan=dict(nodes=[dict(op="box", id="raw", origin=[3, -12, 9], size=[40, 28, 24]),
                             dict(op="box", id="tool", origin=[7, -4, 12], size=[9, 13, 18]),
                             dict(op="cut", id="end", left="raw", right="tool")], output="end"))

    send("创建长方体，最小角点 (3,-12,9)，沿 XYZ 正方向的尺寸为40×28×24 mm。"
         "从中减去最小角点为 (7,-4,12)、尺寸9×13×18 mm 的长方体，形成封闭空腔。",
         [graph], planned=True)
    obj, = doc.Objects
    assert obj.Shape.isValid() and math.isclose(obj.Shape.Volume, 40*28*24-9*13*18, abs_tol=1e-6)
    intent = panel._loop.intent
    assert intent.using_reference and intent.fresh() and panel._loop.budget.calls == 1
    assert intent.brief.data["checks"] == [dict(kind="sealed_void", at=[11.5, 2.5, 21])]
    assert panel._reports[-1]["rows"][0]["status"] == "pass"
    assert t("intent_reference_points") in panel.check_display.toPlainText()
    print("PASS host supplied coordinates from the reference, measured complete material and independent cavity", flush=True)


def _verify_placement_ui(panel, send, preview, doc):
    from PySide6.QtWidgets import QApplication
    from agent.feature_model import editor_state
    from core.snapshot import snapshot_count
    from ui.process_dialog import ProcessDialog
    from verify_placements import linked_plan, check_linked

    initial = snapshot_count()
    original = linked_plan()
    original["nodes"][4]["size"][2] = "$reach"
    original["params"]["reach"] = 5

    def bad(payload):
        schema = next(f["function"]["parameters"] for f in payload["tools"]
                      if f["function"]["name"] == "apply_features")
        variants = schema["properties"]["plan"]["properties"]["nodes"]["items"]["anyOf"]
        attach, = [v["properties"] for v in variants if "attach" in v["properties"]["op"]["enum"]]
        assert "source" in attach and "mate" in attach["align"]["enum"]
        from copy import deepcopy
        graph = deepcopy(original)
        graph["params"]["lift"] = 40
        return "apply_features", dict(plan=graph, intent=dict(solids=1,
            assumptions=["附加区域与侧面配合。"], checks=[dict(kind="opening", axis="+Z"),
            dict(kind="filled", at="@block.min.Z")]))

    def fix(payload):
        message = payload["messages"][-1]["content"]
        base = re.search(r"Draft ([a-f0-9]+) rejected", message)
        assert base and "placement_mismatch" in message
        assert not doc.Objects and snapshot_count() == initial
        return "apply_features", dict(repair=dict(base=base[1], params=dict(lift=1)))

    send("新建沿 +Z 开口的实体，侧面增加一块凸起。", [bad, fix], planned=True)
    obj, = doc.Objects
    check_linked(obj.Shape)
    assert panel._loop.intent.fresh() and panel._loop.budget.calls == 2
    assert len(panel._session.code_history) == 1 and snapshot_count() == initial + 1
    state = editor_state(doc)
    assert state["plan"] == original
    process = ProcessDialog(panel, state, panel._journal)
    try:
        process.show()
        QApplication.processEvents()
        process.select("joint")
        process.fit()
        description = process.detail.toPlainText()
        assert all(s in description for s in ("平面配合", "源参照", "目标参照", "法向 -Z", "法向 X"))
        assert not process.detail.horizontalScrollBar().maximum()
        if preview:
            path = preview.with_name(preview.stem + "-placements.png")
            assert not path.exists() and process.grab().save(str(path), "PNG")
    finally:
        process.close()
        process.deleteLater()
    print("PASS paired placement rejected before publication and recovered over SSE with one commit", flush=True)
    send("只将沿 +X 方向的外伸长度从 5 mm 改为 9 mm，其余保持不变。", [], measured=True, local_edit=True)
    obj, = doc.Objects
    check_linked(obj.Shape, reach=9)
    assert editor_state(doc)["plan"]["params"]["reach"] == 9
    assert snapshot_count() == initial + 2 and len(panel._session.code_history) == 2
    assert "双向材料差" in panel.check_display.toPlainText()
    print("PASS local extension edited a rotated attachment with no model calls, section and cut retained", flush=True)


def _verify_recovery_ui(panel, send, doc):
    """Replay error categories from a text run. Responses are scripted."""
    from core.snapshot import snapshot_count
    from verify_functional import guarded_plan, guard_intent, check_guarded

    initial = snapshot_count()

    def verify(payload, error):
        message = payload["messages"][-1]["content"]
        base = re.search(r"Draft ([a-f0-9]+) rejected", message)
        assert base and error in message, message
        assert not doc.Objects and snapshot_count() == initial
        return base[1]

    def missed(payload, x=40):
        plan = guarded_plan()
        plan["nodes"][1]["origin"][0] = x
        return "apply_features", dict(plan=plan, intent=guard_intent())

    def invalid_patch(payload):
        base = verify(payload, "empty_cut")
        return "apply_features", dict(repair=dict(base=base, edits=[dict(
            node="missing", path="origin[0]", value=7)]), intent=guard_intent())

    def missed_again(payload):
        verify(payload, "invalid_repair")
        return missed(payload, 45)

    def missing_point(payload):
        verify(payload, "empty_cut")
        probes = guard_intent()
        probes["checks"][0]["at"] = "@missing"
        return "apply_features", dict(plan=guarded_plan(), intent=probes)

    def restore(payload):
        base = verify(payload, "invalid_intent")
        return "apply_features", dict(repair=dict(base=base), intent=guard_intent())

    send("创建沿 +Z 开口的实体，底部保留材料。", [missed, invalid_patch, missed_again, missing_point, restore],
         planned=True)
    obj, = doc.Objects
    check_guarded(obj.Shape)
    review = panel._loop.intent
    assert review.fresh() and review.failures == 1 and review.preflight_failures == 2
    assert panel._loop.budget.calls == 5 and len(panel._session.code_history) == 1
    assert snapshot_count() == initial + 1
    print("PASS separate graph and witness budgets recovered on request five with one undo frame", flush=True)


def _verify_clearance_ui(panel, send, preview, doc):
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QUrl
    from agent.feature_model import editor_state
    from core.snapshot import snapshot_count
    from ui.process_dialog import ProcessDialog
    from ui.strings import t
    from verify_functional import guarded_plan, guard_intent, check_guarded
    from verify_panel_ui import capture

    start = snapshot_count()

    def refill(payload):
        params = next(f["function"]["parameters"] for f in payload["tools"]
                      if f["function"]["name"] == "apply_features")
        variants = params["properties"]["plan"]["properties"]["nodes"]["items"]["anyOf"]
        cut, = (v["properties"] for v in variants if "cut" in v["properties"]["op"]["enum"])
        assert cut["keep_clear"]["type"] == "boolean"
        return "apply_features", dict(plan=guarded_plan(17), intent=guard_intent())

    def correct(payload):
        message = payload["messages"][-1]["content"]
        base = re.search(r"Draft ([a-f0-9]+) rejected", message)
        assert base and "clearance_refilled" in message and "112 mm3" in message, message
        assert not doc.Objects and snapshot_count() == start
        return "apply_features", dict(repair=dict(base=base[1], params=dict(x=21)))

    send("新建沿 +Z 开口的实体，保留底部，侧面凸起不能回填切除空间。", [refill, correct], planned=True)
    obj, = doc.Objects
    check_guarded(obj.Shape)
    assert panel._loop.intent.fresh() and panel._loop.budget.calls == 2
    assert len(panel._session.code_history) == 1 and snapshot_count() == start + 1
    panel.chat_display.anchorClicked.emit(QUrl("checks:" + str(len(panel._reports)-1)))
    QApplication.processEvents()
    page = panel.check_display
    text = page.toPlainText()
    assert all(s in text for s in ("2016 mm³", "回填 0 mm³", "4 mm", t("intent_clear_path"),
                                  t("intent_backed"), t("intent_rear"))), text
    assert not page.horizontalScrollBar().maximum() and t("design_covered") not in text
    page.verticalScrollBar().setValue(0)
    capture(panel, preview, "clearance")
    panel.pages.setCurrentIndex(0)
    process = ProcessDialog(panel, editor_state(doc), panel._journal)
    try:
        process.show()
        QApplication.processEvents()
        process.select("pocket")
        assert "保留切除空间" in process.detail.toPlainText()
    finally:
        process.close()
        process.deleteLater()
    print("PASS retained cut recovered from 112 mm3 refill with live rear and segment measurements", flush=True)


def _verify_numbered_ui(panel, send, doc):
    import json
    import Part
    from FreeCAD import Vector
    from core.snapshot import snapshot_count
    from agent.feature_model import _confirm_geometry
    from core.feature_plan import decode

    start = snapshot_count()

    def initial(payload):
        return "apply_features", dict(
            intent=dict(assumptions=["主切口和辅助切口的截面由方案确定。"], solids=1),
            plan=dict(params={"reach": 22}, output="end", nodes=[
                dict(id="stock", op="box", size=[20]*3, origin=[-10]*3),
                dict(id="a", op="box", size=[6, 6, "$reach"], origin=[-3, -3, -11]),
                dict(id="step", op="cut", left="stock", right="a"),
                dict(id="b", op="box", size=[2, 4, 6], origin=[6, -2, -11]),
                dict(id="end", op="cut", left="step", right="b")]))

    def invalid(payload):
        message = payload["messages"][-1]["content"]
        assert "prior_material_mm" in message and '"earlier":true' in message
        base = re.search(r"Draft ([a-f0-9]+) rejected", message)
        assert base and not doc.Objects and snapshot_count() == start
        return "apply_features", dict(repair=dict(base=base[1], edits=[dict(node="bad", path="size", value=2)]))

    def recover(payload):
        schema = next(t["function"]["parameters"]["properties"]["repair"] for t in payload["tools"]
                      if t["function"]["name"] == "apply_features")
        assert set(schema["properties"]) == {"base", "values"}
        message = payload["messages"][-1]["content"]
        assert "invalid_repair" in message and "repair.values" in message
        fields = json.loads(message[message.index('[{"node"'):])
        assert {f["node"] for f in fields} == {"a"} and not doc.Objects and snapshot_count() == start
        slot, = [f["slot"] for f in fields if f["driver"] == "reach"]
        ticket, = schema["properties"]["base"]["enum"]
        return "apply_features", dict(repair=dict(base=ticket, values={slot: 18}))

    send("新建一个中空实体，从原点沿-Z开口，反向有底，另有偏置切口。", [initial, invalid, recover], planned=True)
    obj, = doc.Objects
    assert panel._loop.intent.fresh() and panel._loop.budget.calls == 3
    assert len(panel._session.code_history) == 1 and snapshot_count() == start + 1
    assert decode(obj.CadAgentPlan)["params"] == {"reach": 18}
    stock = Part.makeBox(20, 20, 20, Vector(-10, -10, -10))
    desired = stock.cut(Part.makeBox(6, 6, 18, Vector(-3, -3, -11)))
    _confirm_geometry(obj.Shape, desired.cut(Part.makeBox(2, 4, 6, Vector(6, -2, -11))))
    print("PASS upstream wall, numbered fallback, unrelated cut retained and one undo", flush=True)


def _verify_termination_ui(panel, send, preview, doc):
    import Part
    from FreeCAD import Vector
    from PySide6.QtWidgets import QApplication
    from agent.feature_model import _confirm_geometry
    from core.feature_plan import decode
    from core.snapshot import snapshot_count
    from ui.strings import t
    from verify_panel_ui import capture

    def short_tool(payload):
        return "apply_features", dict(
            intent=dict(assumptions=["截面为偏置矩形。"], solids=1),
            plan=dict(params={"length": 16}, output="result", nodes=[
                dict(id="stock", op="box", origin=[2, -8, -7], size=[40, 23, 19]),
                dict(id="relief", op="box", size=["$length", 9, 7], origin=[8, -4, -5]),
                dict(id="result", op="cut", left="stock", right="relief")]))

    start = snapshot_count()
    send("新建一个中空实体，从 (14,1,-2) 沿 -X 开口，反向有底。", [short_tool], planned=True)
    obj, = doc.Objects
    assert panel._loop.budget.calls == 1 and panel._loop.intent.fresh()
    assert len(panel._session.code_history) == 1 and snapshot_count() == start + 1
    assert len(panel._loop.intent.adjustments) == 2
    plan = decode(obj.CadAgentPlan)
    assert plan["params"]["length"] == 22 and plan["nodes"][1]["origin"] == [2, -4, -5]
    desired = Part.makeBox(40, 23, 19, Vector(2, -8, -7)).cut(Part.makeBox(22, 9, 7, Vector(2, -4, -5)))
    _confirm_geometry(obj.Shape, desired)
    panel.pages.setCurrentIndex(1)
    QApplication.processEvents()
    page = panel.check_display
    assert all(s in page.toPlainText() for s in ("relief.size[0]", "relief.origin[0]", t("intent_repair")))
    assert t("intent_lateral") in page.toPlainText()
    sides = panel._loop.intent.readings[1]["measured"]["lateral_material"]
    assert all(abs(sides[d]-n) < 1e-6 for d, n in (("+Y", 10), ("-Y", 4), ("+Z", 10), ("-Z", 2)))
    assert not page.horizontalScrollBar().maximum()
    capture(panel, preview, "termination")
    print("PASS signed end condition from actual profile, two inputs, one simulated response and undo", flush=True)


def _verify_contract_ui(panel, send, preview, doc):
    import Part
    import FreeCADGui as Gui
    from FreeCAD import Vector
    from PySide6.QtWidgets import QApplication
    from agent.feature_model import _confirm_geometry, editor_state
    from verify_panel_ui import capture

    panel.pages.setCurrentIndex(0)
    text = ("单位毫米。新建方块，最小角点(-8,9,4)，按 ZYX 的尺寸为 22×18×30。"
            "在 -Y 端面中心增加矩形凸台，沿 X 宽 8、沿 -Y 伸出 5、沿 Z 高 6，两者连成一体。")
    send(text, [], measured=True, local_edit=True)
    assert panel._loop.local_creation and not panel._loop.intent
    obj, = doc.Objects
    assert len(panel._session.code_history) == 1 and obj.Visibility
    initial = editor_state(doc)
    first = obj.Shape.copy()
    stock = Part.makeBox(30, 18, 22, Vector(-8, 9, 4))
    _confirm_geometry(first, stock.fuse(Part.makeBox(8, 5, 6, Vector(3, 4, 12))))
    for _ in range(15):
        QApplication.processEvents()
        time.sleep(.02)
    view = Gui.activeDocument().activeView()
    w, h = view.getSize()
    points = [view.getPointOnScreen(v) for v in first.tessellate(.03)[0]]
    assert all(0 <= x < w and 0 <= y < h for x, y in points)
    assert max(x for x, _ in points) - min(x for x, _ in points) > .1*w
    capture(panel, preview, "contract")
    # A new length can collide with an unrelated cross-section dimension.
    for previous, reach in ((5, 6), (6, 3)):
        send(f"只把沿 -Y 的伸出长度从 {previous} mm 改为 {reach} mm，其他保持不变。",
             [], measured=True, local_edit=True)
        obj, = doc.Objects
        current = editor_state(doc)
        assert current["identity"] == initial["identity"] and not panel._loop.local_creation
        assert current["plan"]["nodes"] == initial["plan"]["nodes"]
        _confirm_geometry(obj.Shape, stock.fuse(Part.makeBox(8, reach, 6, Vector(3, 9-reach, 12))))
        assert abs(obj.Shape.Volume - first.Volume - 48*(reach-5)) < 1e-6
    assert len(panel._session.code_history) == 3
    panel.pages.setCurrentIndex(1)
    assert not panel.check_display.horizontalScrollBar().maximum()
    capture(panel, preview, "contract-revision")
    print("PASS local contract, fitting, two signed revisions, unchanged body, zero model calls", flush=True)
    from verify_inspection_ui import verify_inspection
    verify_inspection(panel, doc, stock, text.replace("伸出 5", "伸出 3"), preview)


def _verify_linked_ui(panel, send, preview, doc):
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QTimer, QUrl
    from agent.feature_model import editor_state
    from core.feature_plan import decode
    from ui.params_dialog import ParamsDialog
    from ui.process_dialog import ProcessDialog
    from ui.strings import t
    from verify_feature_links import _linked_body, _compare
    from verify_panel_ui import capture

    def create(payload):
        params = next(f["function"]["parameters"] for f in payload["tools"]
                      if f["function"]["name"] == "apply_features")
        assert params["required"] == ["intent", "plan"]
        assert "@id.center.X" in payload["messages"][0]["content"]
        variants = params["properties"]["intent"]["properties"]["checks"]["items"]["anyOf"]
        assert all("radius" not in v["properties"] for v in variants)
        assert all(("at" in v["required"]) == ("clear_path" in v["properties"]["kind"]["enum"])
                   for v in variants)
        return "apply_features", dict(plan=_linked_body(), intent=dict(solids=1,
            assumptions=["外形宽 20 mm，高 40 mm，底部保留 0.4 mm。"], checks=[
                dict(kind="opening", axis="+Z"),
                dict(kind="filled", at="@a.min.Z"),
                dict(kind="connected"),
                dict(kind="sections", at="@b", material=["-Z"], clear=["+Z"])]))

    send("新建一个沿 +Z 开口的实体，保留底部，两侧连成一体。", [create], planned=True)
    obj, = doc.Objects
    _compare(obj.Shape, 20, 40, .4)
    assert panel._loop.intent.fresh() and panel._loop.budget.calls == 1
    panel.chat_display.anchorClicked.emit(QUrl("checks:" + str(len(panel._reports)-1)))
    QApplication.processEvents()
    page = panel.check_display
    text = page.toPlainText()
    assert t("intent_sample") in text and "@a.min.Z" in text and "@cutout → @edge" in text, text
    assert "23.2" in text and "0.2 mm" in text and t("design_covered") not in text
    assert not page.horizontalScrollBar().maximum()
    page.verticalScrollBar().setValue(0)
    capture(panel, preview, "auto-checks")
    panel.pages.setCurrentIndex(0)
    state = editor_state(doc)
    process = ProcessDialog(panel, state, panel._journal)
    try:
        process.show()
        QApplication.processEvents()
        process.select("b")
        process.fit()
        assert "尺寸引用" in process.detail.toPlainText() and "@a.center.X" in process.detail.toPlainText()
        assert "origin[2] ← @a.min.Z + $t = 3.4" in process.detail.toPlainText()
        assert process.features["edge"].parents == (("dimension", "a"),)
        assert sum(edge.data(0) == "dimension" for _, _, edge in process.paths) == 2
        if preview:
            path = preview.with_name(preview.stem + "-links.png")
            assert not path.exists() and process.grab().save(str(path), "PNG")
    finally:
        process.close()
        process.deleteLater()
    errors, visits = [], []

    def edit():
        dialog = QApplication.activeModalWidget()
        try:
            assert isinstance(dialog, ParamsDialog)
            table = dialog.table
            row, = [i for i in range(table.rowCount()) if table.item(i, 0).text() == "w"]
            table.item(row, 1).setText("30")
            rebuilt = dialog.feature_table
            assert all(rebuilt.item(i, 3).text() == t("rebuild") for i in range(5))
            assert dialog._preview() == {"w": 30} and dialog._ok_button.isEnabled()
            visits.append(True)
            dialog._ok_button.click()
        except Exception as exc:
            errors.append(exc)
            if dialog:
                dialog.reject()

    QTimer.singleShot(200, edit)
    panel.btn_params.click()
    if errors:
        raise errors[0]
    QApplication.processEvents()
    assert visits and len(doc.Objects) == 1 and len(panel._session.code_history) == 2
    assert decode(obj.CadAgentPlan)["nodes"] == _linked_body()["nodes"]
    _compare(obj.Shape, 30, 40, .4)
    panel._poll_inspection()
    assert panel._reports[-1].get("stale") and panel._watch_index is None
    print("PASS automatic points and dimension links, dependency view, parameter edit and stale readings", flush=True)
