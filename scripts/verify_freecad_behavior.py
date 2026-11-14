"""FreeCAD runtime behavior verification for CadAgent snapshot development.

Run with the FreeCAD-bundled interpreter (S0-E5, DEVELOPMENT_PLAN.md):

    <FreeCAD>/bin/python.exe scripts/verify_freecad_behavior.py

FreeCAD library discovery order:
    1. FreeCAD already importable (running inside FreeCAD's python)
    2. $FREECAD_LIB environment variable
    3. <repo>/../../lib — i.e. this script lives at <FreeCAD>/Mod/CadAgent/scripts/

Part A asserts FreeCAD API facts that core/snapshot.py depends on
(saveAs side effects, saveCopy, openDocument naming, double-open
semantics). Any Part A failure means assumptions changed — stop and
re-check snapshot code before continuing S1/S4 work.

Part B asserts production SnapshotManager invariants (hard assertions
since S1-C1: take() preserves Label/FileName via saveCopy, restore
resets untitled FileName instead of leaving it on the snapshot path).
"""
from __future__ import annotations

import math
import os
import shutil
import sys
import tempfile


def _import_freecad():
    try:
        import FreeCAD  # noqa: F401
        return
    except ImportError:
        pass

    candidates = []
    env = os.environ.get("FREECAD_LIB")
    if env:
        candidates.append(env)
    # scripts/ -> CadAgent -> Mod -> <FreeCAD root> -> lib
    candidates.append(
        os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "lib"))
    )
    for lib in candidates:
        if os.path.isdir(lib):
            sys.path.insert(0, lib)
            import FreeCAD  # noqa: F401
            return
    raise SystemExit(
        "Cannot locate FreeCAD lib. Set FREECAD_LIB=<FreeCAD>/lib or run "
        "with <FreeCAD>/bin/python.exe"
    )


RESULTS = {"pass": 0, "fail": 0}


def _report(ok, label, detail=""):
    tag = "PASS" if ok else "FAIL"
    RESULTS["pass" if ok else "fail"] += 1
    print(f"  [{tag}] {label}" + (f" — {detail}" if detail else ""))
    return ok


def _close_all_documents():
    import FreeCAD
    for name in list(FreeCAD.listDocuments().keys()):
        FreeCAD.closeDocument(name)


# ---------------------------------------------------------------------------
# Part A — FreeCAD API facts
# ---------------------------------------------------------------------------

