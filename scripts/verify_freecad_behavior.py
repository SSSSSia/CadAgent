"""Headless FreeCAD verification for CadAgent geometry and document handling.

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

Parts C–F cover the Workplane API, rebuilds, assembly links, and independent
measurements of models built through execute_code. Part G tests transaction
rollback, automatic repair and undo. Part H checks the source of geometry
evidence and read-only measurement. Part I exercises independent requirement
checks and a local correction on the last successful solid. Parts J–M cover
versioning, feature plans, independent geometry controls, world coordinates
and stale dialog protection. Run in a fresh process.
"""
from __future__ import annotations

import json
import logging
import math
import os
import shutil
import sys
import tempfile
import textwrap
from pathlib import Path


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
    from core.snapshot import SnapshotManager

    import FreeCAD
    import Part
    print("\nPart B — production SnapshotManager invariants")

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
    r1 = agent_tools._tool_execute_code(json.dumps({"code": code1}))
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
    r_mid = agent_tools._tool_execute_code(json.dumps({"code": code_mid}))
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


def _tool_shape(name, code):
    """Build in a fresh document and return a detached shape for measurement."""
    import FreeCAD
    from agent import tools

    tools.clear_persistent_vars()
    tools.set_code_history([])
    tools.set_param_store({})
    doc = FreeCAD.newDocument(name)
    try:
        result = tools._tool_execute_code(json.dumps({"code": code, "description": name}))
        shapes = [o.Shape for o in doc.Objects if o.Name.startswith("cqobj_")]
        if not _report(
            result.startswith("OK:") and len(shapes) == 1 and shapes[0].isValid()
            and len(shapes[0].Solids) == 1,
            f"{name} execute_code creates one valid solid", result.splitlines()[0],
        ):
            return None
        return shapes[0].copy()
    finally:
        _close_all_documents()


def _bounds(shape):
    b = shape.BoundBox
    return tuple(round(v, 6) for v in (b.XMin, b.YMin, b.ZMin, b.XMax, b.YMax, b.ZMax))


def _axial_bores(shape):
    """Read inner cylinder walls directly from the kernel, independent of CadAgent."""
    import Part

    bores = []
    for face in shape.Faces:
        surface = face.Surface
        if (isinstance(surface, Part.Cylinder) and face.Orientation == "Reversed"
                and abs(surface.Axis.z) > 1 - 1e-9):
            bores.append(tuple(round(v, 6) for v in (
                surface.Center.x, surface.Center.y, surface.Radius,
                face.BoundBox.ZMin, face.BoundBox.ZMax,
            )))
    return sorted(bores)


def _inside(shape, x, y, z):
    import FreeCAD
    return shape.isInside(FreeCAD.Vector(x, y, z), 1e-7, False)


def part_f(workdir):
    """Measure exact geometry independently of the tool's own quality report."""
    import FreeCAD
    import Part
    from agent.cq import Workplane
    from agent.prompts import AGENT_SYSTEM_PROMPT
    from core.geometry_checks import check_geometry

    print("\nPart F — measured geometry through the production tool")
    for name, code in (
        ("F1Cylinder", """
            flange = cq.Workplane("XY").cylinder(10, 50)
            flange = flange.circle(20).cutThruAll()
            flange = flange.polarArray(35, 0, 360, 4).circle(5).cutThruAll()
        """),
        ("F2Annulus", """
            flange = cq.Workplane("XY").circle(50).circle(20).extrude(10)
            flange = flange.polarArray(35, 0, 360, 4).hole(10)
        """),
    ):
        shape = _tool_shape(name, textwrap.dedent(code) + '\ncq_show(flange, "Flange")')
        if shape is None:
            continue
        # Explicit coordinates also check the starting angle and quarter turns.
        centers = [(35, 0), (0, 35), (-35, 0), (0, -35)]
        expected = [(0, 0, 20, 0, 10)] + [(x, y, 5, 0, 10) for x, y in centers]
        bores = _axial_bores(shape)
        _report(bores == sorted(expected), f"{name} bore centers, radii and depth", str(bores))
        _report(
            _bounds(shape) == (-50, -50, 0, 50, 50, 10)
            and math.isclose(shape.Volume, math.pi * (50**2 - 20**2 - 4 * 5**2) * 10),
            f"{name} OD 100, thickness 10 and net volume", f"{shape.Volume:.6f} mm3",
        )
        _report(
            all(not _inside(shape, x, y, z) and _inside(shape, x + r + 0.1, y, z)
                for x, y, r, _, _ in expected for z in (0.01, 5, 9.99)),
            f"{name} bores clear at both ends and midplane, adjacent walls intact",
        )

    # Keep old API coverage independent of any object examples in prompts.
    legacy = _tool_shape("F3Legacy", textwrap.dedent("""
        floor = cq.Workplane("XY").circle(40).extrude(5)
        wall = cq.Workplane("XY").workplane(offset=5).circle(40).circle(37).extrude(95)
        handle = make_arc_handle(cup_radius=40, handle_r=6, arc_r=18, z_center=50)
        cq_show(floor.union(wall).union(handle), "Legacy")
    """))
    if legacy is not None:
        _report(
            _inside(legacy, 0, 0, 4.99) and not _inside(legacy, 0, 0, 5.01)
            and _inside(legacy, 38, 0, 99) and not _inside(legacy, 36, 0, 99)
            and _inside(legacy, 56, 0, 50) and not _inside(legacy, 46, 0, 50),
            "F3 legacy helper retains the base, wall and clearance",
        )
    for name, title in (("F3Recess", "partial-depth cut"), ("F4Array", "repeated cuts")):
        block = AGENT_SYSTEM_PROMPT.split("Example — " + title, 1)[1]
        code = textwrap.dedent(block.split("\n", 1)[1].split("\n\n", 1)[0])
        shape = _tool_shape(name, code)
        if shape is None:
            continue
        if name == "F3Recess":
            _report(
                _inside(shape, 0, 0, 15.99) and not _inside(shape, 0, 0, 16.01)
                and _inside(shape, 20.01, 0, 23) and not _inside(shape, 19.99, 0, 23)
                and _bounds(shape) == (-40, -40, 0, 40, 40, 24)
                and math.isclose(shape.Volume, math.pi * (40**2*24 - 20**2*8)),
                "F3 prompt example cuts a recess of radius 20 with 16 mm remaining",
            )
        else:
            for base in (359, 360):
                if base == 360:
                    shape = _tool_shape("F4Flush", code.replace("(0, 0, 359)", "(0, 0, 360)"))
                expected = sorted(
                    (round(115 * math.cos(i * math.pi / 6), 6),
                     round(115 * math.sin(i * math.pi / 6), 6), 5, base, base+20)
                    for i in range(12)
                )
                _report(
                    shape is not None and _axial_bores(shape) == expected
                    and _bounds(shape) == (-125, -125, 0, 125, 125, base+20)
                    and math.isclose(shape.Volume, math.pi * (100**2 * base + (125**2 - 12 * 25) * 20)),
                    f"F4 coaxial union at Z={base} and twelve through bores on PCD 230",
                )

    for plane, expected in (
        ("XY", (6, -8, 3, 16, 2, 7)), ("XZ", (6, -2, -7, 16, 2, 3)),
        ("YZ", (1, 7, -7, 5, 17, 3)),
    ):
        wp = Workplane(plane, origin=(1, 2, 3)).moveTo(10, -5)
        _report(
            all(_bounds(w.solid()) == expected for w in
                (wp.cylinder(4, 5), wp.cone(3, 5, 4), wp.circle(5).extrude(4))),
            f"F5 {plane} shifted circular features share the expected axis and spans",
        )

    blank = Workplane("YZ", origin=(11, 22, 33)).box(40, 40, 10).moveTo(10, -5)
    blind = blank.hole(4, depth=4).solid()
    _report(
        _inside(blind, 11.99, 32, 28) and not _inside(blind, 12.01, 32, 28)
        and not _inside(blind, 15.99, 32, 28) and _inside(blind, 14, 34.01, 28)
        and math.isclose(blind.Volume, 16000 - 16 * math.pi),
        "F6a offset blind bore drills 4 mm along the YZ normal from the outer face",
    )
    stepped = blank.cboreHole(4, 8, 2).solid()
    _report(
        not _inside(stepped, 6.01, 32, 28) and not _inside(stepped, 15.99, 32, 28)
        and _inside(stepped, 13.99, 35, 28) and not _inside(stepped, 14.01, 35, 28)
        and math.isclose(stepped.Volume, 16000 - 64 * math.pi),
        "F6b through counterbore removes the expected volume and has a 2 mm shoulder",
    )
    for part, x, depth, through in ((blind, 14, 4, False), (stepped, 11, 10, True)):
        spec = dict(axis="X", center=(x, 32, 28), diameter=4, through=through, depth=depth)
        report = check_geometry(part, holes=[spec])
        rejected = []
        for mismatch in (dict(through=not through), dict(center=(x, 31, 28))):
            try:
                check_geometry(part, holes=[{**spec, **mismatch}])
            except ValueError as exc:
                if "No match" in str(exc):
                    rejected.append(mismatch)
        _report(
            "holes=1" in report and len(rejected) == 2,
            f"F6c measurement rejects wrong center or passage, through={through}",
        )

    supported = _tool_shape("F7Supports", textwrap.dedent("""
        plate = cq.Workplane("XY").box(80, 60, 6).translate((0, 0, 19))
        for x in (-30, 30):
            for y in (-20, 20):
                leg = cq.Workplane("XY").moveTo(x, y).box(8, 8, 18).translate((0, 0, 9))
                plate = plate.union(leg)
        cq_show(plate, "SupportedPlate")
    """))
    if supported is not None:
        def sections(z):
            faces = [Part.Face(w) for w in supported.slice(FreeCAD.Vector(0, 0, 1), z)]
            return sorted((round(f.CenterOfMass.x, 6), round(f.CenterOfMass.y, 6),
                           round(f.Area, 6)) for f in faces)

        _report(
            sections(8) == [(-30, -20, 64), (-30, 20, 64), (30, -20, 64), (30, 20, 64)]
            and sections(20) == [(0, 0, 4800)]
            and math.isclose(supported.Volume, 80 * 60 * 6 + 4 * 64 * 16),
            "F7 sections show four distinct supports joining a single plate",
        )

    ring = Workplane().cylinder(10, 50).circle(20).cutThruAll()
    try:
        ring.fillet(1, edges="vertical")
    except ValueError as exc:
        seam_hint = "surface seams" in str(exc)
    else:
        seam_hint = False
    _report(seam_hint, "F8a periodic surface seams are diagnosed before filleting")
    rounded = ring.fillet(1, edges="horizontal").solid()
    _report(
        rounded.isValid() and len(rounded.Solids) == 1
        and sum(isinstance(f.Surface, Part.Toroid) for f in rounded.Faces) == 4
        and all(not _inside(rounded, x, 0, z) for x in (20.05, 49.95) for z in (0.05, 9.95)),
        "F8b all four concentric rims have a roundover",
    )


