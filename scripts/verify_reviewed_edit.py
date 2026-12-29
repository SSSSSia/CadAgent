"""Two independently driven details. Equal mass cannot certify an edit."""
from __future__ import annotations

from contextlib import nullcontext
import json
import math
from pathlib import Path
from unittest.mock import patch


def review_fixture():
    plan = dict(params={"depth": 6, "offset": 19}, nodes=[
        dict(id="blank", op="box", size=[76, 42, 18], origin=[-38, -21, 0]),
        dict(id="first", op="cylinder", axis="-Z", radius=4, height="$depth", origin=[-19, 0, 18]),
        dict(id="second", op="cylinder", axis="-Z", radius=3, height=8, origin=["$offset", 0, 18]),
        dict(id="stage", op="cut", left="blank", right="first"),
        dict(id="result", op="cut", left="stage", right="second")], output="result")
    spec = dict(version=1, requirements=[dict(kind="bore_group", axis="Z", diameter=8, count=1,
                    depth=11, through=False, positions=[dict(X=-19, Y=0)], entry=dict(side="max", value=18))],
                change=dict(operation="remove", regions=[dict(min=[-24, -5, 6], max=[-14, 5, 13])]))
    return plan, spec


def reference(depth, offset=19):
    import Part
    from FreeCAD import Vector

    return (Part.makeBox(76, 42, 18, Vector(-38, -21, 0))
            .cut(Part.makeCylinder(3, 9, Vector(offset, 0, 10)))
            .cut(Part.makeCylinder(4, depth+1, Vector(-19, 0, 18-depth))))


def verify_reviewed_edit(report):
    import FreeCAD as App
    from agent import feature_model as fm, tools
    from agent.verification import _output
    from core.contract_files import Target
    from core.contract_check import parse_spec
    from core.parameter_proposal import export_template, read_proposal
    from core.snapshot import _default_manager as manager

    assert not App.listDocuments()
    plan, spec = review_fixture()
    raw = json.dumps(spec)
    goal = Target("spec", raw.encode(), parse_spec(raw))
    doc = App.newDocument("AcceptedChange")
    doc.UndoMode = 1
    try:
        obj = fm._build(plan).publish(doc)
        state = fm.editor_state(doc)
        template = json.loads(export_template(state))
        proposed = dict(template, changes={"depth": 11})
        changes = read_proposal(state, json.dumps(proposed).encode())
        a = fm.preview_changes(state, changes)
        b = fm.preview_changes(state, {"depth": 11, "offset": 21})
        good, bad = a["draft"].expected, b["draft"].expected
        fm._confirm_geometry(reference(11), good)
        fm._confirm_geometry(reference(11, 21), bad)
        assert abs(good.Volume - bad.Volume) < 1e-7 and abs(good.Area - bad.Area) < 1e-7
        assert str(good.BoundBox) == str(bad.BoundBox)
        rejected, failed = b["draft"].review(goal)
        assert rejected is None and failed["rows"][0]["status"] == "pass"
        assert failed["rows"][1]["reason"] == "outside_regions"
        area = failed["rows"][1]["affected_component"]
        assert (area["direction"] == "added" and 15.99 < area["min_mm"][0] < 16.01
                and 19.99 < area["max_mm"][0] < 20.01 and abs(area["volume_mm3"]-94.191349) < .00001)
        full = Target.request("创建长方体，最小角点(-38,-21,0)，XYZ尺寸76×42×18。从(-19,0,18)沿-Z钻直径8、深11的盲孔。从(19,0,18)沿-Z钻直径6、深8的盲孔。")
        assert b["draft"].review(full)[1]["status"] == "mismatch"
        assert a["draft"].review(full)[1]["status"] == "verified"
        approved, accepted = a["draft"].review(goal)
        assert approved and accepted["status"] == "verified"
        expected_change = 80*math.pi
        assert abs(a["removed_volume"] - expected_change) < 1e-6 and a["added_volume"] == 0
        assert b["added_volume"] > 0 and abs(b["removed_volume"]-b["added_volume"]-expected_change) < 1e-6
        report(True, "Independent edit scope rejected a relocated second detail despite matched target, bounds, mass and area")

        def frames():
            return [entry["path"] for entry in manager._all_entries()]

        def history():
            return (list(tools.get_code_history()), frames(), doc.UndoCount, list(doc.Objects))

        before = history()
        publish = fm.Model.publish
        for trial in ("patch", "snapshot", "publish", "other_output", "unknown"):
            def tamper(model, document):
                result = publish(model, document)
                if trial == "publish":
                    result.Shape = bad.copy()
                else:
                    document.addObject("Part::Feature", "Unrelated").Shape = reference(6)
                document.recompute()
                return result

            context = nullcontext()
            if trial in ("publish", "other_output"):
                context = patch.object(fm.Model, "publish", tamper)
            elif trial == "unknown":
                context = patch("agent.parameter_review.check", return_value={"status": "unconfirmed"})
            elif trial == "snapshot":
                context = patch("core.snapshot.take_snapshot_for_doc", return_value=None)
            with context:
                patch_values = {"depth": 12} if trial == "patch" else changes
                result = tools.update_feature_parameters(state, patch_values, approval=approved)
            assert result.startswith(("FAIL", "ERROR")) and not hasattr(result, "receipt"), (trial, result[:120])
            assert before == history() and fm.editor_state(doc) == state, trial
            fm._confirm_geometry(_output(doc, obj.Name)[1], reference(6))
        report(True, "Bound edit rejected a different patch, missing undo, replaced live part, extra output and unknown check")

        result = tools.update_feature_parameters(state, changes, approval=approved)
        assert result.startswith("OK:") and result.edited and result.receipt["checks"]["status"] == "verified"
        # The preceding exercises can leave a full cross-document undo stack.
        # Require exactly one new frame, dropping only the oldest if at capacity.
        newest = manager.latest_entry()
        assert newest and newest["doc_name"] == doc.Name and newest["path"] not in before[1]
        expected = (before[1] + [newest["path"]])[-manager._max_snapshots:]
        assert frames() == expected and result.receipt["matches_preview"] is True
        report(True, f"One new frame, retained snapshot order at {len(before[1])}/{manager._max_snapshots} capacity")
        assert result.receipt["target_sha256"] == goal.checksum and result.receipt["largest_added"] == []
        assert abs(result.receipt["removed_mm3"] - expected_change) < 1e-6
        assert result.receipt["largest_removed"][0]["min_mm"] == [-23, -4, 7]
        fm._confirm_geometry(obj.Shape, reference(11))
        assert tools.update_feature_parameters(state, changes, approval=approved).startswith("ERROR")
        assert tools.dispatch_tool("undo_last", "{}").startswith("SUCCESS")
        assert frames() == expected[:-1] and list(tools.get_code_history()) == before[0]
        restored = App.ActiveDocument
        assert fm.editor_state(restored)["record"] == state["record"]
        fm._confirm_geometry(restored.Objects[0].Shape, reference(6))
        report(True, "Reviewed live edit removed exactly 80 pi mm3 and one undo restored the prior feature graph and body")
    finally:
        for name in list(App.listDocuments()):
            App.closeDocument(name)


