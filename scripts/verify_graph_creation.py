"""Creation, revision and saved graph checks for verify_freecad_behavior.py."""
import json
import math
from pathlib import Path


def run_graph_checks(report, workdir):
    import FreeCAD
    import Part
    from agent import tools
    from agent.design_review import DesignReview
    from agent.design_state import capture_design
    from agent.document_edit import reviewing
    from agent.verification import measure_design
    from core.feature_plan import compile_plan, decode
    from core.snapshot import snapshot_count

    if FreeCAD.GuiUp or FreeCAD.listDocuments():
        raise RuntimeError("Use a fresh headless FreeCAD process")
    tools.clear_persistent_vars()
    tools.set_code_history([])
    tools.set_param_store({})
    doc = FreeCAD.newDocument("GraphCreation")

    def box(x, y, **params):
        return dict(params=params, nodes=[dict(id="body", op="box", size=[x, y, 6])],
                    output="body")

    def stamp():
        outputs = [(obj.ID, obj.CadAgentPlan, obj.Shape.Volume) for obj in doc.Objects]
        return doc.UndoCount, snapshot_count(), tools.get_code_history(), outputs

    def submit(review, **payload):
        with reviewing(review):
            result = tools.dispatch_tool("apply_features", json.dumps(payload))
        if getattr(result, "edited", False):
            review.on_edit(result.target)
        return result

    def reject(review, code, **payload):
        before = stamp()
        result = submit(review, **payload)
        assert getattr(result, "diagnostic", {}).get("code") == code, f"Expected {code}"
        assert stamp() == before, f"{code} changed the document, snapshots or history"

    def verify_box(length, width):
        obj, = doc.Objects
        shape = obj.Shape
        expected = Part.makeBox(length, width, 6)
        assert shape.isValid() and len(shape.Solids) == 1
        assert math.isclose(shape.Volume, length * width * 6)
        assert abs(expected.cut(shape).Volume) + abs(shape.cut(expected).Volume) < 1e-6

    def reopen(filename):
        nonlocal doc
        path = str(Path(workdir) / filename)
        doc.saveAs(path)
        FreeCAD.closeDocument(doc.Name)
        doc = None
        tools.clear_persistent_vars()
        doc = FreeCAD.openDocument(path)

    try:
        create = DesignReview("创建长36、宽14、高6的实体", measure_design, capture=capture_design)
        legacy = box(36, "$w", length=36, w=14)
        reject(create, "unused_parameter", plan=legacy)
        report(True, "New plan with an unbound parameter fails before publication or history")

        plan = box("$length", "$w", length=36, w=14)
        assert submit(create, plan=plan).edited and create.decision() == "pass"
        reject(create, "target_mismatch", changes={"w": 11})
        assert create.decision() == "pass" and len(tools.get_code_history()) == 1
        verify_box(36, 14)
        report(True, "Same-turn patch cannot invalidate accepted dimensions or enter history")

        edit = DesignReview("将宽改为11", measure_design, capture=capture_design,
                            previous=create.accepted_state())
        assert edit.guarded and edit.operation == "modify"
        # The proposed shape is correct, but the other dimension loses its driver.
        reject(edit, "lost_binding", plan=box(36, "$w", w=11))
        verify_box(36, 14)
        report(True, "Protected revision rejects a lost driver even at the correct dimensions")
        for formula in (dict(terms={"length": -1}, offset=72),
                        dict(terms={"length": 1, "w": 1}, offset=-11)):
            reject(edit, "lost_binding", plan=box(formula, "$w", length=36, w=11))
        verify_box(36, 14)
        report(True, "Equivalent dimensions cannot conceal a reversed or coupled driver")

        before = stamp()
        with reviewing(edit):
            inspected = tools.dispatch_tool("execute_code", json.dumps({"code": "print('read only')"}))
            assert inspected.startswith("OK:") and not inspected.edited
            code = "cq_show(Part.makeBox(36,11,6), 'Features')"
            rejected = tools.dispatch_tool("execute_code", json.dumps({"code": code}))
        assert rejected.startswith("FAIL: Protected") and edit.rejected["restored"] and stamp() == before
        assert "apply_features" in rejected
        verify_box(36, 14)
        report(True, "Python observation allowed and graph-erasing edit rolled back before commit")

        assert submit(edit, changes={"w": 11}).edited and edit.decision() == "pass"
        verify_box(36, 11)
        reopen("BoundGraph.FCStd")
        state = tools.get_feature_editor_state()
        assert state["plan"] == box("$length", "$w", length=36, w=11)
        fresh = DesignReview("将当前实体的宽改为18，不要增加其他孔", measure_design, capture=capture_design)
        assert fresh.guarded and fresh.operation == "modify" and fresh.live["identity"] == state["identity"]
        reject(fresh, "lost_binding", plan=box(36, 18))
        verify_box(36, 11)
        report(True, "New chat editing a reopened FCStd retains the saved drivers")
        assert tools.update_feature_parameters(state, {"length": 42}).edited
        verify_box(42, 11)
        assert len(tools.get_code_history()) == 3
        report(True, "Both drivers remain editable across a protected patch and FCStd reopen")

        # Simulate a v1 document created before unbound parameters were rejected.
        legacy = box(42, "$w", length=42, w=11)
        doc.Objects[0].CadAgentPlan = json.dumps({"version": 1, "plan": legacy})
        doc.recompute()
        reopen("LegacyGraph.FCStd")
        before = stamp()
        state = tools.get_feature_editor_state()
        assert decode(state["record"]) == state["plan"] == legacy
        assert compile_plan(legacy)[0]["size"] == [42, 11, 6] and stamp() == before
        verify_box(42, 11)
        assert tools.update_feature_parameters(state, {"w": 17}).edited
        verify_box(42, 17)
        assert tools.get_feature_editor_state()["plan"] == box(42, "$w", length=42, w=17)
        report(True, "Legacy FCStd opens unchanged and its active driver still works")

        for axis in "XYZ":
            size = [24, 28, 32]
            i = "XYZ".index(axis)
            cross = [a for a in "XYZ" if a != axis]
            origin = [9, 13, 16]
            origin[i] = -2
            positions = "、".join(f"{a}={origin['XYZ'.index(a)]}" for a in cross)
            text = f"创建单个实体。沿{axis}轴钻直径6的通孔，孔轴位于 {positions}。"
            request = DesignReview(text, measure_design, capture=capture_design)
            row, = [r for r in request.requirements.rows if r["kind"] == "bore_group"]
            assert row["through"] and row["axis"] == axis and row["diameter"] == 6
            assert row["positions"] == [{a: origin["XYZ".index(a)] for a in cross}]
            plan = dict(nodes=[
                dict(id="stock", op="box", size=size),
                dict(id="tool", op="cylinder", origin=origin, radius=3, height=size[i], axis=axis),
                dict(id="result", op="cut", left="stock", right="tool"),
            ], output="result")
            reject(request, "target_mismatch", plan=plan)
            plan["nodes"][1]["height"] += 4
            assert submit(request, plan=plan).edited
            shape = doc.Objects[0].Shape
            direction = [int(k == i) for k in range(3)]
            cutter = Part.makeCylinder(3, size[i] + 4, FreeCAD.Vector(*origin), FreeCAD.Vector(*direction))
            expected = Part.makeBox(*size).cut(cutter)
            assert shape.isValid() and len(shape.Solids) == 1
            assert abs(expected.cut(shape).Volume) + abs(shape.cut(expected).Volume) < 1e-6
            report(True, f"Axis {axis} incomplete passage rejected, through cut verified by material difference")
    except Exception as exc:
        report(False, "Graph creation checks", f"{type(exc).__name__}: {exc}")
        raise
    finally:
        if doc and doc.Name in FreeCAD.listDocuments():
            FreeCAD.closeDocument(doc.Name)