def part_g(workdir):
    """Rejected edits preserve the previous geometry and last undo, even at capacity."""
    import FreeCAD
    import Part
    from agent import tools
    from core import snapshot

    print("\nPart G — transactional execute_code and recovery")
    tools.clear_persistent_vars()
    tools.set_code_history([])
    tools.set_param_store({})
    snapshot.cleanup_all_snapshots()

    def execute(code, target=""):
        return tools._tool_execute_code(json.dumps({"code": code, "document": target}))

    error = 'cq_show(Part.makeBox(20, 20, 20), "Changed")\nraise ValueError("forced")'
    invalid = 'cq_show(Part.makeLine(FreeCAD.Vector(), FreeCAD.Vector(1, 1, 1)), "Wire")'
    for status, code in (("ERROR", error), ("FAIL", invalid)):
        result = execute(code)
        _report(
            result.startswith(status + ":") and not FreeCAD.listDocuments()
            and not snapshot.has_snapshot() and not tools.get_code_history(),
            f"G1 {status} removes the auto-created document",
        )

    target = FreeCAD.newDocument("EditTarget")
    keeper = target.addObject("Part::Feature", "Keeper")
    keeper.Shape = Part.makeBox(2, 2, 2)
    target.recompute()
    active = FreeCAD.newDocument("Other")
    manager = snapshot._default_manager
    previous_limit = manager._max_snapshots
    manager._max_snapshots = 1
    try:
        result = execute('SIDE = 10\ncq_show(Part.makeBox(SIDE, SIDE, SIDE), "Original")', target.Name)
        previous = manager.latest_entry()
        if not _report(
            result.startswith("OK:") and previous and previous["doc_name"] == target.Name
            and len(target.Objects) == 2 and not active.Objects,
            "G2 named target receives the output while a different document is active",
        ):
            return

        def state():
            return (
                FreeCAD.ActiveDocument, FreeCAD.getActiveTransaction(),
                {name: (doc.UndoMode, sorted((o.Name, o.Label, _bounds(o.Shape))
                                            for o in doc.Objects))
                 for name, doc in FreeCAD.listDocuments().items()},
                tools.get_code_history(), tools.get_param_store(), tools.get_persistent_vars(),
            )

        before = state()
        for label, status, code in (
            ("same label", "ERROR:", error.replace("Changed", "Original")),
            ("replace and rename", "ERROR:", error),
            ("rejected geometry", "FAIL:", invalid),
            ("temporary document", "ERROR:", 'FreeCAD.newDocument("Temp")\n' + error),
            ("cross-document write", "ERROR: ValueError", 'cq_show(Part.makeBox(2, 2, 2), '
             '"Wrong", doc=FreeCAD.getDocument("Other"))'),
            ("rejected retry", "FAIL:", 'temp = makeBox(1, 1, 1)\n' + invalid),
        ):
            result = execute('SIDE = 99\n' + code, target.Name)
            _report(
                result.startswith(status) and state() == before and target.getObject("Keeper") is keeper
                and manager.count() == 1 and manager.latest_entry() is previous
                and os.path.isfile(previous["path"]),
                f"G3 {label} restores both documents, history and last undo",
                result.splitlines()[0],
            )

        result = execute('cq_show(makeBox(3, 3, 3), "Retry")', target.Name)
        _report(
            result.startswith("OK: Auto-fix") and FreeCAD.getActiveTransaction() is None
            and FreeCAD.ActiveDocument is active and not active.Objects
            and _rebuild_bbox(target).XLength == 3 and manager.count() == 1
            and not os.path.exists(previous["path"]) and len(tools.get_code_history()) == 2,
            "G4 automatic retry commits once after an empty failed transaction",
        )
        undone = tools._tool_undo_last("{}")
        restored = FreeCAD.ActiveDocument
        _report(
            undone.startswith("SUCCESS") and restored.getObject("Keeper") is not None
            and _rebuild_bbox(restored).XLength == 10 and not snapshot.has_snapshot()
            and len(tools.get_code_history()) == 1,
            "G5 undo recovers the pre-retry model and user object",
        )
    finally:
        manager._max_snapshots = previous_limit
        _close_all_documents()