def part_a(workdir):
    import FreeCAD
    import Part
    print(f"\nPart A — FreeCAD { '.'.join(FreeCAD.Version()[:3]) } behavior facts")

    # --- A1: saveAs side effects ---
    doc = FreeCAD.newDocument("Model")
    box = doc.addObject("Part::Feature", "Box")
    box.Shape = Part.makeBox(10, 10, 10)
    doc.recompute()
    box.Shape = Part.makeBox(20, 20, 20)  # dirty state, no recompute

    snap = os.path.join(workdir, "Model_0001_ab12cd34ef56_1748000000.FCStd")
    doc.saveAs(snap)
    _report(doc.FileName == snap, "A1a saveAs rewrites FileName", f"FileName={doc.FileName!r}")
    _report(
        doc.Label == os.path.splitext(os.path.basename(snap))[0],
        "A1b saveAs renames Label to snapshot basename",
        f"Label={doc.Label!r}",
    )
    _report(doc.isTouched(), "A1c saveAs preserves isTouched (dirty state survives)")
    _report(not hasattr(doc, "Modified"), "A1d Document has no 'Modified' attribute")

    # --- A2: FileName/Label are directly assignable ---
    try:
        doc.Label = "Model"
        label_ok = doc.Label == "Model"
    except Exception:
        label_ok = False
    _report(label_ok, "A2a doc.Label is assignable")
    try:
        doc.FileName = ""
        fname_ok = doc.FileName == ""
    except Exception:
        fname_ok = False
    _report(fname_ok, "A2b doc.FileName is assignable (empty string allowed)")

    # --- A3: saveCopy exists and leaves current document untouched ---
    _report(hasattr(doc, "saveCopy"), "A3a doc.saveCopy exists")
    copy_path = os.path.join(workdir, "copy_test.FCStd")
    pre_label, pre_fname = doc.Label, doc.FileName
    try:
        doc.saveCopy(copy_path)
        _report(
            doc.FileName == pre_fname and doc.Label == pre_label,
            "A3b saveCopy leaves FileName/Label unchanged",
            f"FileName={doc.FileName!r} Label={doc.Label!r}",
        )
    except Exception as e:
        _report(False, "A3b saveCopy leaves FileName/Label unchanged", str(e))

    # --- A4: openDocument names the doc after the snapshot basename ---
    FreeCAD.closeDocument("Model")
    r = FreeCAD.openDocument(snap)
    base = os.path.splitext(os.path.basename(snap))[0]
    _report(r.Name == base, "A4a openDocument Name = snapshot basename", f"Name={r.Name!r}")
    _report(r.Label == base, "A4b openDocument Label = snapshot basename", f"Label={r.Label!r}")

    # --- A5: double-open semantics ---
    # FileName of the opened doc points at the snapshot -> same object back
    r2 = FreeCAD.openDocument(snap)
    _report(r2 is r, "A5a re-open with matching FileName returns SAME doc (restore no-op hazard)")
    # Divert FileName to an EXISTING file -> a second, duplicate document opens.
    # (Diverting to a nonexistent path does not reproduce this: the assignment
    # appears not to take effect and dedup still matches — verified manually.)
    elsewhere = os.path.join(workdir, "elsewhere.FCStd")
    r.saveCopy(elsewhere)
    r.FileName = elsewhere
    r3 = FreeCAD.openDocument(snap)
    _report(r3 is not r, "A5b re-open with diverted FileName opens DUPLICATE doc")
    _report(len(FreeCAD.listDocuments()) == 2, "A5c two documents now open", str(list(FreeCAD.listDocuments())))

    # --- A6: untitled-doc restore hijack — save() writes into snapshot path ---
    hijack = os.path.join(workdir, "hijack_0001_ab12cd34ef56_1748000000.FCStd")
    d2 = FreeCAD.newDocument("Untitled")
    b2 = d2.addObject("Part::Feature", "Box")
    b2.Shape = Part.makeBox(5, 5, 5)
    d2.recompute()
    d2.saveAs(hijack)  # agent take() on an untitled doc
    # restore_latest() leaves FileName at the snapshot when original_path == ""
    d2.save()          # user presses Ctrl+S
    _report(
        os.path.isfile(hijack),
        "A6 save() with FileName left on snapshot path writes into the snapshot",
    )

    _close_all_documents()


# ---------------------------------------------------------------------------
# Part B — production SnapshotManager invariants (S1 regression gate)
# ---------------------------------------------------------------------------

