"""Regression checks for live FreeCAD undo chains and legacy parameter replay."""
from __future__ import annotations

import json
import math
from pathlib import Path


def run_replay_checks(report, workdir):
    import FreeCAD as app
    import Part
    from agent import tools
    from agent.feature_model import editor_state
    from core import snapshot

    if app.listDocuments():
        raise RuntimeError("Run in a fresh process without open documents.")
    old = snapshot._default_manager
    manager = snapshot._default_manager = snapshot.SnapshotManager(max_snapshots=4)

    def reset():
        for name in list(app.listDocuments()):
            app.closeDocument(name)
        tools.clear_persistent_vars()
        tools.set_code_history([])
        tools.set_param_store({})
        manager.cleanup_all()

    def apply(payload):
        result = tools.dispatch_tool("apply_features", json.dumps(payload))
        assert result.startswith("OK:"), str(result)[:180]

    def undo():
        result = tools.dispatch_tool("undo_last", "{}")
        assert result.startswith("SUCCESS:"), str(result)[:180]
        return app.ActiveDocument

    def volume(doc):
        obj, = [o for o in doc.Objects if o.Name.startswith("cqobj_")]
        assert obj.Shape.isValid() and len(obj.Shape.Solids) == 1
        return obj.Shape.Volume

    def stamp():
        return (set(app.listDocuments()), app.ActiveDocument, tools.get_code_history(), tools.get_param_store(),
                [e["path"] for e in manager._all_entries()], tuple(tools._UNDO_FRAMES))

    try:
        reset()
        doc = app.newDocument("First")
        doc.Label = "Renamed in the tree"
        uid = doc.Uid
        apply(dict(plan=dict(params={"W": 20}, nodes=[dict(id="base", op="box", size=["$W", 10, 5])],
                             output="base")))
        apply(dict(changes={"W": 22}))
        apply(dict(changes={"W": 24}))
        active = undo()
        assert len(app.listDocuments()) == 1 and math.isclose(volume(active), 1100)
        # Recycle the previous internal name for an unrelated document. The
        # pending snapshot must follow the restored object through two undos.
        unrelated = app.newDocument("First")
        other = unrelated.addObject("Part::Feature", "Keep")
        other.Shape = Part.makeBox(7, 8, 9)
        unrelated.recompute()
        assert unrelated.Uid != uid
        app.setActiveDocument(active.Name)
        doc = undo()
        assert set(app.listDocuments()) == {"First", doc.Name} and doc.Uid == uid
        assert doc.Label == "Renamed in the tree" and math.isclose(volume(doc), 1000)
        assert editor_state(doc)["plan"]["params"] == {"W": 20}
        assert [name for name, _ in tools.get_code_history()] == ["First"]
        before = stamp()
        assert "Ambiguous" in tools.rebuild_with_params({}) and stamp() == before
        assert math.isclose(other.Shape.Volume, 504)
        # Interleave a new edit before using the oldest frame.
        apply(dict(changes={"W": 26}))
        assert math.isclose(volume(doc), 1300)
        assert math.isclose(volume(undo()), 1000)
        doc = undo()
        assert doc.Uid == uid and not doc.Objects and len(app.listDocuments()) == 2
        assert app.getDocument("First") is unrelated and math.isclose(other.Shape.Volume, 504)
        assert manager.count() == 0 and not tools.get_code_history()
        report(True, "Repeated undo follows actual restored names without duplicates or closing a reused name")

        reset()
        source = app.newDocument("SnapshotOwner")
        saved = manager.take(source)
        source.UndoMode = 1
        source.openTransaction("User edit")
        assert manager.restore_latest().startswith("ERROR:") and manager.count() == 1
        assert app.getActiveTransaction() and app.ActiveDocument is source
        app.closeActiveTransaction(True)
        report(True, "A user transaction blocks undo without consuming a snapshot")
        opened = app.openDocument(saved)
        obj = opened.addObject("Part::Feature", "Edited")
        obj.Shape = Part.makeBox(3, 4, 5)
        opened.recompute()
        assert manager.restore_latest().startswith("ERROR:")
        assert manager.count() == 1 and math.isclose(obj.Shape.Volume, 60) and Path(saved).is_file()
        app.closeDocument(opened.Name)
        assert manager.restore_latest().startswith("SUCCESS:")
        assert len(app.listDocuments()) == 1 and not manager.count()
        report(True, "An independently opened snapshot with unsaved changes is not closed by undo")

        for with_keeper in (False, True):
            reset()
            doc = app.newDocument("Replay")
            doc.Label = "Different title"
            doc.UndoMode = 0
            if with_keeper:
                keeper = doc.addObject("Part::Feature", "Keeper")
                keeper.Shape = Part.makeBox(7, 8, 9)
                doc.recompute()
            tools.set_persistent_vars({"retained": 35})
            code = ("WIDTH = 2\nretained = WIDTH+10\nif WIDTH != 3:\n"
                    "    solid = Part.makeBox(WIDTH,5,6)\n    cq_show(solid,'Test')")
            result = tools.dispatch_tool("execute_code", json.dumps(dict(code=code)))
            assert result.startswith("OK:") and math.isclose(volume(doc), 60), result[:120]
            before = stamp()
            bad = tools.rebuild_with_params({"WIDTH": 3})
            assert bad.startswith("FAIL:") and stamp() == before, bad
            assert doc.UndoMode == 0 and math.isclose(volume(doc), 60)
            assert not app.getActiveTransaction() and tools.get_persistent_vars()["WIDTH"] == 2
            if with_keeper:
                assert doc.Keeper is keeper and math.isclose(keeper.Shape.Volume, 504)
            ok = tools.rebuild_with_params({"WIDTH": 4})
            assert ok.startswith("OK:") and math.isclose(volume(doc), 120), ok
            doc = undo()
            assert math.isclose(volume(doc), 60) and tools.get_param_store()["WIDTH"] == 2
            assert tools.get_persistent_vars()["WIDTH"] == 2
            assert tools.get_code_history() == [("Replay", code)] and manager.count() == 1
            assert tools.rebuild_with_params({"WIDTH": 5}).startswith("OK:")
            assert math.isclose(volume(doc), 150)
            assert math.isclose(volume(undo()), 60)
            initial = undo()
            assert not tools.get_code_history() and not manager.count()
            assert not tools.get_param_store() and tools.get_persistent_vars() == {"retained": 35}
            assert "solid" not in tools._EXEC_NAMESPACE
            assert len(initial.Objects) == int(with_keeper)
            report(True, "Replay refuses lost output and undoes inputs and history with keeper=" + str(with_keeper))

        reset()
        first, second, outside = [app.newDocument(name) for name in ("TargetA", "TargetB", "Outside")]
        for i, doc in enumerate((first, second, outside), 1):
            doc.UndoMode = i % 2
            obj = doc.addObject("Part::Feature", "cqobj_" if i < 3 else "Keep")
            obj.Shape = Part.makeBox(i, 4, 5)
            doc.recompute()
        app.setActiveDocument(outside.Name)
        file = Path(workdir) / "ProtectedOutside.FCStd"
        outside.saveAs(str(file))
        saved_bytes = file.read_bytes()
        manager.take(outside)
        manager._max_snapshots = 1
        app.setActiveDocument(first.Name)
        for name, broken in [
            ("late exception", "raise ValueError('late failure')"),
            ("unrelated write", "FreeCAD.getDocument('Outside').Keep.Placement.Base.z = 35"),
            ("unexpected document", "FreeCAD.newDocument('Transient')"),
            ("false geometry claim", "check_geometry(Part.makeBox(8, 4, 5), size=[8,4,5])"),
        ]:
            tools.set_code_history([("TargetA", "cq_show(Part.makeBox(6,4,5))"),
                                    ("TargetB", "cq_show(Part.makeBox(7,4,5))\n" + broken)])
            before = stamp()
            fail = tools.rebuild_with_params({})
            assert fail.startswith("FAIL:") and stamp() == before and not app.getActiveTransaction(), (name, fail)
            assert math.isclose(volume(first), 20) and math.isclose(volume(second), 40)
            assert outside.Keep.Placement.Base.z == 0 and math.isclose(outside.Keep.Shape.Volume, 60)
            assert file.read_bytes() == saved_bytes and Path(manager.latest_entry()["path"]).is_file()
            assert [d.UndoMode for d in (first, second, outside)] == [1, 0, 1]
            report(True, "Multi-document replay restores every target, unrelated work and prior undo on " + name)
        tools.set_code_history([("TargetA", "x=10"), ("TargetB", "cq_show(Part.makeBox(9,4,5))")])
        before = stamp()
        fail = tools.rebuild_with_params({})
        assert fail.startswith("FAIL:") and stamp() == before and math.isclose(volume(first), 20)
        assert math.isclose(volume(second), 40)
        report(True, "A valid last target cannot mask a missing first target on replay")
        manager._max_snapshots = 4
        tools.set_code_history([("TargetA", "cq_show(Part.makeBox(9,4,5))"),
                                ("TargetB", "cq_show(Part.makeBox(6,4,5))")])
        ok = tools.rebuild_with_params({})
        assert ok.startswith("OK:") and math.isclose(volume(first), 180) and math.isclose(volume(second), 120), ok
        assert len(app.listDocuments()) == 3 and file.read_bytes() == saved_bytes
        assert math.isclose(volume(undo()), 40) and math.isclose(volume(undo()), 20)
        assert len(app.listDocuments()) == 3 and len(tools.get_code_history()) == 2
        report(True, "Two-document replay commits measured outputs and retains both code segments on per-file undo")
    finally:
        reset()
        snapshot._default_manager = old
