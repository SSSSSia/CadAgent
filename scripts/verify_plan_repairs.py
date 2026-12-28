"""Kernel cross-checks for conservative plan envelopes and unpublished repairs."""
from __future__ import annotations

from itertools import product
import json
import math


def run_plan_repair_checks(report):
    import FreeCAD
    import Part
    from agent import tools
    from agent.design_review import DesignReview
    from agent.design_state import capture_design
    from agent.document_edit import reviewing
    from agent.feature_drafts import DraftStore
    from agent.feature_model import _build, _confirm_geometry
    from agent.verification import measure_design
    from core.feature_plan import compile_plan, decode
    from core.plan_preflight import preflight
    from core.snapshot import snapshot_count

    def verify_envelope(nodes):
        plan = dict(nodes=nodes, output=nodes[-1]["id"])
        bounds = preflight(compile_plan(plan))
        model = _build(plan)
        for name, env in bounds.items():
            shape = model.shapes[name]
            box = shape.optimalBoundingBox(False, False)
            for i, axis in enumerate("XYZ"):
                lo, hi = getattr(box, axis + "Min"), getattr(box, axis + "Max")
                assert env.lo[i] - 1e-6 <= lo and hi <= env.hi[i] + 1e-6, (name, axis, env, box)
                if env.tight[i]:
                    assert abs(lo - env.lo[i]) < 1e-6 and abs(hi - env.hi[i]) < 1e-6, (name, axis, env, box)

    for plane, axis, angle in product(("XY", "XZ", "YZ"), ("U", "V"), (70, -145, 255, -360)):
        verify_envelope([dict(id="a", op="revolve", plane=plane, angle=angle, axis=axis,
                              profile=[[-3, -4], [-5, -7], [-7, -6], [-7, -2]], origin=[-3, 4, 8])])
    report(True, "Preflight extrema match OCC for 24 oriented, signed revolutions")
    for plane in ("XY", "XZ", "YZ"):
        for distance in (-6, 12):
            verify_envelope([dict(id="a", op="extrude", plane=plane, distance=distance,
                                  profile=[[-8, -2], [7, 3], [3, 10]], origin=[1, -5, 8])])
    verify_envelope([dict(id="bar", op="cylinder", radius=3, start=[3, -6, 8], end=[18, 5, -2])])
    report(True, "Plane and oblique projection match six extrusions and a tilted cylinder")
    for axis in ("X", "-Y", "Z"):
        for sweep in (-137, 360):
            verify_envelope([dict(id="a", op="box", origin=[-15, 20, 26], size=[2, 4, 3]),
                             dict(id="p", op="polar_pattern", input="a", origin=[-3, 2, 1],
                                  axis=axis, angle=sweep, count=5),
                             dict(id="b", op="translate", input="p", offset=[2, 3, -4])])
    report(True, "Transformed polar envelopes enclose full and partial OCC patterns about three axes")

    if FreeCAD.listDocuments():
        raise RuntimeError("Use a fresh, isolated document")
    tools.clear_persistent_vars()
    tools.set_code_history([])
    tools.set_param_store({})
    doc = FreeCAD.newDocument("DraftExamples")
    drafts = DraftStore()
    request = ("新建长方体，最小角点 (-18,-13,0)，尺寸为40×32×10。"
               "沿 Z 方向钻直径6的通孔，孔轴位于 X=3、Y=1。")
    review = DesignReview(request, measure_design, capture=capture_design)
    plan = dict(params={"radius": 2}, nodes=[
        dict(id="stock", op="box", origin=[-18, -13, 0], size=[40, 32, 10]),
        dict(id="bit", op="cylinder", radius="$radius", height=14, origin=[0, 0, -2]),
        dict(id="tool", op="translate", input="bit", offset=[3, 1, 0]),
        dict(id="end", op="cut", left="stock", right="tool")], output="end")

    def apply(**payload):
        with reviewing(review, drafts):
            return tools.dispatch_tool("apply_features", json.dumps(payload))

    def stamp():
        return len(doc.Objects), doc.UndoCount, snapshot_count(), list(tools.get_code_history())

    try:
        before = stamp()
        failure = apply(plan=plan)
        assert failure.diagnostic["code"] == "target_mismatch" and failure.repair_base == drafts.base
        original = drafts.base
        assert original and before == stamp()
        denied = apply(repair=dict(base=original, edits=[dict(node="stock", path="op", value="cut")]))
        assert denied.diagnostic["code"] == "invalid_repair" and before == stamp()
        second = apply(repair=dict(base=original, params={"radius": 2.5}))
        assert second.diagnostic["code"] == "target_mismatch" and second.repair_base != original
        assert apply(repair=dict(base=original, params={"radius": 3})).diagnostic["code"] == "stale_repair"
        assert before == stamp()
        result = apply(repair=dict(base=second.repair_base, params={"radius": 3}))
        assert getattr(result, "edited", False) and not drafts.base
        assert "Rebuilt features: bit, tool, end" in str(result)
        assert len(doc.Objects) == len(tools.get_code_history()) == 1
        graph = decode(doc.Objects[0].CadAgentPlan)
        assert graph == dict(plan, params={"radius": 3})
        live = doc.Objects[0].Shape
        _confirm_geometry(live, _build(graph).shape)
        expected = Part.makeBox(40, 32, 10, FreeCAD.Vector(-18, -13, 0)).cut(
            Part.makeCylinder(3, 12, FreeCAD.Vector(3, 1, -1)))
        _confirm_geometry(live, expected)
        assert math.isclose(live.Volume, 12800 - math.pi*90)
        review.on_edit(result.target)
        assert review.decision() == "pass"
        report(True, "Two draft repairs reuse the stock, reject expired ids and commit one verified graph")

        # An interrupted edit must not survive a document change, a manual
        # alteration to the stored graph or a shifted BREP with the same mass.
        for mutation in ("other_document", "edited_record", "placement"):
            review = DesignReview(request, measure_design, capture=capture_design)
            first = apply(plan=plan)
            assert first.repair_base
            old = doc.Objects[0].CadAgentPlan
            if mutation == "other_document":
                other = FreeCAD.newDocument("Other")
            elif mutation == "edited_record":
                doc.Objects[0].CadAgentPlan = old + " "
            else:
                doc.Objects[0].Placement = FreeCAD.Placement(FreeCAD.Vector(1, 0, 0), FreeCAD.Rotation())
            doc.recompute()
            before = stamp()
            rejected = apply(repair=dict(base=first.repair_base, params={"radius": 3}))
            assert rejected.diagnostic["code"] == "stale_repair" and not drafts.base
            assert stamp() == before
            if mutation == "other_document":
                assert not other.Objects
                FreeCAD.closeDocument(other.Name)
                FreeCAD.setActiveDocument(doc.Name)
            elif mutation == "edited_record":
                assert doc.Objects[0].CadAgentPlan == old + " "
                doc.Objects[0].CadAgentPlan = old
            else:
                assert doc.Objects[0].Placement.Base.x == 1
            doc.recompute()
            report(True, "Pending repair invalidated on " + mutation)
    finally:
        for name in list(FreeCAD.listDocuments()):
            FreeCAD.closeDocument(name)