def part_b(workdir):
    # Import production snapshot module with FreeCAD available
    repo_root = os.path.normpath(os.path.join(os.path.dirname(__file__), ".."))
    sys.path.insert(0, repo_root)
    from core.snapshot import SnapshotManager

    import FreeCAD
    import Part
    print("\nPart B — production SnapshotManager invariants")

    # Snapshot dir lands inside the repo (current design); use a temp manager
    mgr = SnapshotManager(max_snapshots=10)

    doc = FreeCAD.newDocument("user_part")
    box = doc.addObject("Part::Feature", "Box")
    box.Shape = Part.makeBox(10, 10, 10)
    doc.recompute()

    pre_label = doc.Label
    pre_fname = doc.FileName
    pre_touched = doc.isTouched()

    mgr.take(doc)

    _report(
        doc.Label == pre_label,
        "B1 take() preserves doc.Label",
        f"before={pre_label!r} after={doc.Label!r}",
    )
    _report(
        doc.FileName == pre_fname,
        "B2 take() preserves doc.FileName",
        f"before={pre_fname!r} after={doc.FileName!r}",
    )
    _report(
        doc.isTouched() == pre_touched,
        "B3 take() preserves isTouched",
        f"before={pre_touched} after={doc.isTouched()}",
    )

    # --- B4: untitled-doc restore must not leave FileName on the snapshot ---
    _entry = mgr.latest_entry()
    restore_result = mgr.restore_latest()
    restored = FreeCAD.ActiveDocument
    _report(
        restore_result.startswith("SUCCESS") and restored is not None
        and restored.FileName == "",
        "B4 untitled restore resets FileName to '' (no snapshot save hijack)",
        f"result={restore_result.splitlines()[0]!r} FileName={getattr(restored, 'FileName', None)!r}",
    )
    _report(
        restored is not None and restored.Label == pre_label,
        "B5 restore restores the original Label",
        f"before={pre_label!r} after={getattr(restored, 'Label', None)!r}",
    )

    # --- B6: multi-document undo order (S4-C7 regression gate) ---
    _close_all_documents()  # drop the user_part doc left open by B4/B5
    doc_a = FreeCAD.newDocument("partA")
    box_a = doc_a.addObject("Part::Feature", "Box")
    box_a.Shape = Part.makeBox(10, 10, 10)
    doc_a.recompute()
    doc_b = FreeCAD.newDocument("partB")
    box_b = doc_b.addObject("Part::Feature", "Box")
    box_b.Shape = Part.makeBox(20, 20, 20)
    doc_b.recompute()

    mgr.take(doc_a)
    box_a.Shape = Part.makeBox(11, 11, 11)
    doc_a.recompute()
    mgr.take(doc_b)
    box_b.Shape = Part.makeBox(22, 22, 22)
    doc_b.recompute()

    snap_dir_files_before = len([
        f for f in os.listdir(mgr.get_snapshot_dir()) if f.endswith(".FCStd")
    ])

    r1 = mgr.restore_latest()   # newest = partB snapshot
    r2 = mgr.restore_latest()   # next    = partA snapshot
    _report(
        r1.startswith("SUCCESS") and r2.startswith("SUCCESS"),
        "B6a multi-doc restores succeed",
        f"r1={r1.splitlines()[0]!r}",
    )
    docs_now = list(FreeCAD.listDocuments().keys())
    _report(
        len(docs_now) == 2,
        "B6b no duplicate documents after restores",
        f"docs={docs_now}",
    )
    _report(
        mgr.count() == 0,
        "B6c stack empty after both restores",
        f"count={mgr.count()}",
    )
    snap_dir_files_after = len([
        f for f in os.listdir(mgr.get_snapshot_dir()) if f.endswith(".FCStd")
    ])
    _report(
        snap_dir_files_after == snap_dir_files_before - 2,
        "B6d restored snapshot files deleted",
        f"before={snap_dir_files_before} after={snap_dir_files_after}",
    )

    _close_all_documents()


# ---------------------------------------------------------------------------
# Part C — CQ semantics gate (S5 extrude direction, S10 plane orientation, cq_show)
# ---------------------------------------------------------------------------

