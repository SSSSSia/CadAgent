"""FreeCAD 1.1 assembly checks with independent coordinates and late fault injection."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path
import shutil


def sample_plan():
    return dict(name="Stack", links=[
        dict(id="child", document="Upper", object="Pin", mate={
            "to": "base", "from": {"kind": "plane", "direction": "-Z"},
            "at": {"kind": "plane", "direction": "Z"}, "align": "opposed", "twist": 60}),
        dict(id="base", document="Lower", object="Block", x=1, y=2, z=3, yaw=30),
        dict(id="grand", document="Upper", object="Pin", z=1, pitch=30,
             mate={"to": "child", "from": [-7, 0, 0], "at": [-7, 0, 10]})])


def make_sources(workdir):
    import FreeCAD as app
    import Part

    lower = app.newDocument("Lower")
    group = lower.addObject("App::Part", "Container")
    block = lower.addObject("Part::Feature", "Block")
    group.addObject(block)
    block.Shape = Part.makeBox(24, 18, 4)
    block.Placement = app.Placement(app.Vector(2, 1, 3), app.Rotation(90, 0, 0))
    group.Placement = app.Placement(app.Vector(20, 2, 0), app.Rotation(90, 0, 0))
    lower.recompute()
    lower.saveAs(str(Path(workdir) / "SavedLower.FCStd"))
    upper = app.newDocument("Upper")
    pin = upper.addObject("Part::Feature", "Pin")
    pin.Shape = Part.makeCylinder(2, 10, app.Vector(-7, 0, 0))
    upper.recompute()
    upper.saveAs(str(Path(workdir) / "SavedUpper.FCStd"))
    return lower, upper


def check_material(asm, height):
    import FreeCAD as app
    import Part
    from agent.feature_model import _confirm_geometry

    # After two quarter turns the support occupies [-5,19]×[-14,4]
    # in the source document. The top anchor is at (7,-5,3+height).
    v = app.Vector
    expected = Part.makeBox(24, 18, height, v(-5, -14, 3))
    expected.rotate(v(), v(0, 0, 1), 30)
    expected.translate(v(1, 2, 3))
    _confirm_geometry(asm.Member001.Shape, expected)
    center = v(1+7*math.cos(math.pi/6)+2.5, 2+3.5-5*math.cos(math.pi/6), 6+height)
    _confirm_geometry(asm.Member002.Shape, Part.makeCylinder(2, 10, center))
    direction = v(0, .5, math.sqrt(3)/2)
    _confirm_geometry(asm.Member003.Shape, Part.makeCylinder(2, 10, center + v(0, 0, 11), direction))


def run_assembly_checks(report, workdir):
    import FreeCAD as app
    import Part
    from agent import tools
    from agent.assembly import assemble_links
    from agent.assembly_copy import save_assembly_copy
    from agent.assembly_constraints import _interference, create_assembly, update_assembly, verify_assembly
    from core.paths import data_root
    from core.snapshot import SnapshotManager, snapshot_count

    if app.listDocuments():
        raise RuntimeError("Run only with empty test documents.")
    lower, upper = make_sources(workdir)
    plan = sample_plan()
    sources = [Path(d.FileName) for d in (lower, upper)]

    def hashes():
        return [hashlib.sha256(p.read_bytes()).digest() for p in sources]

    original = hashes()

    def files():
        return set((Path(data_root()) / "assemblies").rglob("*.FCStd"))

    def rejected(fn, arg, message=""):
        before = set(app.listDocuments()), files(), app.ActiveDocument
        try:
            fn(arg)
        except ValueError as error:
            assert message in str(error), str(error)
        else:
            raise AssertionError("A stale or ambiguous assembly was accepted")
        assert before == (set(app.listDocuments()), files(), app.ActiveDocument)

    def invoke(code):
        return tools._tool_execute_code(json.dumps({"code": code}), _retry=False)

    def call(name, links):
        return f"asm=assemble_links({name!r},{links!r})"

    try:
        tools.clear_persistent_vars()
        tools.set_code_history([])
        tools.set_param_store({})
        previous = files()
        for problem, reason in (("ambiguous", "Multiple"), ("missing", "No matching"), ("object", "Missing")):
            bad = deepcopy(plan)
            if problem == "object":
                bad["links"][-1]["object"] = "Unknown"
            else:
                bad["links"][0]["mate"] = {
                    "to": "base", "from": [-7, 0, 0],
                    "at": {"kind": "plane" if problem == "ambiguous" else "circle"}}
            rejected(create_assembly, bad, reason)
        report(True, "Assembly preflight blocks ambiguous anchors and missing geometry before creating files")
        changes = ("FreeCAD.getDocument('Lower').Block.Placement.Base.x=26\n"
                   "doc.Pin.Placement.Base.x=13")
        legacy = [dict(document="Lower", object="Block", x=8), dict(document="Upper", object="Pin", y=12)]
        for modes in [(0, 0), (1, 0), (0, 1), (1, 1)]:
            lower.UndoMode, upper.UndoMode = modes
            before = (lower.UndoCount, upper.UndoCount, snapshot_count())
            for code in (changes + "\nraise ValueError('abort')", changes,
                         call("Legacy", legacy) + "\nraise ValueError('late')",
                         call("Stack", plan["links"]) + "\nraise ValueError('late')",
                         call("Stack", plan["links"]) + "\nasm.Member001.LinkPlacement.Base.z=35\nasm.recompute()"):
                result = invoke(code)
                assert result.startswith("ERROR:") and "Edit rolled back" in result, result[:220]
                assert not app.getActiveTransaction() and app.ActiveDocument is upper
                assert set(app.listDocuments()) == {"Lower", "Upper"} and previous == files()
                assert (lower.UndoMode, upper.UndoMode) == modes
                assert (lower.UndoCount, upper.UndoCount, snapshot_count()) == before
                assert lower.Block.Placement.Base.x == 2 and upper.Pin.Placement.Base.x == 0
                assert not tools.get_code_history() and hashes() == original
            report(True, f"Two-document rollback, redirected writes and late assembly errors with UndoMode={modes}")

        lower.UndoMode = upper.UndoMode = 0
        result = invoke(call("Legacy", legacy))
        assert result.startswith("OK:") and result.target.startswith("Legacy."), result[:180]
        legacy_doc = app.getDocument("Legacy")
        initial = Path(legacy_doc.FileName)
        first_file = initial.read_bytes()
        assert initial in (files()-previous)
        app.setActiveDocument(upper.Name)
        legacy[0]["x"] = 15
        assert invoke(call("Legacy", legacy)+"\nraise ValueError('forced')").startswith("ERROR:")
        assert legacy_doc.Link_Block_1.Placement.Base.x == 8
        assert invoke(call("Legacy", legacy)).startswith("OK:")
        assert legacy_doc.Link_Block_1.Placement.Base.x == 15 and initial.read_bytes() == first_file
        legacy_doc.Link_Block_1.Placement.Base.x = 18
        legacy_doc.recompute()
        assert invoke(call("Legacy", legacy)).startswith("ERROR:")
        assert legacy_doc.Link_Block_1.Placement.Base.x == 18
        app.closeDocument(legacy_doc.Name)
        second = assemble_links("Legacy", legacy)
        assert Path(second.FileName) != initial and initial.read_bytes() == first_file
        app.closeDocument(second.Name)
        report(True, "Legacy links preserve manual edits and never overwrite another assembly file of the same name")
        app.setActiveDocument(upper.Name)
        result = invoke(call("Stack", plan["links"]))
        assert result.startswith("OK:") and result.target.startswith("Stack."), result[:180]
        asm = app.getDocument("Stack")
        path = Path(asm.FileName)
        assert path.is_file() and hashes() == original
        record = asm.CadAssembly.CadAgentAssembly
        assert not invoke("doc.Member001.LinkPlacement.Base.x=12").startswith("OK:")
        manager = SnapshotManager()
        snap = manager.take(upper)
        assert snap and "links this source" in manager.restore_latest()
        assert manager.count() == 1 and asm.Member002.LinkedObject is upper.Pin
        manager.cleanup_all()
        report(True, "Snapshot restore will not close an active source or break an assembly link")
        assert verify_assembly(asm).mates == 2
        check_material(asm, 4)
        copy = save_assembly_copy(asm, workdir)
        copied = Path(copy.FileName)
        assert copied != path and copied.parent.parent.resolve() == Path(workdir).resolve()
        assert verify_assembly(copy).mates == 2 and hashes() == original
        app.closeDocument(copy.Name)
        app.closeDocument(asm.Name)
        app.closeDocument(upper.Name)
        app.closeDocument(lower.Name)
        moved = Path(workdir) / "Relocated"
        (moved / "Subfolder").mkdir(parents=True)
        for source in sources:
            shutil.copyfile(source, moved / source.name)
        target = moved / "Subfolder" / "Assembly.FCStd"
        shutil.copyfile(copied, target)
        restored = app.openDocument(str(target))
        restored.recompute()
        assert verify_assembly(restored).mates == 2
        check_material(restored, 4)
        assert len(app.listDocuments()) == 3
        assert all(Path(d.FileName).resolve().is_relative_to(moved.resolve()) for d in app.listDocuments().values())
        app.closeDocument(restored.Name)
        for name in list(app.listDocuments()):
            app.closeDocument(name)
        report(True, "Rebased linked copy reads both relocated sources after complete assembly directory move")
        asm = app.openDocument(str(path))
        asm.recompute()
        state = verify_assembly(asm, interference=True)
        assert state.links == 3 and state.mates == 2 and state.max_error_mm <= 1e-7
        assert state.pairs_checked == 3 and not state.overlaps and not state.pairs_unchecked, state
        solids = {k: Part.makeBox(2, 4, 6, app.Vector(x, 0, 0)) for k, x in zip("abcd", (0, 2, 3, 9))}
        checked, clashes = _interference(solids)
        assert checked == 6 and len(clashes) == 1 and clashes[0][:2] == ("b", "c")
        assert math.isclose(clashes[0][2], 24) and _interference(solids, 0)[0] < checked
        report(True, "Interference distinguishes face contact, separated parts, 24 mm3 overlap and budget gaps")
        assert all("Touched" not in o.State for o in asm.Objects)
        assert asm.CadAssembly.CadAgentAssembly == record
        check_material(asm, 4)
        report(True, "Three native links, nested frames and two rigid mates after FCStd reopen and source rename")

        parent = asm.Member001
        child = asm.Member002
        pin_before = child.LinkPlacement.copy()
        base = parent.LinkedObject
        pose = base.Placement.copy()
        base.Shape = Part.makeBox(24, 18, 8)
        base.Placement = pose
        base.Document.recompute()
        asm.recompute()
        rejected(verify_assembly, asm, "out of date")
        assert child.LinkPlacement.isSame(pin_before, 1e-8)
        on_disk = path.read_bytes()
        asm.UndoMode = 1
        assert update_assembly(asm).max_error_mm <= 1e-7
        assert abs(child.LinkPlacement.Base.z - pin_before.Base.z - 4) < 1e-7
        check_material(asm, 8)
        assert path.read_bytes() == on_disk and hashes() == original
        asm.undo()
        asm.recompute()
        assert child.LinkPlacement.isSame(pin_before, 1e-8) and asm.CadAssembly.CadAgentAssembly == record
        rejected(verify_assembly, asm)
        update_assembly(asm)
        report(True, "Re-resolve moved source anchor, verify descendants, preserve both saved sources and undo")
        old = parent.LinkPlacement.copy()
        before = child.LinkPlacement.copy()
        parent.LinkPlacement.Base.y += 7
        asm.recompute()
        assert math.isclose(child.LinkPlacement.Base.y, before.Base.y+7)
        rejected(update_assembly, asm, "moved")
        assert math.isclose(parent.LinkPlacement.Base.y, old.Base.y+7)
        parent.LinkPlacement = old
        asm.recompute()
        verify_assembly(asm)
        child.setExpression("LinkPlacement", None)
        asm.recompute()
        rejected(update_assembly, asm, "expressions")
        assert not child.ExpressionEngine and path.read_bytes() == on_disk and hashes() == original
        report(True, "Live placement expressions follow the parent, detect manual moves and refuse lost constraints")
    finally:
        tools.clear_persistent_vars()
        tools.set_code_history([])
        tools.set_param_store({})
        for name in ("Stack", "Legacy", *list(app.listDocuments())):
            if name in app.listDocuments():
                app.closeDocument(name)
