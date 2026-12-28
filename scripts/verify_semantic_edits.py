"""End-to-end local revision checks run by verify_freecad_behavior.py."""
import json
import math
from pathlib import Path


def run_semantic_checks(report, workdir):
    import FreeCAD
    import Part
    from agent import tools
    from agent.controller import AgentController
    from agent.document_edit import reviewing
    from agent.loop import AgentLoop, LoopActionKind, ToolExecution
    from core.session import ChatSession
    from core.snapshot import snapshot_count

    if FreeCAD.GuiUp or FreeCAD.listDocuments():
        raise RuntimeError("Use a fresh headless FreeCAD process")
    tools.clear_persistent_vars()
    tools.set_code_history([])
    tools.set_param_store({})
    session = ChatSession()
    doc = FreeCAD.newDocument("LocalChecks")
    plan = dict(params={"u": 36, "p": 8}, nodes=[
        dict(id="stock", op="box", size=[{"terms": {"u": 1}, "offset": 14}, "$u", 12],
             origin=[-9, 4, 6], anchor="center"),
        dict(id="seed", op="cylinder", radius={"terms": {"p": .25}}, origin=[-21, 4, -2], height=16),
        dict(id="row", op="linear_pattern", input="seed", count=3, step=[12, 0, 0]),
        dict(id="out", op="cut", left="stock", right="row"),
    ], output="out")

    def state():
        return (doc.UndoCount, snapshot_count(), list(tools.get_code_history()), len(doc.Objects),
                obj.CadAgentPlan, obj.Shape.Volume, session.design_state.copy())

    def dispatch(text, *, replace=False):
        loop = AgentLoop(AgentController(session), "")
        action = loop.start(text)
        assert action.kind == LoopActionKind.EXECUTE_TOOLS and loop.local_edit
        call, = action.tool_calls
        name, args = call["function"]["name"], call["function"]["arguments"]
        assert name == "apply_features" and not loop.tool_restriction(name, args)
        if replace:
            # Same shape and document identity, different parameter definition.
            renamed = json.loads(obj.CadAgentPlan)
            values = renamed["plan"]["params"]
            values["q"] = values.pop("p")
            renamed["plan"]["nodes"][1]["radius"]["terms"] = {"q": .25}
            obj.CadAgentPlan = json.dumps(renamed)
            doc.recompute()
        before = state()
        with reviewing(loop.review):
            result = tools.dispatch_tool(name, args)
        error = result.startswith(("ERROR", "FAIL"))
        final = loop.handle_tool_results([ToolExecution(name, args, call["id"], "", result, error)])
        assert final.kind == LoopActionKind.FINISH and loop.budget.calls == 0
        if error:
            assert not final.success and before == state()
        else:
            assert final.success and final.verified_count and loop.review.report["coverage"]["complete"]
            session.add_assistant_message({"content": final.summary})
        return result

    try:
        result = tools.dispatch_tool("apply_features", json.dumps({"plan": plan}))
        assert getattr(result, "edited", False), str(result)[:100]
        saved = str(Path(workdir) / "DriverGraph.FCStd")
        doc.saveAs(saved)
        FreeCAD.closeDocument(doc.Name)
        tools.clear_persistent_vars()
        doc = FreeCAD.openDocument(saved)
        obj, = doc.Objects
        text = "只把三个通孔的直径改为6毫米，其余保持不变。"
        result = dispatch(text, replace=True)
        assert "target changed" in result
        report(True, "Semantic change rejects a re-bound plan despite identical geometry")
        result = dispatch(text)
        assert result.edited and json.loads(obj.CadAgentPlan)["plan"]["params"] == {"q": 12, "u": 36}
        shape = obj.Shape
        assert shape.isValid() and len(shape.Solids) == 1 and len(doc.Objects) == 1
        expected = Part.makeBox(50, 36, 12, FreeCAD.Vector(-34, -14, 0))
        for x in (-21, -9, 3):
            expected = expected.cut(Part.makeCylinder(3, 14, FreeCAD.Vector(x, 4, -1)))
        assert math.isclose(shape.Volume, (50*36 - 27*math.pi)*12)
        assert abs(expected.cut(shape).Volume) + abs(shape.cut(expected).Volume) < 1e-6
        report(True, "Semantic change on reopened FCStd matches independent material in both directions")
        result = dispatch("只把宽改为40，其他保持不变")
        assert result.diagnostic["code"] == "protected_change" and "before editing" in result
        report(True, "Semantic preview rejects coupled width and length without publication or history")
    except Exception as exc:
        report(False, "Semantic edit checks", f"{type(exc).__name__}: {exc}")
        raise
    finally:
        if doc and doc.Name in FreeCAD.listDocuments():
            FreeCAD.closeDocument(doc.Name)