def part_c(workdir):
    repo_root = os.path.normpath(os.path.join(os.path.dirname(__file__), ".."))
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)
    from agent.cq import Workplane
    from agent.cad_helpers import cq_show

    import FreeCAD
    import Part
    print("\nPart C — CQ semantics (S5)")

    # --- C1: XZ/YZ extrude along the CadQuery plane normal ---
    bb_xz = Workplane("XZ").circle(10).extrude(20).solid().BoundBox
    _report(
        abs(bb_xz.YMin + 20) < 1e-6 and abs(bb_xz.YMax) < 1e-6
        and abs(bb_xz.XMin + 10) < 1e-6 and abs(bb_xz.XMax - 10) < 1e-6
        and abs(bb_xz.ZMin + 10) < 1e-6 and abs(bb_xz.ZMax - 10) < 1e-6,
        "C1a XZ circle extrude spans y=-H..0, x/z=±R",
        f"X=[{bb_xz.XMin:.3f},{bb_xz.XMax:.3f}] "
        f"Y=[{bb_xz.YMin:.3f},{bb_xz.YMax:.3f}] "
        f"Z=[{bb_xz.ZMin:.3f},{bb_xz.ZMax:.3f}]",
    )
    bb_yz = Workplane("YZ").circle(10).extrude(20).solid().BoundBox
    _report(
        abs(bb_yz.XMin) < 1e-6 and abs(bb_yz.XMax - 20) < 1e-6
        and abs(bb_yz.YMin + 10) < 1e-6 and abs(bb_yz.YMax - 10) < 1e-6
        and abs(bb_yz.ZMin + 10) < 1e-6 and abs(bb_yz.ZMax - 10) < 1e-6,
        "C1b YZ circle extrude spans x=0..+H, y/z=±R",
        f"X=[{bb_yz.XMin:.3f},{bb_yz.XMax:.3f}] "
        f"Y=[{bb_yz.YMin:.3f},{bb_yz.YMax:.3f}] "
        f"Z=[{bb_yz.ZMin:.3f},{bb_yz.ZMax:.3f}]",
    )
    bb_box = Workplane("XZ").box(10, 20, 30).solid().BoundBox
    _report(
        abs(bb_box.XMin + 5) < 1e-6 and abs(bb_box.XMax - 5) < 1e-6
        and abs(bb_box.YMin + 15) < 1e-6 and abs(bb_box.YMax - 15) < 1e-6
        and abs(bb_box.ZMin + 10) < 1e-6 and abs(bb_box.ZMax - 10) < 1e-6,
        "C1c XZ box maps L→X, W→Z, H→Y",
        f"X=[{bb_box.XMin:.3f},{bb_box.XMax:.3f}] "
        f"Y=[{bb_box.YMin:.3f},{bb_box.YMax:.3f}] "
        f"Z=[{bb_box.ZMin:.3f},{bb_box.ZMax:.3f}]",
    )
    bb_off = (Workplane("XZ").workplane(offset=10).circle(5).extrude(8)
              .solid().BoundBox)
    _report(
        abs(bb_off.YMin + 18) < 1e-6 and abs(bb_off.YMax + 10) < 1e-6
        and abs(bb_off.XLength - 10) < 1e-6 and abs(bb_off.ZLength - 10) < 1e-6,
        "C1d XZ workplane(offset=10) extrude spans y=-18..-10",
        f"Y=[{bb_off.YMin:.3f},{bb_off.YMax:.3f}]",
    )
    unknown = False
    try:
        Workplane("front")
    except NotImplementedError:
        unknown = True
    _report(unknown, "C1e unknown plane name still raises", "")

    # --- C2: extrude rises from the workplane ---
    bb2 = Workplane("XY").circle(10).extrude(20).solid().BoundBox
    _report(
        abs(bb2.ZMin) < 1e-6 and abs(bb2.ZMax - 20) < 1e-6,
        "C2 circle extrude spans z=0..+H",
        f"ZMin={bb2.ZMin:.3f} ZMax={bb2.ZMax:.3f}",
    )

    # --- C3: both=True is symmetric ±H (total 2H, CadQuery semantics) ---
    bb3 = Workplane("XY").circle(10).extrude(20, both=True).solid().BoundBox
    _report(
        abs(bb3.ZMin + 20) < 1e-6 and abs(bb3.ZMax - 20) < 1e-6,
        "C3 extrude both=True spans z=-H..+H",
        f"ZMin={bb3.ZMin:.3f} ZMax={bb3.ZMax:.3f}",
    )

    # --- C4: rect extrude, plain and both ---
    bb4a = Workplane("XY").rect(10, 10).extrude(5).solid().BoundBox
    bb4b = Workplane("XY").rect(10, 10).extrude(5, both=True).solid().BoundBox
    _report(
        abs(bb4a.ZMin) < 1e-6 and abs(bb4a.ZMax - 5) < 1e-6
        and abs(bb4b.ZMin + 5) < 1e-6 and abs(bb4b.ZMax - 5) < 1e-6,
        "C4 rect extrude 0..H / both -H..+H",
        f"plain=[{bb4a.ZMin:.2f},{bb4a.ZMax:.2f}] both=[{bb4b.ZMin:.2f},{bb4b.ZMax:.2f}]",
    )

    # --- C5: workplane(offset) raises the sketch plane ---
    bb5 = Workplane("XY").workplane(offset=10).circle(5).extrude(8).solid().BoundBox
    _report(
        abs(bb5.ZMin - 10) < 1e-6 and abs(bb5.ZMax - 18) < 1e-6,
        "C5 workplane(offset=10) extrude spans z=10..18",
        f"ZMin={bb5.ZMin:.3f} ZMax={bb5.ZMax:.3f}",
    )

    # --- C6: cq_show ownership — user objects never touched ---
    doc = FreeCAD.newDocument("cq_show_check")
    user_obj = doc.addObject("Part::Feature", "Part")
    user_obj.Label = "Part"
    user_shape = Part.makeBox(5, 5, 5)
    user_obj.Shape = user_shape
    doc.recompute()

    shown = cq_show(Workplane("XY").circle(6).extrude(12), "Part", doc=doc)
    user_untouched = (
        doc.getObject(user_obj.Name) is user_obj
        and abs(user_obj.Shape.Volume - user_shape.Volume) < 1e-9
    )
    _report(
        user_untouched and shown.Name.startswith("cqobj_"),
        "C6a cq_show never touches user objects (cqobj_ prefix ownership)",
        f"shown.Name={shown.Name!r} user_untouched={user_untouched}",
    )

    cq_show(Workplane("XY").box(3, 3, 3), "Body", doc=doc)
    own = [o for o in doc.Objects if o.Name.startswith("cqobj_")]
    user_still = doc.getObject(user_obj.Name) is user_obj
    _report(
        len(own) == 1 and own[0].Label == "Body" and user_still,
        "C6b label swap cleans only cq_show's own object",
        f"own={[o.Label for o in own]} user_present={user_still}",
    )

    # --- C7: 12 bolt holes from one polarArray ---
    flange = Workplane("XY").circle(50).extrude(8)
    holed = flange.polarArray(38, 0, 360, 12).hole(6)
    solid_vol = math.pi * 50 * 50 * 8
    hole_drop = 12 * math.pi * 9 * 8
    hole_vol = holed.solid().Volume
    on_pitch = FreeCAD.Vector(38, 0, 4)
    _report(
        solid_vol - hole_drop * 1.15 < hole_vol < solid_vol - hole_drop * 0.85
        and not holed.solid().isInside(on_pitch, 1e-6, True),
        "C7 polarArray hole() cuts 12 through-holes on a flange",
        f"vol={hole_vol:.1f} expected_drop≈{hole_drop:.1f}",
    )

    # --- C9: closed profile revolved into a stepped bushing ---
    bush = (Workplane("XY")
            .moveTo(8, 0).lineTo(12, 0).lineTo(12, 40).lineTo(8, 40).close()
            .revolve(360, axis="Y"))
    bush_vol = bush.solid().Volume
    bush_expected = math.pi * (144 - 64) * 40
    _report(
        abs(bush_vol - bush_expected) / bush_expected < 0.02,
        "C9 revolve of a closed profile makes a bushing",
        f"vol={bush_vol:.1f} expected≈{bush_expected:.1f}",
    )

    # --- C9b: workplane(origin=) plus one circle revolved into a torus ---
    # axisStart/axisEnd are workplane-local (CadQuery semantics, S11-R4):
    # local (-10, 0, 0) maps to the global origin, so the circle at
    # (10, 0, 0) spins around the global Y axis.
    torus = (Workplane("XY")
             .workplane(origin=(10, 0, 0))
             .circle(2)
             .revolve(360, axisStart=(-10, 0, 0), axisEnd=(-10, 1, 0)))
    torus_vol = torus.solid().Volume
    torus_expected = 2 * math.pi ** 2 * 10 * 4
    _report(
        torus.solid().isValid()
        and abs(torus_vol - torus_expected) / torus_expected < 0.02,
        "C9b circle().revolve after workplane(origin=) makes a torus",
        f"vol={torus_vol:.1f} expected≈{torus_expected:.1f}",
    )

    # --- C10: open-top box shell ---
    opened = Workplane("XY").box(20, 30, 10).shell(1, open="top")
    opened_vol = opened.solid().Volume
    # The cutter crosses the top face, so only the 1mm floor stays in that footprint.
    opened_expected = 20 * 30 * 10 - 18 * 28 * 9
    _report(
        abs(opened_vol - opened_expected) < 5 and opened_vol < 20 * 30 * 10,
        "C10 open-top shell of a box",
        f"vol={opened_vol:.2f} expected≈{opened_expected:.2f}",
    )

    # --- C11: vertical fillets change the volume ---
    block = Workplane("XY").box(20, 20, 20)
    before = block.solid().Volume
    rounded = block.fillet(1, edges="vertical")
    after = rounded.solid().Volume
    _report(
        after < before - 1 and "applied=" in rounded._edge_note,
        "C11 fillet(edges='vertical') reduces box volume",
        f"before={before:.2f} after={after:.2f} note={rounded._edge_note}",
    )

    # --- C12: mirror returns a genuinely mirrored solid (S11-R1) ---
    plate = Workplane("XY").circle(20).extrude(10)  # z 0..10
    mirrored = plate.mirror("XY")  # through z=0 → z −10..0
    mb = mirrored.solid().BoundBox
    pb = plate.solid().BoundBox
    _report(
        abs(mb.ZMin - (-10.0)) < 1e-6 and abs(mb.ZMax) < 1e-6
        and abs(pb.ZMin) < 1e-6 and abs(pb.ZMax - 10.0) < 1e-6
        and abs(mirrored.solid().Volume - plate.solid().Volume) < 1e-6,
        "C12 mirror('XY') flips the solid and keeps the original",
        f"mirrored z {mb.ZMin:.3f}..{mb.ZMax:.3f} "
        f"plate z {pb.ZMin:.3f}..{pb.ZMax:.3f}",
    )

    # --- C13: blind hole drills from the solid's top face (S11-R1) ---
    blind = Workplane("XY").circle(20).extrude(10).hole(4, depth=5)
    blind_vol = blind.solid().Volume
    blind_expected = math.pi * 20 * 20 * 10 - math.pi * 2 * 2 * 5
    _report(
        abs(blind_vol - blind_expected) / blind_expected < 0.02,
        "C13 hole(d, depth=5) drills 5 deep from the top face",
        f"vol={blind_vol:.2f} expected≈{blind_expected:.2f}",
    )

    # --- C14: counterbore sits at the top face (S11-R1) ---
    cbored = Workplane("XY").circle(20).extrude(10).cboreHole(4, 8, 2)
    cb_vol = cbored.solid().Volume
    # through hole r=2 plus the r=4 collar 2 deep at the top face
    cb_expected = (math.pi * 20 * 20 * 10
                   - math.pi * 2 * 2 * 10
                   - math.pi * (4 * 4 - 2 * 2) * 2)
    _report(
        abs(cb_vol - cb_expected) / cb_expected < 0.02,
        "C14 cboreHole leaves a counterbore at the top face",
        f"vol={cb_vol:.2f} expected≈{cb_expected:.2f}",
    )

    # --- C15: partial-angle revolve yields a Solid, not a Shell (S11-R1) ---
    quarter = (Workplane("XY")
               .moveTo(20, 0).lineTo(40, 0).lineTo(40, 10).lineTo(20, 10).close()
               .revolve(90, axis="Y"))
    qshape = quarter.solid()
    q_expected = 0.25 * math.pi * (40 * 40 - 20 * 20) * 10
    _report(
        qshape.ShapeType == "Solid" and qshape.isValid()
        and abs(qshape.Volume - q_expected) / q_expected < 0.02,
        "C15 revolve(90) of a closed profile is a Solid",
        f"type={qshape.ShapeType} vol={qshape.Volume:.2f} expected≈{q_expected:.2f}",
    )

    _close_all_documents()