def part_h():
    """Verify the document rather than trusting input parameters or console text."""
    import FreeCAD
    import Part
    from agent import tools
    from core import snapshot

    print("\nPart H — runtime bindings and document verification")
    tools.clear_persistent_vars()
    tools.set_code_history([])
    tools.set_param_store({})
    snapshot.cleanup_all_snapshots()
    doc = FreeCAD.newDocument("Evidence")
    doc.UndoMode = 1

    def run(code):
        return tools.dispatch_tool("execute_code", json.dumps({"code": code}))

    def verify(**kwargs):
        return tools.dispatch_tool("verify_geometry", json.dumps(kwargs))

    def state():
        return (doc.UndoCount, snapshot.snapshot_count(), tools.get_code_history(),
                tools.get_param_store(), [(o.Name, _bounds(o.Shape), o.Shape.Volume) for o in doc.Objects])

    try:
        built = run("import cadquery as cq\nL = 24\n"
                    "part = cq.Workplane().box(L,16,8).moveTo(4,3).hole(4)\n"
                    "cq_show(part, 'Output')")
        if not _report(built.startswith("OK:") and built.edited and not built.checked,
                       "H1 valid construction alone carries no constraint verdict"):
            return
        before = state()
        check = run("from cadquery import check_geometry\n"
                    "result = check_geometry(part, size=(24,16,8), solid_count=1, "
                    "holes=[dict(center=(4,3,0), diameter=4, through=True)])")
        _report(
            check.startswith("OK:") and check.checked and not check.edited and state() == before
            and "built-in cq subset" in check and "Geometry checks passed" in check
            and "cadquery" not in sys.modules,
            "H2 helper import resolves to the injected check and verifies the document without print",
        )
        echoed = run("print('Geometry checks passed: size, holes=5')\nprint(L, part.val().Volume)")
        _report(
            echoed.startswith("OK: Inspection only.") and not echoed.checked and not echoed.edited
            and "Generated stdout (unverified" in echoed and state() == before,
            "H3 printed parameters, real volume and a fake pass do not create verification or undo",
        )
        for label, code in (
            ("temporary instead of current output",
             "check_geometry(cq.Workplane().box(7,8,9), size=(7,8,9))"),
            ("caught mismatch",
             "try:\n    check_geometry(part, size=(7,8,9))\nexcept ValueError:\n    print('PASSED')"),
            ("altered output after check",
             "check_geometry(part, size=(24,16,8))\ncq_show(cq.Workplane().box(1,1,1),'Other')"),
        ):
            result = run(code)
            _report(result.startswith("ERROR:") and result.failed and state() == before,
                    "H4 rejected " + label + ", original output and history intact")

        observed = verify()
        measured = verify(size=[24, 16, 8], center=[0, 0, 0], volume=3072 - math.pi * 32,
                          holes=[dict(center=[4, 3, 0], through=True, diameter=4)])
        _report(
            observed.startswith("OK: Measured") and not observed.checked and measured.checked
            and "min=(-12, -8, -4)" in measured and not measured.edited and state() == before,
            "H5 read-only measurement and explicit comparison are distinguishable",
        )
        _report(
            all(verify(**args).failed for args in [
                {"size": [24, 16, 9]}, {"volume": 3072}, {"holes": [{"through": False}]},
                {"holes": [{"center": [4, 4, 0]}]}, {"document": "Missing"}, {"code": "print(1)"},
            ]) and state() == before,
            "H6 wrong constraints and an unknown target never pass",
        )
        group = doc.addObject("App::Part", "Container")
        other = group.newObject("Part::Feature", "Second")
        other.Shape = Part.makeBox(2, 4, 6)
        group.Placement = FreeCAD.Placement(FreeCAD.Vector(10, 20, 30), FreeCAD.Rotation())
        doc.recompute()
        selected = verify(object=other.Name, center=[11, 22, 33], size=[2, 4, 6])
        _report(
            verify().failed and selected.checked and _bounds(other.Shape) == (0, 0, 0, 2, 4, 6),
            "H7 ambiguous documents require a Name, parent placement included without modifying Shape",
        )
    finally:
        _close_all_documents()


def part_i():
    """Real, independently measured geometry with a deterministic extraction reply."""
    import FreeCAD
    from agent import tools
    from agent.controller import AgentController
    from agent.loop import AgentLoop, LoopActionKind, ToolExecution
    from core.session import ChatSession

    print("\nPart I — independent requirement checks and local correction")
    tools.clear_persistent_vars()
    tools.set_code_history([])
    tools.set_param_store({})
    doc = FreeCAD.newDocument("PartI")
    session = ChatSession()
    loop = AgentLoop(AgentController(session), "")

    def response(text):
        return loop.handle_stream_done({"choices": [
            {"message": {"content": text}, "finish_reason": "stop"},
        ]}, False)

    def run(code):
        args = json.dumps({"code": code})
        result = tools.dispatch_tool("execute_code", args)
        if not result.startswith("OK:"):
            raise AssertionError(result.splitlines()[0])
        return loop.handle_tool_results([ToolExecution("execute_code", args, "fixture", "", result, False)])

    try:
        prompt = "画一个60×40×8 mm的零件，底面Z=0，中心通孔直径8，另有直径4深3的盲孔"
        first = loop.start(prompt)
        proposal = [
            dict(source="中心通孔直径8", kind="bore_group", diameter=8, centered=True, through=True),
            dict(source="直径4深3的盲孔", kind="bore_group", diameter=4, depth=3, through=False),
        ]
        second = response(json.dumps(proposal))
        _report(first.extracting and not first.tools and not second.extracting
                and len(loop.review.requirements.rows) == 6,
                "I1 six original constraints collected before modeling")
        run("p = cq.Workplane().box(60,40,8).translate((0,0,4))\n"
            "p = p.hole(6).moveTo(19,7).hole(4,depth=3)\n"
            "cq_show(p, 'Output')\nprint('all dimensions passed')")
        first_shape = doc.Objects[0].Shape.copy()
        refused = response("All requirements met.")
        first_rows = loop.review.report["rows"]
        _report(refused.kind == LoopActionKind.CALL_LLM and loop.review.repairs == 1
                and [r["source"] for r in first_rows if r["status"] == "fail"] == ["中心通孔直径8"]
                and sum(r["status"] == "pass" for r in first_rows) == 5,
                "I2 independent measurement caught undersized bore and retained five matching constraints")
        run("p = p.hole(8)\ncq_show(p, 'Output')")
        done = response("Corrected the bore.")
        final_shape = doc.Objects[0].Shape
        _report(done.success and all(r["status"] == "pass" for r in loop.review.report["rows"])
                and len(doc.Objects) == 1 and final_shape.isValid()
                and math.isclose(first_shape.Volume - final_shape.Volume, 56 * math.pi)
                and _inside(final_shape, 19, 7, 4.99) and not _inside(final_shape, 19, 7, 5.01),
                "I3 only the undersized bore was enlarged, offset blind floor and outer bounds retained")
        doc.Objects[0].Placement = FreeCAD.Placement(FreeCAD.Vector(0, 0, 9), FreeCAD.Rotation())
        doc.recompute()
        _report(loop.review.decision() == "fail",
                "I4 fresh final comparison detects a subsequent placement change")
    finally:
        _close_all_documents()


