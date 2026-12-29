"""Spatial verification controls. Run only via the fresh, isolated FreeCAD test harness."""
from __future__ import annotations

import json
import math


def run_spatial_checks(report):
    import FreeCAD as App
    import Part
    from FreeCAD import Vector
    from core.spatial_checks import measure_checks

    if App.listDocuments():
        raise RuntimeError("Use a fresh test document")

    def readings(shape, *specs, count=1):
        # Negative controls deliberately combine mutually exclusive hypotheses.
        return measure_checks(shape, [{"kind": "solids", "count": count}, *specs])

    def expect(shape, statuses, *specs, count=1):
        rows = readings(shape, *specs, count=count)
        assert [row["status"] for row in rows] == statuses.split(), rows
        return rows

    block = Part.makeBox(20, 20, 20)
    sealed = block.cut(Part.makeBox(14, 14, 14, Vector(3, 3, 3)))
    cavity = dict(kind="sealed_void", at=[10, 10, 10], radius=6)
    for axis in ("+X", "-X", "+Y", "-Y", "+Z", "-Z"):
        i = "XYZ".index(axis[1])
        positive = axis[0] == "+"
        sizes, start = [14]*3, [3]*3
        sizes[i], start[i] = 18, 3 if positive else -1
        opened = block.cut(Part.makeBox(*sizes, Vector(*start)))
        opposite = [10, 10, 10]
        opposite[i] = 1 if positive else 19
        clear = dict(kind="opening", at=[10, 10, 10], radius=6, axis=axis)
        wrong = dict(clear, axis=("-" if positive else "+") + axis[1])
        kept = dict(kind="filled", at=opposite, radius=0.9)
        rows = expect(opened, "pass pass fail fail pass", clear, wrong, cavity, kept)
        assert math.isclose(rows[1]["measured"]["path_clearance"], 7, abs_tol=1e-7)
        assert rows[2]["measured"]["path_clearance"] < 1e-7
        assert math.isclose(opened.Volume, 4668, abs_tol=1e-6)
        expect(sealed, "pass fail pass", clear, cavity)
        walls = [s + d for d in "XYZ" for s in "+-" if s + d != axis]
        section = dict(kind="sections", at=[10, 10, 10], material=walls, clear=[axis])
        result = expect(opened, "pass pass fail", section, dict(section, material=[axis], clear=walls))
        lengths = result[1]["measured"]["material_lengths"]
        assert all(abs(lengths[k] - 3) < 1e-7 for k in walls) and lengths[axis] == 0
        expect(sealed, "pass fail", section)
        expect(block, "pass fail", section)
        report(True, "Spatial opening " + axis + " vs reversed, equal volume and sealed complement")

    vent = sealed.cut(Part.makeCylinder(.7, 6, Vector(5, 5, 16)))
    expect(vent, "pass fail pass", cavity, dict(kind="void", at=[10, 10, 10], radius=6))
    report(True, "Off-axis vent defeats sealed-cavity claim even away from the probe")
    # Same central point and radius. A thin eccentric intrusion is missed
    # by checking the central line, but intersects the full swept ball.
    tunnel = block.cut(Part.makeCylinder(5, 18, Vector(10, 10, 3)))
    lip = Part.makeBox(4, 2, .5, Vector(12, 9, 17))
    partial = tunnel.fuse(lip)
    wide = dict(kind="opening", at=[10, 10, 10], radius=4, axis="+Z")
    rows = expect(partial, "pass fail pass", wide, dict(wide, radius=1.8))
    assert abs(rows[1]["measured"]["path_clearance"] - 2) < 1e-6
    expect(tunnel, "pass fail fail fail", dict(wide, at=[30, 10, 10]), dict(wide, radius=5.1),
           dict(kind="filled", at=[10, 10, 2], radius=1.25))
    report(True, "Swept clearance detects a thin lip, overlarge sphere and out-of-bounds witness")

    start = [10, 10, 3.1]
    direction = dict(kind="opening", at=start, axis="+Z")
    point = dict(kind="void", at=start)
    material = dict(kind="filled", at=[10, 10, 2.9])
    expect(tunnel, "pass pass fail pass fail pass fail fail", direction, dict(direction, radius=.5),
           point, dict(point, radius=.5), material, dict(material, radius=.5), dict(point, at=[10, 10, 3]))
    report(True, "A point is not dimensional evidence; explicit clearances and boundary contact still fail")

    a = Part.makeBox(6, 8, 10, Vector(-8, -4, -5))
    b = Part.makeBox(6, 8, 10, Vector(2, -4, -5))
    pair = Part.makeCompound([a, b])
    joined = a.fuse(b).fuse(Part.makeBox(6, 2, 2, Vector(-3, -1, -1)))
    connect = dict(kind="connected", at=[-5, 0, 0], to=[5, 0, 0], radius=1)
    gap = dict(connect, kind="separated", gap=4)
    free = dict(kind="void", at=[0, 0, 0], radius=1)
    expect(pair, "pass fail pass fail pass fail", connect, gap, dict(gap, gap=3), free,
           dict(wide, at=[0, 0, 0], radius=1), count=2)
    expect(joined, "pass pass fail fail", connect, free, dict(connect, to=[0, 3, 0]))
    expect(pair, "fail fail", connect)
    report(True, "Component ownership, distinct solids, distance and gap material verified on same envelope")

    rays = dict(kind="sections", at=[0, 0, 0], material=["+X", "-X"], clear=["+Z", "-Z"])
    expect(pair, "pass pass", rays, count=2)
    expect(joined, "pass fail", rays)
    # A line along a face counts neither as pierced material nor a clear ray.
    edge = dict(rays, at=[0, 4, 0], material=["+X"], clear=[])
    cover = Part.makeCompound([a, b, Part.makeBox(2, 1, 3, Vector(-1, 6, 0))])
    expect(cover, "pass fail fail", edge, dict(edge, material=[], clear=["+X"]), count=3)
    report(True, "Qualitative sections across six directions, disjoint solids and tangent contacts")

    translated = joined.copy()
    translated.translate(Vector(70, 40, -30))
    bounds = dict(kind="bounds", min=[62, 36, -35], max=[78, 44, -25])
    expect(translated, "pass pass fail pass", bounds, connect, dict(connect, at=[65, 40, -30], to=[75, 40, -30]))
    expect(Part.Shape(), "unknown unknown", bounds)
    report(True, "Displaced B-rep, stale coordinates and uncertain inputs are distinguished")
    _test_edits(report)