# ---------------------------------------------------------------------------
# Part D — parametric rebuild end-to-end (P12.2)
# ---------------------------------------------------------------------------

def part_d(workdir):
    import json as _json

    repo_root = os.path.normpath(os.path.join(os.path.dirname(__file__), ".."))
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)
    from agent import tools as agent_tools

    import FreeCAD
    import Part
    print("\nPart D — parametric rebuild (P12.2)")

    _close_all_documents()
    doc = FreeCAD.newDocument("rebuild_check")
    FreeCAD.setActiveDocument("rebuild_check")

    # User-created object must survive every rebuild
    keeper = doc.addObject("Part::Feature", "Keeper")
    keeper.Label = "KeepMe"
    keeper.Shape = Part.makeBox(2, 2, 2)
    doc.recompute()

    # D1: build a hollow cup via the real execute_code path (records history)
    agent_tools.clear_persistent_vars()
    agent_tools.set_code_history([])
    code1 = (
        "OD = 40" + chr(10) + "ID = 35" + chr(10) + "H = 90" + chr(10) +
        "body = cq.Workplane('XY').circle(OD).circle(ID).extrude(H)" + chr(10) +
        "cq_show(body, 'Sleeve')"
    )
    r1 = agent_tools._tool_execute_code(_json.dumps({"code": code1}))
    bb1 = _rebuild_bbox(doc)
    _report(
        r1.startswith("OK:") and bb1 is not None
        and abs(bb1.XMax - 40) < 1e-6 and abs(bb1.ZMax - 90) < 1e-6,
        "D1 execute_code builds cup with OD=40, H=90",
        f"r1={r1.splitlines()[0][:40]!r} bb=({_f(bb1.XMax)},{_f(bb1.ZMax)})" if bb1 else "no shape",
    )

    # D2: rebuild with new parameters — geometry must change deterministically
    r2 = agent_tools.rebuild_with_params({"OD": 60, "ID": 50})
    bb2 = _rebuild_bbox(doc)
    _report(
        r2.startswith("OK:") and bb2 is not None
        and abs(bb2.XMax - 60) < 1e-6 and abs(bb2.ZMax - 90) < 1e-6,
        "D2 rebuild with OD=60 changes geometry",
        f"r2={r2.splitlines()[0][:40]!r} bb=({_f(bb2.XMax)},{_f(bb2.ZMax)})" if bb2 else "no shape",
    )

    # D3: user object survives the rebuild
    keeper_after = doc.getObject("Keeper")
    _report(
        keeper_after is keeper and abs(keeper.Shape.Volume - 8.0) < 1e-6,
        "D3 user object untouched by rebuild",
        f"present={keeper_after is not None}",
    )

    # D4: undo rolls back to the pre-rebuild state (OD=40)
    from core.snapshot import restore_latest_snapshot
    r_undo = restore_latest_snapshot()
    doc2 = FreeCAD.ActiveDocument
    bb3 = _rebuild_bbox(doc2) if doc2 is not None else None
    keeper_undo = doc2.getObject("Keeper") if doc2 is not None else None
    _report(
        r_undo.startswith("SUCCESS") and bb3 is not None
        and abs(bb3.XMax - 40) < 1e-6
        and keeper_undo is not None,
        "D4 undo restores pre-rebuild geometry (and keeper)",
        f"undo={r_undo.splitlines()[0][:30]!r} bb={_f(bb3.XMax) if bb3 else '?'} keeper={keeper_undo is not None}",
    )

    # D5: parameter store reflects the edited values after rebuild
    from core.snapshot import cleanup_all_snapshots
    agent_tools.rebuild_with_params({"OD": 60, "ID": 50})
    _report(
        agent_tools.get_param_store().get("OD") == 60
        and agent_tools.get_code_history(),
        "D5 param store + code history populated by replay",
        f"params={agent_tools.get_param_store()} steps={len(agent_tools.get_code_history())}",
    )

    # D6: a parameter defined mid-segment is extracted and replayed
    _close_all_documents()
    _mid = FreeCAD.newDocument("mid_param")
    FreeCAD.setActiveDocument("mid_param")
    agent_tools.clear_persistent_vars()
    agent_tools.set_code_history([])
    agent_tools.set_param_store({})
    code_mid = (
        "tag = 1" + chr(10)
        + "OD = 30" + chr(10)
        + "body = cq.Workplane('XY').circle(OD).extrude(10)" + chr(10)
        + "cq_show(body, 'Disk')"
    )
    r_mid = agent_tools._tool_execute_code(_json.dumps({"code": code_mid}))
    stored = agent_tools.get_param_store().get("OD")
    r_mid_rebuild = agent_tools.rebuild_with_params({"OD": 45})
    bb_mid = _rebuild_bbox(FreeCAD.getDocument("mid_param"))
    _report(
        r_mid.startswith("OK:") and stored == 30
        and r_mid_rebuild.startswith("OK:") and bb_mid is not None
        and abs(bb_mid.XMax - 45) < 1e-4,
        "D6 mid-segment OD is extracted and replayed",
        f"stored={stored} rebuild={r_mid_rebuild.splitlines()[0][:40]!r} "
        f"XMax={_f(bb_mid.XMax) if bb_mid else '?'}",
    )

    cleanup_all_snapshots()
    _close_all_documents()