def verify_revision_chain(report, workdir):
    """Use the production snapshot manager with a fresh ten-frame history."""
    import FreeCAD as App
    from core import snapshot

    assert not App.listDocuments()
    with patch.object(snapshot, "_default_manager", snapshot.SnapshotManager(max_snapshots=10)):
        try:
            _check_revisions(Path(workdir))
        finally:
            for name in list(App.listDocuments()):
                App.closeDocument(name)
    report(True, "Ten reviewed revisions, ten out-of-scope proposals, nine stale proposals, ten undos and two reopens")


def _check_revisions(folder):
    import FreeCAD as App
    from agent import feature_model as fm, tools
    from core.contract_check import parse_spec
    from core.contract_files import Target
    from core.parameter_proposal import StaleProposal, export_template, read_proposal
    from core.snapshot import snapshot_count

    def measure(doc, step):
        obj, = doc.Objects
        depth = depths[step]
        fm._confirm_geometry(obj.Shape, reference(depth))
        state = fm.editor_state(doc)
        assert state["record"] == records[step] and state["plan"]["params"] == dict(depth=depth, offset=19)
        assert abs(obj.Shape.Volume - (76*42*18 - math.pi*(16*depth + 9*8))) < 1e-6

    doc = App.newDocument("ReviewHistory")
    doc.UndoMode = 1
    plan, _ = review_fixture()
    fm._build(plan).publish(doc)
    original = fm.editor_state(doc)
    records = [original["record"]]
    history = list(tools.get_code_history())
    depths = [6, 11, 7.5, 10, 15, 5, 8, 6.25, 9, 13.5, 12]
    copies = {i: folder / f"Reviewed{i}.FCStd" for i in (5, 10)}
    prior = None
    for i, (old, new) in enumerate(zip(depths, depths[1:]), 1):
        state = fm.editor_state(doc)
        assert state["identity"] == original["identity"]
        measure(doc, i-1)
        if prior is not None:
            try:
                read_proposal(state, prior)
            except StaleProposal:
                pass
            else:
                raise AssertionError("Reused a proposal from another revision")
        _, spec = review_fixture()
        spec["requirements"][0]["depth"] = new
        spec["change"] = dict(operation="remove" if new > old else "add",
                              regions=[dict(min=[-24, -5, 17.9-max(old, new)], max=[-14, 5, 18.1-min(old, new)])])
        raw = json.dumps(spec)
        goal = Target("spec", raw.encode(), parse_spec(raw))
        template = json.loads(export_template(state))
        for valid in (False, True):
            values = dict(depth=new) if valid else dict(depth=new, offset=20+i/10)
            prior = json.dumps(dict(template, changes=values)).encode()
            edits = read_proposal(state, prior)
            draft = fm.preview_changes(state, edits)["draft"]
            approval, evidence = draft.review(goal)
            assert snapshot_count() == i-1
            if not valid:
                assert not approval and evidence["rows"][0]["status"] == "pass"
                assert evidence["rows"][-1]["reason"] == "outside_regions"
                continue
            assert approval and evidence["status"] == "verified"
            actual = tools.update_feature_parameters(state, edits, approval=approval)
            assert actual.edited and actual.receipt["checks"]["status"] == "verified"
            diff = actual.receipt["removed_mm3"] - actual.receipt["added_mm3"]
            assert abs(diff - (new-old)*math.pi*16) < 1e-6
            assert snapshot_count() == i and len(tools.get_code_history()) == len(history)+i
        records.append(fm.editor_state(doc)["record"])
        measure(doc, i)
        if i in copies:
            assert not copies[i].exists()
            doc.saveCopy(str(copies[i]))

    for step in reversed(range(10)):
        assert tools.dispatch_tool("undo_last", "{}").startswith("SUCCESS")
        assert len(App.listDocuments()) == 1 and snapshot_count() == step
        assert len(tools.get_code_history()) == len(history)+step
        measure(App.ActiveDocument, step)
    App.closeDocument(App.ActiveDocument.Name)
    assert list(tools.get_code_history()) == history
    for step, path in copies.items():
        reopened = App.openDocument(str(path))
        measure(reopened, step)
        App.closeDocument(reopened.Name)