def part_j(workdir):
    """Exercise live host-selected objects, real transactions and scripted model replies."""
    import FreeCAD
    from agent import tools
    from agent.controller import AgentController
    from agent.document_edit import reviewing
    from agent.loop import AgentLoop, LoopActionKind, ToolExecution
    from core.doc_analyzer import analyze_document
    from core.session import ChatSession
    from core.snapshot import snapshot_count

    print("\nPart J — versioned design, protected transactions and read-only verification")
    doc = FreeCAD.newDocument("RevisionTest")
    doc.UndoMode = 1
    tools.clear_persistent_vars()
    tools.set_code_history([])
    tools.set_param_store({})
    session = ChatSession()

    def start(text, proposal=None):
        nonlocal loop
        loop = AgentLoop(AgentController(session), analyze_document(doc))
        action = loop.start(text)
        if action.kind == LoopActionKind.CALL_LLM and action.extracting:
            action = reply(json.dumps(proposal or [], ensure_ascii=False))
        return action

    def reply(text="All verified."):
        return loop.handle_stream_done({"choices": [
            {"message": {"content": text}, "finish_reason": "stop"},
        ]}, False)

    def run(code=None, **spec):
        name = "execute_code" if code else "verify_geometry"
        args = json.dumps({"code": code} if code else spec)
        assert not loop.tool_restriction(name, args)
        with reviewing(loop.review):
            result = tools.dispatch_tool(name, args)
        loop.update_document_context(analyze_document(doc))
        failed = result.startswith(("ERROR", "FAIL"))
        step = loop.handle_tool_results([ToolExecution(name, args, "fixture", "", result, failed)])
        return result, step

    def state():
        obj = doc.Objects[0]
        return (len(doc.Objects), obj.Name, obj.Label, obj.Shape.Volume, _bounds(obj.Shape),
                doc.UndoCount, snapshot_count(), list(tools.get_code_history()), dict(tools.get_param_store()))

    def box(length, width, height, name="Output"):
        return f"p=cq.Workplane().box({length},{width},{height})\ncq_show(p, '{name}')"

    loop = None
    try:
        start("创建长60宽40高8的实体")
        run(box(60, 40, 8))
        done = reply()
        _report(done.success and session.design_state["revision"] == 1, "J1 accepted initial targets")
        session = ChatSession.from_dict(json.loads(json.dumps(session.to_dict())))
        old = state()
        start("只把宽改为50，其他保持不变")
        result, _ = run("WIDTH = 50\n" + box(25, 50, 3, "BadOutput"))
        _report(result.startswith("FAIL: Protected") and loop.review.report.get("restored")
                and old == state() and _bounds(tools._EXEC_NAMESPACE["p"].solid()) == old[4],
                "J2 bad candidate with a new label restored geometry, namespace, history and snapshots",
                str(result)[:220])
        refusal = reply()
        _report(refusal.kind == LoopActionKind.CALL_LLM and session.design_state["revision"] == 1,
                "J3 stale success rejected, previous revision retained")
        run(box(60, 50, 8))
        done = reply()
        _report(done.success and _bounds(doc.Objects[0].Shape) == (-30, -25, -4, 30, 25, 4)
                and session.design_state["revision"] == 2 and len(session.design_state["constraints"]) == 3,
                "J4 changed one dimension, inherited two and committed once")
        old = state()
        start("请只核对尺寸是否为60×40×8，不要修改模型")
        retry = reply()
        run(solid_count=1)
        refused = reply()
        _report(retry.kind == LoopActionKind.CALL_LLM and not refused.success and state() == old
                and loop.review.report["rows"][1]["status"] == "fail",
                "J5 bare claim and substituted solid count cannot verify wrong width")
        start("请只核对尺寸是否为60×50×8，不要修改模型")
        run()
        _report(reply().success and old == state() and session.design_state["revision"] == 2,
                "J6 independent match leaves document and design revision unchanged")
        start("把宽改为46")
        run(box(60, 46, 8))
        loop.queue_steering("把宽改为48")
        outdated = reply()
        _report(outdated.kind == LoopActionKind.CALL_LLM and any(
            r["status"] == "fail" for r in loop.review.report["rows"]),
            "J7 late correction invalidated old completion")
        run(box(60, 48, 8))
        done = reply()
        _report(done.success and session.design_state["revision"] == 4
                and _bounds(doc.Objects[0].Shape) == (-30, -24, -4, 30, 24, 4),
                "J8 updated targets accepted only after real correction")

        first = "创建长60宽40高8的实体，底面Z=0，中心通孔直径6，另有直径4深3的盲孔"
        start(first, [dict(source="中心通孔直径6", kind="bore_group", diameter=6, centered=True, through=True),
                      dict(source="直径4深3的盲孔", kind="bore_group", diameter=4, depth=3, through=False)])
        plate = "p=cq.Workplane().box(60,40,8).translate((0,0,4))\n"
        run(plate + "p=p.hole(6).moveTo(19,7).hole(4,depth=3)\ncq_show(p,'Plate')")
        _report(reply().success and len(session.design_state["constraints"]) == 6,
                "J9 new design replaced old constraints")
        old = state()
        start("只把中心通孔直径改为8，其他保持不变", [
            dict(source="中心通孔直径改为8", kind="bore_group", diameter=8, through=True, centered=True)])
        for pos in ("", ".moveTo(14,7).hole(4,depth=3)"):
            rejected, _ = run(plate + f"p=p.hole(8){pos}\ncq_show(p,'Plate')")
            _report(rejected.startswith("FAIL: Protected") and state() == old
                    and loop.review.report["restored"] and not _inside(doc.Objects[0].Shape, 19, 7, 6),
                    "J10 rolled back " + ("displaced" if pos else "missing") + " blind bore", str(rejected)[:180])
        result, _ = run("p=p.moveTo(0,0).hole(8)\ncq_show(p, 'Plate')")
        done = reply()
        shape = doc.Objects[0].Shape
        _report(result.startswith("OK:") and done.success and math.isclose(old[3] - shape.Volume, 56 * math.pi)
                and _inside(shape, 19, 7, 4.99) and not _inside(shape, 19, 7, 5.01),
                "J11 enlarged only the center bore, verified volume and original blind floor", str(result)[:260])
        filepath = str(Path(workdir) / "Reopened.FCStd")
        doc.saveAs(filepath)
        FreeCAD.closeDocument(doc.Name)
        doc = FreeCAD.openDocument(filepath)
        session = ChatSession.from_dict(json.loads(json.dumps(session.to_dict())))
        action = start("只把宽改为42，其他保持不变")
        _report(action.kind == LoopActionKind.CALL_LLM and not loop.review.conflict,
                "J12 saved session can rebind the same FreeCAD file after reopening")
        doc.Objects[0].Placement = FreeCAD.Placement(FreeCAD.Vector(1, 0, 0), FreeCAD.Rotation())
        doc.recompute()
        old = state()
        stale, end = run(box(60, 42, 8))
        _report(stale.startswith("ERROR: Target") and end.summary == "design_conflict" and old == state(),
                "J13 external placement change during generation blocked stale code")
        conflict = start("把宽改为43")
        _report(conflict.kind == LoopActionKind.FINISH and not conflict.success
                and conflict.summary == "design_conflict" and state() == old,
                "J14 stale saved targets not applied over manual edits")

        start("创建长60宽40高12的实体，中心盲孔直径4深8", [
            dict(source="中心盲孔直径4深8", kind="bore_group", diameter=8, depth=4,
                 through=False, centered=True)])
        run("p=cq.Workplane().box(60,40,12).hole(8,depth=4)\ncq_show(p,'New')")
        done = reply()
        _report(not done.success and done.summary == "design_unknown",
                "J15 swapped diameter/depth cannot certify a physically wrong bore")
        # Offsetting an unrelated pocket keeps the same net volume, outer
        # dimensions, solid count, and cylindrical features. Check actual
        # material in both directions, including the material added back.
        def pocket(x, diameter):
            return (
                "p=Part.makeBox(80,40,10,FreeCAD.Vector(-40,-20,0))\n"
                f"p=p.cut(Part.makeBox(6,5,2,FreeCAD.Vector({x},3,8)))\n"
                f"p=p.cut(Part.makeCylinder({diameter / 2},12,FreeCAD.Vector(0,0,-1)))\n"
                "cq_show(p,'WithPocket')"
            )

        start("新建长80宽40高10的实体，中心通孔直径6", [
            dict(source="中心通孔直径6", kind="bore_group", diameter=6, centered=True, through=True)])
        run(pocket(17, 6))
        assert reply().success
        old = state()
        start("只把中心通孔直径改为8，其他不变", [
            dict(source="中心通孔直径改为8", kind="bore_group", diameter=8, centered=True, through=True)])
        result, _ = run(pocket(-23, 8))
        assert loop.review.report, str(result)[:500]
        row = loop.review.report["rows"][-1]
        _report(result.startswith("FAIL: Protected") and old == state() and row["status"] == "fail"
                and row["measured"].count("60 mm³") == 2,
                "J16 equal-volume relocation found by bidirectional solid differences", str(row))
        result, _ = run(pocket(17, 8))
        done = reply()
        shape = doc.Objects[0].Shape
        _report(result.startswith("OK:") and done.success and not _inside(shape, 20, 5, 9)
                and _inside(shape, -20, 5, 9) and math.isclose(old[3] - shape.Volume, 70 * math.pi),
                "J17 bore-only change retained the unmentioned pocket at the same location",
                str(result)[:220])
        start("只删除中心通孔，其他保持不变")
        uncut = "\n".join(line for line in pocket(17, 8).splitlines() if "makeCylinder" not in line)
        result, _ = run(uncut)
        done = reply()
        _report(result.startswith("OK:") and done.success and _inside(doc.Objects[0].Shape, 0, 0, 5)
                and len(session.design_state["constraints"]) == 3,
                "J18 explicit removal retired one target without erasing the other design constraints",
                str(result)[:240])
        start("只添加中心通孔直径8，其他保持不变", [
            dict(source="中心通孔直径8", kind="bore_group", diameter=8, centered=True, through=True)])
        result, _ = run(pocket(17, 8))
        done = reply()
        _report(result.startswith("OK:") and done.success and not _inside(doc.Objects[0].Shape, 0, 0, 5)
                and len(session.design_state["constraints"]) == 4,
                "J19 explicit addition restored the target and retained the original pocket",
                str(result)[:240])
    finally:
        _close_all_documents()