def part_e(workdir):
    """App::Link assembly from two saved part documents (Phase 12.1)."""
    repo_root = os.path.normpath(os.path.join(os.path.dirname(__file__), ".."))
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)
    from agent.assembly import assemble_links

    import FreeCAD
    import Part
    print("\nPart E — assembly links (Phase 12.1)")

    _close_all_documents()
    part_a = FreeCAD.newDocument("AsmPartA")
    block = part_a.addObject("Part::Feature", "Block")
    block.Shape = Part.makeBox(10, 10, 10)
    part_b = FreeCAD.newDocument("AsmPartB")
    pin = part_b.addObject("Part::Feature", "Pin")
    pin.Shape = Part.makeCylinder(2, 20)
    part_a.recompute()
    part_b.recompute()
    # App::Link refuses a source document that has never been saved.
    part_a.saveAs(os.path.join(workdir, "AsmPartA.FCStd"))
    part_b.saveAs(os.path.join(workdir, "AsmPartB.FCStd"))
    part_a.Label = "AsmPartA"
    part_b.Label = "AsmPartB"

    asm = assemble_links("AsmDemo", [
        {"document": "AsmPartA", "object": "Block", "z": 5},
        {"document": "AsmPartB", "object": "Pin", "x": 30, "yaw": 90},
    ])
    links = [obj for obj in asm.Objects if obj.TypeId == "App::Link"]
    by_name = {obj.Name: obj for obj in links}
    block_link = by_name.get("Link_Block_1")
    pin_link = by_name.get("Link_Pin_2")
    _report(
        asm.Name == "AsmDemo" and block_link is not None and pin_link is not None
        and abs(block_link.Placement.Base.z - 5) < 1e-6
        and abs(pin_link.Placement.Base.x - 30) < 1e-6
        and block_link.LinkedObject is block
        and pin_link.LinkedObject is pin,
        "E1 assembly document links both parts at the given placement",
        f"links={sorted(by_name)}",
    )
    _close_all_documents()