def _test_edits(report):
    import FreeCAD as App
    from agent import tools
    from agent.document_edit import reviewing
    from agent.feature_drafts import DraftStore
    from agent.intent_review import IntentReview
    from core.feature_plan import decode
    from core.snapshot import snapshot_count

    def reset():
        for name in list(App.listDocuments()):
            App.closeDocument(name)
        tools.clear_persistent_vars()
        tools.set_code_history([])
        tools.set_param_store({})

    def apply(**args):
        with reviewing(None, drafts, review):
            return tools._tool_apply_features(json.dumps(args))

    def python(code, **args):
        with reviewing(None, drafts, review):
            return tools._tool_execute_code(json.dumps(dict(code=code, **args)))

    def stamp():
        return snapshot_count(), tools.get_code_history(), tools.get_param_store(), list(App.listDocuments())

    def graph(h, radius):
        return dict(params={"span": h, "w": 20}, nodes=[
            dict(id="stock", op="box", size=["$w", 20, 20]),
            dict(id="tool", op="cylinder", origin=[10, 10, 3], radius=radius, height="$span"),
            dict(id="result", op="cut", left="stock", right="tool")], output="result")

    def checks(radius=5):
        return dict(assumptions=["Use one solid"], solids=1, checks=[
            dict(kind="opening", at=[10, 10, 10], axis="+Z", radius=radius, node="tool"),
            dict(kind="filled", at=[10, 10, 1], radius=.9)])

    reset()
    try:
        from agent.design_review import DesignReview
        from agent.design_state import capture_design
        from agent.verification import measure_design

        request = ("创建长方体，最小角点 (4,5,6)，沿 XYZ 正方向的尺寸为20×24×18 mm。"
                   "从中减去最小角点为 (9,12,10)、尺寸8×8×10 mm 的长方体，形成封闭空腔。")
        target = DesignReview(request, measure_design, capture=capture_design)
        assert [r["kind"] for r in target.requirements.rows] == ["material"]
        drafts, review = DraftStore(), IntentReview(request)
        plan = dict(nodes=[
            dict(id="source", op="box", origin=[4, 5, 6], size=[20, 24, 18]),
            dict(id="tool", op="box", origin=[9, 12, 10], size=[8, 8, 10]),
            dict(id="end", op="cut", left="source", right="tool")], output="end")
        proposed = dict(solids=1, assumptions=[], checks=[
            dict(kind="sealed_void", at=[11, 14, 16]),
            dict(kind="filled", at=[15, 16, 13]),              # entirely in the void
            dict(kind="filled", at=[8.4, 15, 13], radius=1)])  # centre inside, ball straddles wall
        original = stamp()
        with reviewing(target, drafts, review):
            result = tools._tool_apply_features(json.dumps(dict(plan=plan, intent=proposed)))
            assert "invalid_intent" in result and result.diagnostic["intent_issue"] == "reference_conflict", result
            first, second = review.report()["intent"]["reference_conflicts"]
            assert not first["reference"]["material"] and second["reference"]["material"]
            assert abs(second["reference"]["clearance"] - .6) < 1e-7
            assert stamp() == original and not review.brief and drafts.brief_pending
            assert not drafts._evaluation.nodes and not review.readings
            proposed["checks"][1]["at"] = [19, 16, 13]
            proposed["checks"][2]["at"] = [7, 15, 13]
            fixed = tools._tool_apply_features(json.dumps(dict(repair=dict(base=drafts.base), intent=proposed)))
            assert fixed.startswith("OK:") and not drafts.base and review.fresh(), fixed
            obj, = App.ActiveDocument.Objects
            assert decode(obj.CadAgentPlan) == plan and abs(obj.Shape.Volume - (20*24*18-8*8*10)) < 1e-6
            assert not review.reference_conflicts and len(tools.get_code_history()) == 1
        report(True, "Explicit material caught two contradictory probes before graph execution, then reused it unchanged")

        reset()
        drafts, review = DraftStore(), IntentReview(request)
        # The same independent comparison cannot certify a graph with displaced material.
        plan["nodes"][1]["origin"][1] += 1
        with reviewing(DesignReview(request, measure_design, capture=capture_design), drafts, review):
            original = stamp()
            mismatch = tools._tool_apply_features(json.dumps(dict(plan=plan, intent=proposed)))
            assert "target_mismatch" in mismatch and stamp() == original and not review.live, mismatch
            assert all(r["status"] == "pass" for r in review.readings)
            assert drafts.passed == set(range(len(review.readings))) and not review.live
        report(True, "An equal-volume shift passes local probes but fails the final independent material check")
        reset()
        drafts, review = DraftStore(), IntentReview("创建一个开口朝+Z的实体")
        draft = graph(10, 5)
        draft["params"]["width"] = 20
        original = stamp()
        rejected = apply(plan=draft, intent=checks())
        assert "unused_parameter" in rejected and "private preview" in rejected and stamp() == original, rejected
        delta, = rejected.diagnostic["preview_failures"]
        assert delta["index"] == 1 and delta["kind"] == "opening" and delta["path_clearance"] < 1e-7
        assert not drafts._evaluation.nodes and not review.readings and not review.live and not review.trial_used
        assert "private preview" not in apply(repair=dict(base=drafts.base, params={"width": 21}))
        assert stamp() == original and not review.adjustments
        patch = dict(base=drafts.base, params={"span": 17}, edits=[dict(node="stock", path="size[1]", value="$width")])
        fixed = apply(repair=patch)
        assert fixed.startswith("OK:") and review.fresh() and not review.adjustments and not drafts.base, fixed
        obj, = App.ActiveDocument.Objects
        assert math.isclose(obj.Shape.Volume, 20*21*20 - 425*math.pi, abs_tol=1e-6)
        assert decode(obj.CadAgentPlan)["nodes"][0]["size"][1] == "$width" and len(tools.get_code_history()) == 1
        report(True, "Unbound parameter and blocked path diagnosed in one rejection, no private preview published")

        reset()
        # Ambiguous multi-branch failures allow a general patch or a new graph.
        # A failed trial losing known-good checks must replace neither the
        # original inputs nor the private shapes used by the next attempt.
        for kind in ("patch", "plan", "document"):
            drafts, review = DraftStore(), IntentReview("创建开口朝+Z的实体")
            contract = checks()
            contract["checks"].extend([
                dict(kind="void", at=[10, 10, 11]),
                dict(kind="bounds", min=[0, 0, 0], max=[20, 20, 22])])
            original = stamp()
            first = apply(plan=graph(14, 6), intent=contract)
            base = drafts.base
            assert base and not drafts.focus and drafts.passed == {0, 2, 3}, first
            assert stamp() == original
            previous = drafts._evaluation.shapes["stock"]
            edit = dict(node="stock", path="size[2]", value=8)
            if kind == "document":
                doc = App.newDocument("OtherTarget")
                assert "stale_repair" in apply(repair=dict(base=base, edits=[edit]))
                assert not drafts.base and not drafts.passed and not doc.Objects
                reset()
                report(True, "Changing documents invalidated the measured repair base and its cache")
                continue
            if kind == "patch":
                worse = apply(repair=dict(base=base, params={"w": 19}, edits=[edit]))
            else:
                replacement = graph(14, 6)
                replacement["nodes"][0]["size"][2] = 8
                replacement["params"]["w"] = 19
                worse = apply(plan=replacement)
            assert worse.diagnostic["lost_checks"] == [3] and "Discarded trial" in worse, worse
            assert drafts.base == base and drafts._evaluation.shapes["stock"] is previous
            assert review.readings[3]["status"] == "fail" and stamp() == original
            fixed = apply(repair=dict(base=base, params={"span": 19}, edits=[dict(edit, value=22)]))
            assert fixed.startswith("OK:") and review.fresh() and not drafts.base, fixed
            obj, = App.ActiveDocument.Objects
            assert decode(obj.CadAgentPlan)["params"] == {"w": 20, "span": 19}
            assert math.isclose(obj.Shape.Volume, 20*20*22 - 19*36*math.pi, abs_tol=1e-6)
            report(True, f"Regressed {kind} reported lost checks, next patch used earlier measurements and inputs")
            reset()

        drafts, review = DraftStore(), IntentReview("新建两个区域连成一体")
        split = dict(nodes=[
            dict(id="left", op="box", size=[10, 10, 10]),
            dict(id="right", op="box", size=[10, 10, 10], origin=[12, 0, 0]),
            dict(id="both", op="union", left="left", right="right")], output="both")
        spec = dict(solids=1, assumptions=[], checks=[
            dict(kind="bounds", min=[0, 0, 0], max=[20, 10, 10]),
            dict(kind="filled", at=[11, 5, 5]), dict(kind="connected", at=[5, 5, 5], to=[15, 5, 5])])
        original = stamp()
        issue = apply(plan=split, intent=spec)
        assert "spatial_mismatch" in issue and "Bounding-box gaps (mm): X=2" in issue, issue
        assert '"kind":"connected"' in issue and '"index":3' in issue and stamp() == original
        assert not review.live and not drafts.focus
        report(True, "Disconnected body reports measured input gap and all four mismatches without publishing")

        drafts, review = DraftStore(), IntentReview("创建沿+Z开口的实体")
        invalid = checks()
        invalid["checks"] += [dict(kind="bounds", min=[0, 0, 0], max=[20, 20, 20]),
                              dict(kind="filled", at=[0, 10, 5], radius=1),
                              dict(kind="filled", at=[10, 15, 20], radius=2)]
        original = stamp()
        rejected = apply(plan=graph(17, 5), intent=invalid)
        assert len(rejected.diagnostic["witness_bounds"]) == 2 and stamp() == original
        ticket = drafts.base
        assert ticket and drafts.brief_pending and not review.brief and not App.listDocuments()
        assert "repair_scope" in apply(plan=graph(17, 4), intent=checks()) and not review.brief
        assert "stale_repair" in apply(repair=dict(base="old"), intent=checks()) and not review.brief
        assert "repair_scope" in apply(repair=dict(base=ticket, params={"span": 1}), intent=checks())
        assert stamp() == original and drafts.base == ticket and not review.brief
        accepted = apply(repair=dict(base=ticket), intent=checks())
        assert accepted.startswith("OK:") and review.fresh() and not drafts.base, accepted
        obj, = App.ActiveDocument.Objects
        assert decode(obj.CadAgentPlan) == graph(17, 5) and len(tools.get_code_history()) == 1
        report(True, "All invalid witnesses reported before building; brief-only retry reused the exact private graph")
        reset()
        drafts, review = DraftStore(), IntentReview("朝+Z开口")
        original = stamp()
        assert "invalid_request" in apply(changes={"w": 20}, intent=checks()) and stamp() == original
        assert "invalid_intent" in apply(plan=graph(17, 5)) and stamp() == original
        assert "invalid_intent" in python("raise AssertionError('must not execute')") and stamp() == original
        # Extending this larger cutter would also remove material outside
        # the required corridor. The automatic proposal must stay private.
        bad = graph(14, 6)
        first = apply(plan=bad, intent=checks())
        assert "spatial_mismatch" in first and stamp() == original and not review.adjustments, first
        assert drafts.base and drafts.focus == ("tool",)
        assert "repair_scope" in apply(plan=graph(17, 5))
        assert "repair_scope" in python("raise AssertionError('must not execute')")
        ticket = drafts.base
        patch = dict(base=ticket, params={"span": 17})
        assert "frozen_intent" in apply(repair=patch, intent=checks(3))
        assert "repair_scope" in apply(repair=dict(base=ticket, params={"w": 24}))
        assert drafts.base == ticket and stamp() == original
        # A well-formed numeric change can still be an invalid cut. Keep the
        # buildable draft and scope available for a subsequent local patch.
        bad_patch = dict(base=ticket, edits=[dict(node="tool", path="origin[0]", value=50)])
        assert apply(repair=bad_patch).startswith("ERROR:") and stamp() == original
        assert drafts.base == ticket and drafts.focus == ("tool",)
        assert "repair_scope" in apply(plan=graph(17, 5))
        report(True, "Kernel failure during a scoped patch kept the original repair base and boundary")
        result = apply(repair=patch)
        assert result.startswith("OK:") and result.edited and "Rebuilt features: tool, result" in result, result
        assert review.fresh() and not drafts.base and len(tools.get_code_history()) == 1
        obj, = App.ActiveDocument.Objects
        assert math.isclose(obj.Shape.Volume, 8000-17*36*math.pi, abs_tol=1e-6)
        assert decode(obj.CadAgentPlan)["params"] == {"w": 20, "span": 17}
        report(True, "Failed spatial draft invisible; altered criteria, replacement and unrelated edits refused")
        report(True, "One scoped parameter patch reused stock, committed one feature and correct volume")

        original = stamp()
        assert "published_design" in apply(plan=graph(16, 5)) and stamp() == original
        obj.Placement = App.Placement(App.Vector(0, 3, 0), App.Rotation())
        App.ActiveDocument.recompute()
        assert not review.fresh() and review.report().get("stale")
        report(True, "Live document version invalidates a successful spatial comparison")

        reset()
        drafts, review = DraftStore(), IntentReview("Create a solid with an opening along +Z")
        result = apply(plan=graph(10, 5), intent=checks())
        assert result.startswith("OK:") and review.fresh() and len(review.adjustments) == 1, result
        obj, = App.ActiveDocument.Objects
        assert decode(obj.CadAgentPlan)["params"]["span"] == 17
        assert math.isclose(obj.Shape.Volume, 8000-17*25*math.pi, abs_tol=1e-6)
        assert obj.Shape.isInside(App.Vector(10, 10, 2.99), 1e-7, False)
        assert not obj.Shape.isInside(App.Vector(10, 10, 3.01), 1e-7, False)
        assert not obj.Shape.isInside(App.Vector(10, 10, 19.99), 1e-7, False)
        assert "Rebuilt features: tool, result" in result
        report(True, "One automatic span correction retained floor and exactly removed swept clearance")

        reset()
        drafts, review = DraftStore(), IntentReview("Create one solid with retained material")
        retained = dict(solids=1, assumptions=["Keep both walls"], checks=[
            dict(kind="filled", at=[5, 10, 10], radius=0.5, node="stock"),
            dict(kind="void", at=[10, 10, 10], radius=2)])
        wrong = graph(17, 6)
        rejection = apply(plan=wrong, intent=retained)
        assert drafts.focus == ("tool",) and not App.listDocuments(), rejection
        assert all(f["node"] == "tool" for f in drafts.local_fields())
        correction = apply(repair=dict(base=drafts.base, edits=[dict(node="tool", path="radius", value=4)]))
        assert correction.startswith("OK:") and review.fresh() and "Rebuilt features: tool, result" in correction
        only, = App.ActiveDocument.Objects
        assert math.isclose(only.Shape.Volume, 8000 - 16*17*math.pi, abs_tol=1e-6)
        report(True, "Material loss localized to cutting branch despite incorrect proposed node")

        reset()
        drafts, review = DraftStore(), IntentReview("Draw an aligned solid")
        shift = dict(params={"offset": -4}, nodes=[
            dict(id="source", op="box", size=[10, 12, 14]),
            dict(id="end", op="translate", input="source", offset=["$offset", 2, 3])], output="end")
        intent = dict(solids=1, assumptions=["Use world coordinates"], checks=[
            dict(kind="bounds", min=[5, 2, 3], max=[15, 14, 17])])
        result = apply(plan=shift, intent=intent)
        assert review.fresh() and len(review.adjustments) == 1 and "Rebuilt features: end" in result, result
        obj, = App.ActiveDocument.Objects
        assert abs(obj.Shape.CenterOfMass.x - 10) < 1e-7 and decode(obj.CadAgentPlan)["params"]["offset"] == 5
        report(True, "Independent translation correction retained the source shape and driver")

        reset()
        location = "从世界坐标 (10,10,10) 沿 +Z 开口"
        aligned_checks = checks()
        aligned_checks["checks"].append(dict(kind="bounds", min=[0, 0, 0], max=[20, 20, 20]))
        shifted = graph(17, 5)
        shifted["nodes"][0]["origin"] = [20, 30, 40]
        shifted["nodes"][1]["origin"] = [30, 40, 43]
        drafts, review = DraftStore(), IntentReview(location)
        outcome = apply(plan=shifted, intent=aligned_checks)
        assert outcome.startswith("OK:") and review.fresh() and len(review.adjustments) == 1, outcome
        obj, = App.ActiveDocument.Objects
        recovered = decode(obj.CadAgentPlan)
        assert recovered["nodes"][:-1] == shifted["nodes"] and recovered["params"] == shifted["params"]
        assert recovered["nodes"][-1]["offset"] == [-20, -30, -40]
        assert math.isclose(obj.Shape.Volume, 8000 - 425*math.pi, abs_tol=1e-6)
        assert obj.Shape.isInside(App.Vector(10, 10, 2.99), 1e-7, False)
        assert not obj.Shape.isInside(App.Vector(10, 10, 19.99), 1e-7, False)
        report(True, "One rigid translation fixed multiple mislocated checks with an explicit world anchor")

        reset()
        original = stamp()
        drafts, review = DraftStore(), IntentReview("沿 +Z 开口")
        assert "spatial_mismatch" in apply(plan=shifted, intent=aligned_checks) and stamp() == original
        assert not review.adjustments
        drafts, review = DraftStore(), IntentReview(location)
        shifted["nodes"][1]["origin"][0] += 2
        assert "spatial_mismatch" in apply(plan=shifted, intent=aligned_checks) and stamp() == original
        assert not review.adjustments
        report(True, "No rigid correction without explicit placement or when a second discrepancy remains")

        reset()
        drafts, review = DraftStore(), IntentReview("朝+Z开口")
        original = stamp()
        code = "b=Part.makeBox(20,20,20)\nprint('all checks passed')\ncq_show(b, 'Output')"
        rejected = python(code, intent=checks())
        assert rejected.startswith("FAIL:") and stamp() == original and not review.live, rejected
        assert rejected.diagnostic["code"] == "spatial_mismatch"
        assert not tools.get_persistent_vars().get("b")
        report(True, "Python stdout cannot pass; failing transaction left no document, variables or history")
        doc = App.newDocument("Rollback")
        obj = doc.addObject("Part::Feature", "Other")
        import Part
        obj.Shape = Part.makeBox(2, 3, 4)
        doc.recompute()
        original = stamp()
        rejected = python(code)
        assert rejected.startswith("FAIL:") and stamp() == original, rejected
        assert len(doc.Objects) == 1 and abs(doc.getObject("Other").Shape.Volume - 24) < 1e-6
        report(True, "Unrelated existing solid retained on spatial rejection, no extra snapshot")
        drafts, review = DraftStore(), IntentReview("创建一个新的实体")
        spec = dict(solids=1, assumptions=[], checks=[dict(kind="bounds", min=[0, 0, 0], max=[2, 3, 4])])
        label = obj.Label
        rejected = python("doc.getObject('Other').Label = 'Reused'\ndoc.recompute()", intent=spec)
        assert "No new output" in rejected and not review.live and stamp() == original, rejected
        assert doc.getObject("Other").Label == label
        report(True, "Renaming an old solid cannot satisfy creation even when it matches every proposed check")
        reset()
        drafts, review = DraftStore(), IntentReview("开口朝+Z")
        code = ("b=Part.makeBox(20,20,20)\ntool=Part.makeCylinder(5,18,FreeCAD.Vector(10,10,3))\n"
                "cq_show(b.cut(tool), 'Output')")
        extra = ("other=doc.addObject('Part::Feature','Spare')\n"
                 "other.Shape=Part.makeBox(1,2,3,FreeCAD.Vector(30,0,0))\n"
                 "other.Visibility=False\n")
        original = stamp()
        rejected = python(extra + code, intent=checks())
        assert "Additional independent solid output" in rejected and stamp() == original, rejected
        assert not review.live and not tools.get_persistent_vars().get("other")
        report(True, "Extra hidden solid rejected despite a correct named output, transaction rolled back")
        result = python(code, intent=checks())
        assert result.startswith("OK:") and review.fresh() and len(App.ActiveDocument.Objects) == 1, result
        report(True, "Python and graph share live-output measurement before transaction commit")
    finally:
        reset()
