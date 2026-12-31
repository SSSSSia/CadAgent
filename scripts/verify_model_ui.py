"""Real workbench integration for no-network native and multi-document actions."""
from __future__ import annotations

import json
import math
from pathlib import Path
import time


def run_model_ui(root, panel, counters, preview=None, examples=None):
    import FreeCAD as app
    import FreeCADGui
    from PySide6 import QtCore, QtGui, QtWidgets as W
    from agent.feature_model import _build, editor_state
    from agent.assembly_constraints import verify_assembly
    from core.snapshot import defer_snapshot_cleanup, snapshot_count
    from ui.assembly_dialog import AssemblyDialog
    from ui.strings import t
    from verify_assembly import make_sources, sample_plan, check_material

    original = app.ActiveDocument
    previous = set(app.listDocuments())
    if examples is not None:
        examples = examples.resolve()
        examples.mkdir(exist_ok=False)
    before = counters(), snapshot_count()
    actions = {item.data(): item for item in panel.btn_models.menu().actions() if item.data()}
    assert len(actions) == 8 and "contract_check" in actions
    panel.chat_display.clear()

    # A long geometry report must follow the bottom when the user is
    # already there, and leave the scrollbar alone when reading history.
    bar = panel.chat_display.verticalScrollBar()
    panel._append_system_msg("First result")
    panel._append_tool_msg(1, "verify_geometry", "", "OK", False)
    panel._append_system_msg("Second result")
    lines = [x.strip() for x in panel.chat_display.toPlainText().splitlines() if x.strip()]
    panel._insert_html("<br>".join(f"measurement {i}" for i in range(150)))
    panel._scroll_bottom()
    W.QApplication.processEvents()
    gap = bar.maximum() - bar.value()
    assert lines[0] == "First result" and lines[-1] == "Second result", (lines, gap)
    assert bar.maximum() > 100 and gap < 5, (bar.maximum(), gap)
    bar.setValue(0)
    panel._append_system_msg("New result received while reading")
    W.QApplication.processEvents()
    assert bar.value() == 0
    panel.chat_display.clear()
    panel._start_streaming_bubble()
    panel._streaming_text = "\n\n".join(f"reading {i}" for i in range(120))
    panel._update_streaming_display()
    W.QApplication.processEvents()
    assert bar.maximum() > 100 and bar.maximum() - bar.value() < 5
    panel._append_user_msg("Keep this message")
    panel._streaming_text += "\n\nLast reading"
    panel._finalize_streaming_bubble()
    displayed = panel.chat_display.toPlainText()
    assert displayed.count("Keep this message") == displayed.count("Last reading") == 1
    assert displayed.index("Keep this message") > displayed.index("Last reading")
    panel.chat_display.clear()
    print("PASS separate status lines, long report follows bottom without interrupting manual scroll", flush=True)

    def local(command, menu=False, added=0):
        if menu:
            panel.text_input.setPlainText("draft retained")
            actions[command].trigger()
            assert panel.text_input.toPlainText() == "draft retained"
            panel.text_input.clear()
        else:
            panel.text_input.setPlainText(command)
            panel.btn_send.click()
        W.QApplication.processEvents()
        assert counters() == before[0] and snapshot_count() == before[1] + added
        assert not panel._turn_active and not panel._live_threads()
        assert panel.token_label.text() == t("local_usage")
        return panel.chat_display.toPlainText().splitlines()[-1]

    def path(name):
        dest = preview.with_name(preview.stem + "-" + name + ".png")
        if dest.exists():
            raise FileExistsError("Select a fresh output prefix")
        return str(dest)

    def visible(name, shapes):
        view = FreeCADGui.activeDocument().activeView()
        for _ in range(24):
            W.QApplication.processEvents()
            time.sleep(.025)
        w, h = view.getSize()
        pixels = [view.getPointOnScreen(v) for shape in shapes for v in shape.tessellate(.03)[0]]
        assert pixels and all(0 <= x < w and 0 <= y < h for x, y in pixels)
        assert max(x for x, _ in pixels)-min(x for x, _ in pixels) > .1*w
        if preview:
            target = path(name)
            view.saveImage(target, 960, 740, "Current")
            assert not QtGui.QImage(target).isNull()

    def close(doc):
        if doc.Name not in previous:
            app.closeDocument(doc.Name)

    graph = app.newDocument("GuiGraphCopy")
    plan = dict(params={"width": 30}, nodes=[
        dict(id="base", op="box", size=["$width", 20, 5], anchor="base"),
        dict(id="post", op="cylinder", radius=4, height=12, origin=[-5, -1, 4]),
        dict(id="solid", op="union", left="base", right="post"),
        dict(id="slot", op="extrude", profile=[[3, 0], [10, 0], [10, 6], [8, 8], [3, 8]],
             origin=[0, -4, 7], distance=-9),
        dict(id="end", op="cut", left="solid", right="slot")], output="end")
    _build(plan).publish(graph)
    if examples:
        FreeCADGui.getDocument(graph.Name).activeView().viewAxonometric()
        FreeCADGui.getDocument(graph.Name).activeView().fitAll()
        graph.saveAs(str(examples / "Graph.FCStd"))
    assert "GuiGraphCopy" in app.listDocuments()
    W.QApplication.processEvents()
    result = local("/native", menu=True)
    native = app.ActiveDocument
    assert native is not graph and native.getObject("CadBody"), result
    assert len(native.CadBody.Group) == 6 and not panel.btn_undo.isEnabled()
    assert all(sk.FullyConstrained for sk in native.CadBody.Group[::2])
    visible("native", [native.CadBody.Shape])
    native.CadInputs.Value001_width = 36
    native.recompute()
    expected = 36*20*5 + 11*math.pi*16 - 54*5
    assert math.isclose(native.CadBody.Shape.Volume, expected)
    status = local("/native verify")
    assert f"{expected:.6f}" in panel.chat_display.toPlainText(), status
    if examples:
        native.saveAs(str(examples / "Native.FCStd"))
    local("测量当前模型体积")
    assert app.ActiveDocument is native and not native.isTouched()
    status = local("/graph")
    out = app.ActiveDocument
    assert editor_state(out)["plan"]["params"] == {"width": 36}, status
    assert editor_state(graph)["plan"] == plan
    assert math.isclose(out.Objects[0].Shape.Volume, expected)
    assert not panel.params_label.isVisible() and not panel.token_label.isVisible()
    panel.btn_activity.trigger()
    assert panel.params_label.isVisible() and panel.token_label.isVisible()
    panel.btn_back.click()
    assert not panel.params_label.isVisible() and not panel.token_label.isVisible()
    if examples:
        out.saveAs(str(examples / "EditedGraph.FCStd"))
    # Exercise two real panel edits and undos on the *new* graph after
    # conversion. Keep the earlier, independent regression's undo frames.
    with defer_snapshot_cleanup():
        count = len(app.listDocuments())
        uid = out.Uid
        out.Label = "Edited copy"
        for i, width in enumerate((38, 42), 1):
            local(f"/edit width={width}", added=i)
            assert math.isclose(out.Objects[0].Shape.Volume, expected + (width-36)*100)
        for width in (38, 36):
            assert panel.btn_undo.isEnabled()
            panel.btn_undo.click()
            W.QApplication.processEvents()
            out = app.ActiveDocument
            assert out.Uid == uid and len(app.listDocuments()) == count and out.Label == "Edited copy"
            assert editor_state(out)["plan"]["params"] == {"width": width}
            assert math.isclose(out.Objects[0].Shape.Volume, expected + (width-36)*100)
            assert editor_state(graph)["plan"] == plan and math.isclose(native.CadBody.Shape.Volume, expected)
        assert (counters(), snapshot_count()) == before
    print("PASS round-trip graph edited and undone twice from the panel without duplicating open documents",
          flush=True)
    close(out)
    close(native)
    close(graph)
    print("PASS native menu, fully constrained feature tree, camera, real edit, verify and graph round trip", flush=True)
    lower, upper = make_sources(examples or root)
    W.QApplication.processEvents()
    errors, rendered = [], []

    def fill_dialog():
        dialog = W.QApplication.activeModalWidget()
        try:
            assert isinstance(dialog, AssemblyDialog)
            choices = [s[1] for s in dialog._sources]
            dialog.source.setCurrentIndex(choices.index(("Lower", "Block")))
            dialog.xyz[0].setValue(1)
            dialog.xyz[1].setValue(2)
            dialog.xyz[2].setValue(3)
            dialog.ypr[0].setValue(30)
            dialog.plus.click()
            dialog.source.setCurrentIndex(choices.index(("Upper", "Pin")))
            dialog.parent_choice.setCurrentIndex(1)
            dialog.align.setCurrentIndex(1)
            dialog.buttons.button(W.QDialogButtonBox.Ok).click()
            assert dialog.status.text() == t("assembly_need_faces")
            dialog.here.setCurrentIndex(dialog.here.findData("-Z"))
            dialog.there.setCurrentIndex(dialog.there.findData("Z"))
            dialog.twist.setValue(60)
            dialog.plus.click()
            dialog.minus.click()
            assert dialog.listing.count() == 2 and dialog.twist.value() == 60
            dialog.status.clear()
            if preview:
                assert dialog.grab().save(path("mate"), "PNG")
            dialog.buttons.button(W.QDialogButtonBox.Ok).click()
            assert dialog.plan is not None, dialog.status.text()
            rendered.append(True)
        except Exception as exc:
            errors.append(exc)
            if dialog:
                dialog.reject()

    QtCore.QTimer.singleShot(240, fill_dialog)
    status = local("/assembly", menu=True)
    if errors:
        raise errors[0]
    asm = app.ActiveDocument
    assert rendered and asm.getObject("CadAssembly") and Path(asm.FileName).is_file(), status
    assert verify_assembly(asm).mates == 1
    assert math.isclose(asm.Member002.Shape.BoundBox.ZMin, 10)
    visible("assembly", [asm.Member001.Shape, asm.Member002.Shape])
    saved = Path(asm.FileName).read_bytes()
    close(asm)
    app.setActiveDocument(upper.Name)
    W.QApplication.processEvents()
    status = local("/assembly " + json.dumps(sample_plan()))
    asm = app.ActiveDocument
    assert asm.getObject("CadAssembly") and saved, status
    check_material(asm, 4)
    assert "mm" in local("/assembly verify", menu=True)
    # Only the directory picker is substituted. Use the real menu action,
    # FreeCAD owner, links and material check, including after relocation.
    from unittest.mock import patch
    before_copy = panel._journal
    with patch.object(W.QFileDialog, "getExistingDirectory", return_value=""):
        actions["assembly_copy"].trigger()
    assert panel._journal is before_copy and app.ActiveDocument is asm
    with patch.object(W.QFileDialog, "getExistingDirectory", return_value=str(examples or root)):
        actions["assembly_copy"].trigger()
    W.QApplication.processEvents()
    assert panel._journal is not before_copy and panel._journal.mode == "local"
    assert panel._journal.requests == 0 and panel._journal.tools == 1
    assert panel._journal.entries[-1]["status"] == "ok"
    copied = app.ActiveDocument
    assert copied is not asm and copied.getObject("CadAssembly"), panel.chat_display.toPlainText()[-260:]
    check_material(copied, 4)
    assert verify_assembly(copied).mates == 2 and Path(copied.FileName).is_file()
    assert Path(copied.FileName).parent.parent.resolve() == (examples or root).resolve()
    if examples:
        visible("chain", [copied.Member001.Shape, copied.Member002.Shape, copied.Member003.Shape])
    close(copied)
    app.setActiveDocument(asm.Name)
    W.QApplication.processEvents()
    old = lower.Block.Placement.copy()
    import Part
    lower.Block.Shape = Part.makeBox(24, 18, 7)
    lower.Block.Placement = old
    lower.recompute()
    asm.recompute()
    assert "out of date" in local("/assembly verify")
    result = local("/assembly update", menu=True)
    assert t("assembly_save") in result, result
    check_material(asm, 7)
    visible("updated", [asm.Member001.Shape, asm.Member002.Shape, asm.Member003.Shape])
    assert verify_assembly(asm).max_error_mm < 1e-7
    if preview:
        scrollbar = panel.chat_display.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())
        W.QApplication.processEvents()
        assert panel.grab().save(path("model-commands"), "PNG")
    close(asm)
    close(lower)
    close(upper)
    assert set(app.listDocuments()) == previous and (counters(), snapshot_count()) == before
    if original:
        app.setActiveDocument(original.Name)
    print("PASS assembly dialog and placement references, source update, live material, view and zero requests", flush=True)