def _rebuild_bbox(doc):
    shapes = [
        o.Shape for o in doc.Objects
        if getattr(o, "Name", "").startswith("cqobj_") and hasattr(o, "Shape")
    ]
    if not shapes:
        return None
    bb = shapes[0].BoundBox
    for s in shapes[1:]:
        bb.add(s.BoundBox)
    return bb


def _f(v):
    return f"{v:.2f}"


def main():
    _import_freecad()
    workdir = tempfile.mkdtemp(prefix="cadagent_verify_")
    # Isolate every part from the real user data root BEFORE any part runs:
    # Part B/D exercise SnapshotManager, whose cleanup_all_snapshots() would
    # otherwise wipe the user's actual undo snapshots. paths.data_root()
    # re-reads this env var on every call, so setting it here is enough.
    os.environ["CADAGENT_DATA_DIR"] = workdir
    try:
        part_a(workdir)
        part_b(workdir)
        part_c(workdir)
        part_d(workdir)
        part_e(workdir)
    finally:
        _close_all_documents()
        shutil.rmtree(workdir, ignore_errors=True)

    print(f"\nSummary: {RESULTS['pass']} passed, {RESULTS['fail']} failed")
    if RESULTS["fail"]:
        print("RESULT: FAIL — FreeCAD behavior assumptions or snapshot invariants changed.")
        sys.exit(1)
    print("RESULT: OK")
    sys.exit(0)


if __name__ == "__main__":
    main()