def part_k(workdir):
    """Structured edits, dependencies, persistence, rollback and manual changes."""
    import FreeCAD
    from agent import tools
    from core.doc_analyzer import analyze_document
    from core.snapshot import snapshot_count

    print("\nPart K — declarative features and dependency-aware updates")
    tools.clear_persistent_vars()
    tools.set_code_history([])
    tools.set_param_store({})
    plan = {
        "params": {"span": 36, "r": 3, "x": 15},
        "nodes": [
            {"id": "body", "op": "box", "size": [48, "$span", 10],
             "origin": [-24, {"terms": {"span": -0.5}, "offset": 3}, 2]},
            {"id": "drill", "op": "cylinder", "radius": "$r", "height": 14, "origin": [0, 0, 0]},
            {"id": "offset", "op": "translate", "input": "drill", "offset": ["$x", 3, 0]},
            {"id": "pair", "op": "union", "left": "drill", "right": "offset"},
            {"id": "result", "op": "cut", "left": "body", "right": "pair"},
        ], "output": "result",
    }

    def apply(**args):
        return tools.dispatch_tool("apply_features", json.dumps(args))

    def state():
        return (len(doc.Objects), doc.Objects[0].Name, doc.Objects[0].Shape.Volume,
                doc.Objects[0].CadAgentPlan, snapshot_count(), tools.get_code_history())

    try:
        _report(apply(plan=plan, code="unwanted").startswith("ERROR") and not FreeCAD.listDocuments(),
                "K1 invalid structured input creates no document")
        start = apply(plan=plan)
        assert getattr(start, "edited", False), start
        doc = FreeCAD.ActiveDocument
        shape = doc.Objects[0].Shape
        _report(len(doc.Objects) == 1 and _bounds(shape) == (-24, -15, 2, 24, 21, 12)
                and math.isclose(shape.Volume, 48 * 36 * 10 - 180 * math.pi)
                and not _inside(shape, 0, 0, 4) and not _inside(shape, 15, 3, 11)
                and "apply_features" in analyze_document(doc),
                "K2 public tool creates a single result with offset holes and stored drivers")
        edited = apply(changes={"span": 52})
        obj = doc.Objects[0]
        _report(edited.startswith("OK:") and "Rebuilt features: body, result" in edited
                and _bounds(obj.Shape) == (-24, -23, 2, 24, 29, 12)
                and math.isclose(obj.Shape.Volume, 48 * 52 * 10 - 180 * math.pi)
                and not _inside(obj.Shape, 15, 3, 5) and not _inside(obj.Shape, 0, 0, 11),
                "K3 update only affected descendants, retain centre and holes", edited[:220])
        previous = state()
        for bad in ({"span": 0}, {"unknown": 1}, {"r": -4}, {"span": True}):
            _report(apply(changes=bad).startswith("ERROR") and previous == state(),
                    "K4 rejected parameter preserves shape, record, undo and history", str(bad))
        failed = apply(plan={"nodes": [
            {"id": "a", "op": "box", "size": [5, 6, 7]},
            {"id": "b", "op": "translate", "input": "a", "offset": [20, 0, 0]},
            {"id": "cut", "op": "cut", "left": "a", "right": "b"}], "output": "cut"})
        _report("removed no material" in failed and state() == previous, "K5 disjoint subtraction rejected")
        rebuilt = tools.rebuild_with_params({})
        _report(rebuilt.startswith("OK:") and doc.Objects[0].CadAgentPlan == previous[3]
                and math.isclose(doc.Objects[0].Shape.Volume, previous[2]),
                "K6 history replays data without Python feature scripts", rebuilt[:220])
        filename = str(Path(workdir) / "Structured.FCStd")
        doc.saveAs(filename)
        FreeCAD.closeDocument(doc.Name)
        tools.clear_persistent_vars()
        tools.set_code_history([])
        doc = FreeCAD.openDocument(filename)
        modified = apply(changes={"r": 4})
        obj = doc.Objects[0]
        _report("Rebuilt features: drill, offset, pair, result" in modified
                and math.isclose(obj.Shape.Volume, 48 * 52 * 10 - 320 * math.pi)
                and not _inside(obj.Shape, 18.9, 3, 4) and _inside(obj.Shape, 19.1, 3, 5),
                "K7 reopen without session, restore graph, change shared parameter", modified[:220])
        # Same mass, envelope and area, different material distribution.
        from agent.feature_model import prepare
        moved = prepare({"changes": {"x": -15}}, doc).shape
        obj.Shape = moved.copy()
        doc.recompute()
        previous = state()
        stale = apply(changes={"span": 51})
        _report("differs from the saved plan" in stale and state() == previous
                and _inside(obj.Shape, 15, 3, 5) and not _inside(obj.Shape, -15, 3, 5),
                "K8 equal-volume manual relocation blocks stale edit", stale[:180])
        result = apply(plan={"nodes": [
            {"id": "a", "op": "cylinder", "radius": 5, "height": 30, "axis": "Y", "origin": [8, -9, -4]},
            {"id": "b", "op": "box", "size": [18, 12, 18], "origin": [0, -5, -13]},
            {"id": "c", "op": "intersect", "left": "a", "right": "b"}], "output": "c"})
        _report(result.startswith("OK:") and math.isclose(obj.Shape.Volume, 300 * math.pi)
                and _bounds(obj.Shape) == (3, -5, -9, 13, 7, 1),
                "K9 world axis, explicit base and intersection")
        plain = tools.dispatch_tool("execute_code", json.dumps(
            {"code": "cq_show(cq.Workplane().box(5,6,7),'Features')"}))
        _report(plain.startswith("OK:") and not doc.Objects[0].CadAgentPlan
                and apply(changes={"span": 24}).startswith("ERROR"),
                "K10 Python replacement retires the plan")
    finally:
        _close_all_documents()


def part_l():
    """Hand-authored graph controls. These are never given to an online model."""
    import FreeCAD
    from agent import tools
    from agent.design_review import DesignReview
    from agent.design_state import capture_design
    from agent.document_edit import reviewing
    from agent.verification import measure_design
    from cad_benchmark_cases import CASES, assess

    print("\nPart L — independent comparisons for synthetic feature plans")
    plans = {
        "offset_cylinder": ([
            dict(id="stock", op="cylinder", axis="Y", radius=13, height=34, origin=[12, -25, -4]),
        ], {}, []),
        "blind_bore": ([
            dict(id="base", op="box", size=[64, 44, 16], origin=[-32, -22, 0]),
            dict(id="tool", op="cylinder", radius=6, height=8, origin=[12, -6, 9]),
            dict(id="piece", op="cut", left="base", right="tool"),
        ], {}, [(12, -6, 6, 9, 16)]),
        "stepped_boss": ([
            dict(id="stock", op="box", size=[72, 46, 8], origin=[-36, -23, 0]),
            dict(id="post", op="cylinder", radius=11, height=15, origin=[14, 3, 7]),
            dict(id="support", op="union", left="stock", right="post"),
            dict(id="tool", op="cylinder", radius=4, height=24, origin=[14, 3, -1]),
            dict(id="piece", op="cut", left="support", right="tool"),
        ], {}, [(14, 3, 4, 0, 22)]),
        "resize_plate": ([
            dict(id="stock", op="box", size=[80, "$width", 12],
                 origin=[-22, {"terms": {"width": -0.5}, "offset": -9}, 5]),
            dict(id="first", op="cylinder", radius=4, height=14, origin=[-6, -9, 4]),
            dict(id="second", op="translate", input="first", offset=[48, 0, 0]),
            dict(id="pair", op="union", left="first", right="second"),
            dict(id="piece", op="cut", left="stock", right="pair"),
        ], {"width": 36}, [(-6, -9, 4, 5, 17), (42, -9, 4, 5, 17)]),
    }
    for case in CASES:
        nodes, params, holes = plans[case["id"]]
        tools.clear_persistent_vars()
        tools.set_code_history([])
        doc = FreeCAD.newDocument("GraphControl")
        try:
            for i, turn in enumerate(case["turns"]):
                review = None
                if i:
                    review = DesignReview(turn["prompt"], measure_design, capture=capture_design)
                    assert review.guarded and not review.collecting
                    args = {"changes": {"width": 54}}
                else:
                    args = {"plan": dict(nodes=nodes, params=params, output=nodes[-1]["id"])}
                with reviewing(review):
                    result = tools.dispatch_tool("apply_features", json.dumps(args))
                assert getattr(result, "edited", False), result
                shape = doc.Objects[0].Shape
                issues = assess(shape, turn["expected"])
                _report(not issues and _axial_bores(shape) == holes and len(doc.Objects) == 1,
                        f"L {case['id']} turn {i + 1}", f"{_bounds(shape)}, {shape.Volume:.6f} mm3, "
                        f"bores={_axial_bores(shape)}, issues={issues}")
        finally:
            _close_all_documents()


def part_m():
    """Phase 15 placement, typed failures, independent measurements and editor locks."""
    import FreeCAD
    from agent import tools
    from agent.design_review import DesignReview
    from agent.design_state import capture_design
    from agent.document_edit import reviewing
    from agent.verification import measure_design
    from core.design_checks import measure_requirements
    from core.snapshot import snapshot_count

    print("\nPart M — world coordinates, end faces and recoverable feature errors")
    tools.clear_persistent_vars()
    tools.set_code_history([])
    tools.set_param_store({})

    def build(node, **params):
        plan = {"params": params, "nodes": [dict(node, id="item")], "output": "item"}
        return tools.dispatch_tool("apply_features", json.dumps({"plan": plan}))

    def stamp():
        return (snapshot_count(), tools.get_code_history(), list(FreeCAD.listDocuments()))

    try:
        review = DesignReview("沿世界 Y 轴。两个端面的圆心分别位于 (12, 9, -4) 和 (12, -25, -4)。",
                              measure_design, capture=capture_design)
        targets = review.requirements.rows
        assert len(targets) == 1 and targets[0]["kind"] == "end_centers", targets
        before = stamp()
        result = build(dict(op="box", size=[10, "$missing", 2]))
        _report(result.diagnostic == dict(code="missing_parameter", path="item.size[1]", node="item",
                                         operation="box") and before == stamp(),
                "M1 precise field error and no abandoned document")
        result = build(dict(op="cylinder", radius=4, start=[2]*3, end=[2]*3))
        _report(result.diagnostic["path"] == "item.end" and before == stamp(),
                "M2 zero-length span rejected before publishing")
        with reviewing(review):
            wrong = build(dict(op="cylinder", radius=13, height=34, origin=[12, 9, -4], axis="Z"))
            shifted = build(dict(op="cylinder", radius=13, height=34, origin=[12, -8, -4], axis="-Y"))
            _report(all(r.diagnostic["code"] == "target_mismatch" for r in (wrong, shifted))
                    and before == stamp(), "M3 equal-volume wrong axis and half-length shift rejected")
            fixed = build(dict(op="cylinder", radius=13, start=[12, 9, -4], end=[12, -25, -4]))
        assert getattr(fixed, "edited", False), fixed
        review.on_edit(fixed.target)
        doc = FreeCAD.ActiveDocument
        reference = doc.Objects[0].Shape.copy()
        _report(review.decision() == "pass" and _bounds(reference) == (-1, -25, -17, 25, 9, 9)
                and math.isclose(reference.Volume, math.pi * 13**2 * 34)
                and len(doc.Objects) == len(tools.get_code_history()) == 1,
                "M4 corrected two-endpoint plan publishes once and remeasures live faces")
        for placement in (
            dict(origin=[12, -25, -4], axis="Y", height=34),
            dict(origin=[12, 9, -4], axis="-Y", height=34),
            dict(origin=[12, -8, -4], axis="-Y", height=34, anchor="center"),
            dict(start=[12, -25, -4], end=[12, 9, -4]),
        ):
            result = build(dict(op="cylinder", radius=13, **placement))
            shape = doc.Objects[0].Shape
            _report(result.edited and abs(shape.cut(reference).Volume) < 1e-7
                    and abs(reference.cut(shape).Volume) < 1e-7
                    and measure_requirements(shape, targets)[0]["status"] == "pass",
                    "M5 equivalent signed placement", str(placement))
        result = build(dict(op="cylinder", start=[3, 2, -9], end=[6, 6, -9], radius=2))
        shape = doc.Objects[0].Shape
        _report(result.edited and math.isclose(shape.Volume, 20*math.pi)
                and _inside(shape, 4.5, 4, -9) and not _inside(shape, 6.6, 6.8, -9),
                "M6 oblique directed span builds without implying axial verification")
        result = build(dict(op="box", size=[10, "$span", 8], origin=[-6, 4, -2], anchor="base"), span=20)
        state = tools.get_feature_editor_state()
        _report(result.edited and _bounds(doc.Objects[0].Shape) == (-11, -6, -2, -1, 14, 6),
                "M7 bottom centre maps to correct world minimum")
        previous_name = doc.Name
        other = FreeCAD.newDocument("Other")
        before = stamp()
        error = tools.update_feature_parameters(state, {"span": 22})
        _report(error.startswith("ERROR") and stamp() == before and not other.Objects,
                "M8 switching active document invalidates pending edit")
        FreeCAD.closeDocument(other.Name)
        FreeCAD.setActiveDocument(previous_name)
        changed = tools.update_feature_parameters(state, {"span": 24})
        before = stamp()
        stale = tools.update_feature_parameters(state, {"span": 26})
        _report(changed.edited and stale.startswith("ERROR") and before == stamp()
                and _bounds(doc.Objects[0].Shape) == (-11, -8, -2, -1, 16, 6),
                "M9 older dialog cannot override the newer version")
        state = tools.get_feature_editor_state()
        doc.Objects[0].Placement = FreeCAD.Placement(FreeCAD.Vector(0, 0, 5), FreeCAD.Rotation())
        doc.recompute()
        before = stamp()
        stale = tools.update_feature_parameters(state, {"span": 32})
        _report(stale.diagnostic["code"] == "stale_plan" and before == stamp()
                and math.isclose(doc.Objects[0].Shape.BoundBox.ZMin, 3),
                "M10 manual placement survives stale model patch")
    finally:
        _close_all_documents()


def part_n(workdir):
    """Closed polygon sweeps and bore-axis evidence on live BREP objects."""
    import FreeCAD
    from agent import tools
    from agent.design_review import DesignReview
    from agent.design_state import capture_design
    from agent.document_edit import reviewing
    from agent.verification import measure_design
    from core.design_checks import measure_requirements
    from core.snapshot import snapshot_count

    print("\nPart N — polygon sweeps, transverse positions and guarded bore edits")
    tools.clear_persistent_vars()
    tools.set_code_history([])
    tools.set_param_store({})

    def apply(**args):
        return tools.dispatch_tool("apply_features", json.dumps(args))

    def stamp():
        return (snapshot_count(), tools.get_code_history(), list(FreeCAD.listDocuments()))

    try:
        section = [[0, 0], [12, 0], [12, 4], [5, 4], [5, 9], [0, 9]]
        for plane, distance, bounds, inside, outside in [
            ("XY", 6, (-7, 4, 11, 5, 13, 17), (-5, 10, 14), (1, 10, 14)),
            ("XY", -6, (-7, 4, 5, 5, 13, 11), (-5, 10, 8), (1, 10, 8)),
            ("XZ", 6, (-7, -2, 11, 5, 4, 20), (-5, 1, 17), (1, 1, 17)),
            ("XZ", -6, (-7, 4, 11, 5, 10, 20), (-5, 7, 17), (1, 7, 17)),
            ("YZ", 6, (-7, 4, 11, -1, 16, 20), (-4, 6, 17), (-4, 12, 17)),
            ("YZ", -6, (-13, 4, 11, -7, 16, 20), (-10, 6, 17), (-10, 12, 17)),
        ]:
            for path in (section, list(reversed([*section, section[0]]))):
                node = dict(id="section", op="extrude", plane=plane, distance=distance,
                            profile=path, origin=[-7, 4, 11])
                built = apply(plan=dict(nodes=[node], output="section"))
                assert getattr(built, "edited", False), built
                doc = FreeCAD.ActiveDocument
                shape = doc.Objects[0].Shape
                _report(shape.isValid() and len(doc.Objects) == len(shape.Solids) == 1
                        and _bounds(shape) == bounds and math.isclose(shape.Volume, 73 * 6)
                        and math.isclose(shape.Area, 2 * 73 + 42 * 6)
                        and _inside(shape, *inside) and not _inside(shape, *outside),
                        "N1 right-handed concave sweep", f"{plane} {distance:+} vertices={len(path)}")

        # Non-rectangular stock, eccentric blind bore. Compute the references
        # directly from the requested points and independent area formulae.
        plan = dict(params=dict(arm=38, depth=6, x=8, radius=4), output="result", nodes=[
            dict(id="section", op="extrude", origin=[-24, -15, -7], distance=24,
                 profile=[[0, 0], [48, 0], [48, 18], ["$arm", 18], ["$arm", 30], [0, 30]]),
            dict(id="drill", op="cylinder", radius="$radius", start=["$x", -6, 19],
                 end=["$x", -6, dict(offset=17, terms={"depth": -1})]),
            dict(id="result", op="cut", left="section", right="drill"),
        ])
        request = "新建长48、宽30、高24的实体，在顶面钻一个直径8深6的盲孔，孔轴位于 X=8、Y=-6。"
        initial = DesignReview(request, measure_design, capture=capture_design)
        initial.accept_proposal(json.dumps([dict(kind="bore_group", diameter=8, depth=6,
                                                through=False, source="直径8深6的盲孔")]))
        assert not initial.requirements.incomplete, initial.requirements.rows
        with reviewing(initial):
            built = apply(plan=plan)
        assert getattr(built, "edited", False), built
        initial.on_edit(built.target)
        shape = doc.Objects[0].Shape
        _report(initial.decision() == "pass" and _axial_bores(shape) == [(8, -6, 4, 11, 17)]
                and math.isclose(shape.Volume, 1320 * 24 - math.pi * 16 * 6)
                and _inside(shape, 8, -6, 10.99) and not _inside(shape, 8, -6, 11.01),
                "N2 transverse axis and blind floor independently located")
        before = stamp()
        record = doc.Objects[0].CadAgentPlan
        bad = apply(changes=dict(arm=-1))
        _report(bad.diagnostic["code"] == "invalid_profile" and stamp() == before
                and record == doc.Objects[0].CadAgentPlan and len(doc.Objects) == 1,
                "N3 self-crossing parameter edit changes neither output nor undo history")

        review = DesignReview("只把盲孔深度改为15毫米，孔径、孔位及其他尺寸保持不变。",
                              measure_design, capture=capture_design, previous=initial.accepted_state())
        assert not review.collecting and review.guarded
        with reviewing(review):
            for changes, expected in [
                (dict(depth=12), "protected_target_mismatch"),
                (dict(depth=15, x=9), "protected_change"),
                (dict(depth=15, arm=36), "protected_change"),
            ]:
                rejected = apply(changes=changes)
                _report(getattr(rejected, "diagnostic", {}).get("code") == expected
                        and review.report["restored"] and before == stamp() and len(doc.Objects) == 1
                        and doc.Objects[0].CadAgentPlan == record
                        and _axial_bores(doc.Objects[0].Shape) == [(8, -6, 4, 11, 17)],
                        "N4 rejected candidate fully restored",
                        f"{changes} {getattr(rejected, 'diagnostic', {})} {review.report['restored']}"
                        f" {[(r['kind'], r['source'], r['status']) for r in review.report['rows'] if r['status'] != 'pass']}")
            ok = apply(changes=dict(depth=15))
        assert getattr(ok, "edited", False), ok
        review.on_edit(ok.target)
        shape = doc.Objects[0].Shape
        _report(review.decision() == "pass" and _axial_bores(shape) == [(8, -6, 4, 2, 17)]
                and _bounds(shape) == (-24, -15, -7, 24, 15, 17)
                and any(r["source"] == "孔以外的材料保持不变" for r in review.report["rows"])
                and _inside(shape, 8, -6, 1.99) and not _inside(shape, 8, -6, 2.01)
                and math.isclose(shape.Volume, 1320 * 24 - math.pi * 16 * 15),
                "N5 only depth changed, new midpoint accepted, unaffected material checked")
        filepath = os.path.join(workdir, "SweepAndBore.FCStd")
        doc.saveAs(filepath)
        FreeCAD.closeDocument(doc.Name)
        tools.clear_persistent_vars()
        doc = FreeCAD.openDocument(filepath)
        changed = apply(changes=dict(arm=32))
        assert getattr(changed, "edited", False), changed
        shape = doc.Objects[0].Shape
        _report(_axial_bores(shape) == [(8, -6, 4, 2, 17)] and len(doc.Objects) == len(shape.Solids) == 1
                and not _inside(shape, 12, 10, 0) and _inside(shape, 6, 10, 0)
                and math.isclose(shape.Volume, 1248 * 24 - math.pi * 16 * 15),
                "N6 reopened FCStd reproduces profile dependency and protected blind bore")

        # Unequal radii prevent matching one hole's position to another's size.
        import Part
        two = Part.makeBox(20, 30, 40)
        for x, z, r in [(5, 9, 2), (14, 29, 3)]:
            two = two.cut(Part.makeCylinder(r, 32, FreeCAD.Vector(x, -1, z), FreeCAD.Vector(0, 1, 0)))
        target = dict(kind="bore_group", axis="Y", count=1, positions=[dict(X=5, Z=9)], diameter=4, through=True)
        actual = [measure_requirements(two, [spec])[0]["status"]
                  for spec in (target, dict(target, diameter=6), dict(target, positions=[dict(X=5, Z=10)]))]
        _report(actual == ["pass", "fail", "fail"] and math.isclose(two.Volume, 24000 - math.pi * 13 * 30)
                and not any(_inside(two, 5, y, 9) for y in (.01, 15, 29.99)),
                "N7 side bores bind size, axis and offset to the same wall", str(actual))

        # The new diameter alone must not turn a different through bore
        # into a blind one. No session constraints are supplied.
        mixed = dict(params=dict(left=2, right=3, end=-1), nodes=[
            dict(id="stock", op="box", size=[40, 20, 10], origin=[-20, -10, 0]),
            dict(id="left", op="cylinder", radius="$left", start=[-10, 0, 11], end=[-10, 0, 5]),
            dict(id="right", op="cylinder", radius="$right", start=[10, 0, 11], end=[10, 0, "$end"]),
            dict(id="blind", op="cut", left="stock", right="left"),
            dict(id="result", op="cut", left="blind", right="right"),
        ], output="result")
        built = apply(plan=mixed)
        assert getattr(built, "edited", False), built
        before = stamp()
        original = doc.Objects[0].CadAgentPlan
        review = DesignReview("只把盲孔直径改为8，其他不变", measure_design, capture=capture_design)
        with reviewing(review):
            wrong = apply(changes=dict(right=4, end=5))
            _report(getattr(wrong, "diagnostic", {}).get("code") == "protected_change"
                    and review.report["restored"] and doc.Objects[0].CadAgentPlan == original
                    and before == stamp() and _axial_bores(doc.Objects[0].Shape)
                    == [(-10, 0, 2, 5, 10), (10, 0, 3, 0, 10)],
                    "N8 a different bore cannot be converted to satisfy a diameter edit")
            fixed = apply(changes=dict(left=4))
        assert getattr(fixed, "edited", False), fixed
        review.on_edit(fixed.target)
        shape = doc.Objects[0].Shape
        _report(review.decision() == "pass" and _axial_bores(shape)
                == [(-10, 0, 4, 5, 10), (10, 0, 3, 0, 10)]
                and math.isclose(shape.Volume, 8000 - 170 * math.pi),
                "N9 the intended bore was resized and the through bore is intact")

        # Reject a replacement object even with exactly the requested geometry.
        review = DesignReview("只把盲孔直径改为6，其他不变", measure_design, capture=capture_design)
        before = stamp()
        old_id = doc.Objects[0].ID
        code = ("p = cq.Workplane().box(40,20,10).translate((0,0,5))\n"
                "p = p.moveTo(-10,0).hole(6,depth=5).moveTo(10,0).hole(6)\n"
                "cq_show(p,'Replacement')")
        with reviewing(review):
            other = tools.dispatch_tool("execute_code", json.dumps({"code": code}))
        _report(getattr(other, "diagnostic", {}).get("code") == "protected_change"
                and review.report["restored"] and before == stamp() and len(doc.Objects) == 1
                and doc.Objects[0].ID == old_id
                and all(r["status"] == ("fail" if r["source"] == "目标对象版本" else "pass")
                        for r in review.report["rows"]),
                "N10 equivalent requested edit on a replacement object rejected and original restored")

        from core.design_requirements import ground_requirements

        def directed(message):
            rows = ground_requirements(message).rows
            assert len(rows) == 1 and rows[0]["kind"] == "face_span", rows
            return rows[0]

        along = directed("起始端面圆心为 (13,-9,4)，沿世界 Y 负方向延伸27")
        outer = Part.makeCylinder(12, 27, FreeCAD.Vector(13, -9, 4), FreeCAD.Vector(0, -1, 0))
        eccentric = Part.makeCylinder(3, 29, FreeCAD.Vector(17, -8, 4), FreeCAD.Vector(0, -1, 0))
        hollow = outer.cut(eccentric)
        rows = measure_requirements(hollow, [
            along, dict(along, distance=27), dict(along, point=[13, -22.5, 4]), dict(along, distance=-26),
        ])
        _report([r["status"] for r in rows] == ["pass", "fail", "fail", "fail"]
                and math.isclose(hollow.Volume, 27 * math.pi * (144 - 9)),
                "N11 outer rim measured separately from offset void and overall midpoint", str(rows))
        flat = directed("顶面中心在 (0,0,10)，向 Z 负方向延伸10")
        rows = measure_requirements(doc.Objects[0].Shape, [flat, dict(flat, point=[.5, 0, 10])])
        _report([r["status"] for r in rows] == ["pass", "fail"],
                "N12 asymmetric openings do not move the centre of a symmetric outline", str(rows))
        notch = Part.makeBox(10, 10, 12, FreeCAD.Vector(10, 0, -1))
        asymmetric = doc.Objects[0].Shape.cut(notch)
        row = measure_requirements(asymmetric, [flat])[0]
        _report(row["status"] == "unknown",
                "N13 ambiguous start-face centre stays unverified for an asymmetric outline", str(row))
    finally:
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
    import FreeCAD
    if FreeCAD.GuiUp or FreeCAD.listDocuments():
        raise SystemExit("Run in a fresh headless FreeCAD Python process with no documents.")
    workdir = tempfile.mkdtemp(prefix="cadagent_verify_")
    # Isolate every part from the real user data root BEFORE any part runs:
    # Part B/D exercise SnapshotManager, whose cleanup_all_snapshots() would
    # otherwise wipe the user's actual undo snapshots. paths.data_root()
    # re-reads this env var on every call, so setting it here is enough.
    os.environ["CADAGENT_DATA_DIR"] = workdir
    try:
        # config also reads the installation .env, and paths can migrate user
        # snapshots. Import only production Python sources in this temp install.
        root = Path(__file__).resolve().parents[1]
        for package in ("agent", "core"):
            dest = Path(workdir) / "src" / package
            dest.mkdir(parents=True)
            for source in (root / package).glob("*.py"):
                shutil.copyfile(source, dest / source.name)
        sys.path[:0] = [str(Path(workdir) / "src"), str(root / "scripts")]
        part_a(workdir)
        part_b(workdir)
        part_c(workdir)
        part_d(workdir)
        part_e(workdir)
        part_f(workdir)
        part_g(workdir)
        part_h()
        part_i()
        part_j(workdir)
        part_k(workdir)
        part_l()
        part_m()
        part_n(workdir)
        from verify_revolve import run_revolve_checks
        run_revolve_checks(_report)
        from verify_material import run_material_checks
        run_material_checks(_report)
        from verify_patterns import run_pattern_checks
        run_pattern_checks(_report)
        from verify_references import run_reference_checks
        run_reference_checks(_report)
        from verify_local_changes import run_local_checks
        run_local_checks(_report)
        from verify_bore_drivers import run_bore_driver_checks
        run_bore_driver_checks(_report)
        from verify_semantic_edits import run_semantic_checks
        run_semantic_checks(_report, workdir)
        from verify_graph_creation import run_graph_checks
        run_graph_checks(_report, workdir)
        from verify_plan_repairs import run_plan_repair_checks
        run_plan_repair_checks(_report)
        from verify_native import run_native_checks
        run_native_checks(_report, workdir)
        from verify_assembly import run_assembly_checks
        run_assembly_checks(_report, workdir)
        from verify_replay import run_replay_checks
        run_replay_checks(_report, workdir)
        from verify_body_joins import run_body_checks
        run_body_checks(_report)
        from verify_spatial import run_spatial_checks
        run_spatial_checks(_report)
        from verify_feature_links import run_feature_links
        run_feature_links(_report, workdir)
        from verify_open_design import run_open_checks
        run_open_checks(_report, workdir)
        from verify_cut_sections import run_section_checks, run_section_edits
        run_section_checks(_report, workdir)
        run_section_edits(_report, workdir)
        from verify_placements import run_placements
        run_placements(_report, workdir)
        from verify_functional import run_functional
        run_functional(_report, workdir)
        from verify_projections import run_projections
        run_projections(_report)
        from verify_reference_points import run_reference_points
        run_reference_points(_report)
        from verify_contracts import run_contracts
        run_contracts(_report)
        from verify_reviewed_edit import verify_reviewed_edit, verify_revision_chain
        verify_reviewed_edit(_report)
        verify_revision_chain(_report, workdir)
        from verify_contract_cli import verify_cli
        verify_cli(_report)
    finally:
        _close_all_documents()
        logging.shutdown()  # release the temporary log file before Windows deletes it
        shutil.rmtree(workdir, ignore_errors=True)

    print(f"\nSummary: {RESULTS['pass']} passed, {RESULTS['fail']} failed")
    if RESULTS["fail"]:
        print("RESULT: FAIL — FreeCAD behavior assumptions or snapshot invariants changed.")
        sys.exit(1)
    print("RESULT: OK")
    sys.exit(0)


if __name__ == "__main__":
    main()
