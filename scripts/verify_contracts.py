"""FreeCAD kernel controls for locally proved construction and end conditions."""
from __future__ import annotations

from copy import deepcopy
import math
from unittest.mock import patch


def _graph(tool, stock=None):
    return dict(nodes=[*(stock or [dict(id="input", op="box", origin=[-10, -15, -8], size=[32, 36, 30])]),
                       dict(id="tool", **tool), dict(id="result", op="cut", left="input", right="tool")],
                output="result")


def _resolve(plan, axis, *, succeed, text=None, probe=None, tamper=False):
    from agent import feature_model
    from agent.feature_drafts import Evaluation
    from agent.intent_review import IntentReview
    from agent.spatial_repair import check_private
    from core.feature_plan import FeatureError

    before = deepcopy(plan)
    intent = IntentReview(text or f"新建单一实体，从(3,-2,4)沿{axis}开口，反向有底。")
    brief = dict(assumptions=["截面由当前方案定义"], solids=1)
    if probe:
        brief["checks"] = [probe]
    intent.bind(dict(plan=plan, intent=brief), None)
    evaluation = Evaluation()
    model = feature_model._build(plan, evaluation=evaluation)
    original = model.shape.copy()
    if succeed:
        result = check_private(intent, model, {"plan": plan}, evaluation, None)
        assert result is not model and intent.trial_used and intent.adjustments
        assert all(r["status"] == "pass" for r in intent.readings)
    else:
        def try_once():
            try:
                check_private(intent, model, {"plan": plan}, evaluation, None)
            except FeatureError as exc:
                assert exc.diagnostic["code"] == "spatial_mismatch", exc
            else:
                raise AssertionError("Unjustified correction")
        if tamper:
            build = feature_model._build

            def unexpected(*args, **kwargs):
                from FreeCAD import Vector
                altered = build(*args, **kwargs)
                altered.shape.translate(Vector(.0005, 0, 0))
                return altered

            with patch.object(feature_model, "_build", unexpected):
                try_once()
            # No second speculative rebuild on the same turn.
            assert intent.trial_used
            try_once()
        else:
            try_once()
        assert not intent.adjustments
        result = None
    assert plan == before
    feature_model._confirm_geometry(original, model.shape)
    return result


def _end_conditions(report):
    import Part
    from FreeCAD import Vector
    from agent.feature_model import _confirm_geometry
    from core.coordinates import AXES, PLANE_NORMAL
    from core.feature_plan import decode

    base = Part.makeBox(32, 36, 30, Vector(-10, -15, -8))
    at = [3, -2, 4]
    for i, key in enumerate("XYZ"):
        for sign in ("+", "-"):
            axis = sign + key
            far = ([22, 21, 22] if sign == "+" else [-10, -15, -8])[i]
            direction = Vector(*AXES[axis.lstrip("+")])
            start = Vector(*at) - direction * 5
            depth = abs(start[i] - far)
            # Centered span and uncentered span each move a different pair of inputs.
            for anchor in ("center", "min"):
                origin = at if anchor == "center" else [a-5 for a in at]
                result = _resolve(_graph(dict(op="box", size=[10]*3, origin=origin, anchor=anchor)),
                                  axis, succeed=True)
                sizes = [10]*3
                sizes[i] = depth
                corner = [a-5 for a in at]
                corner[i] = min(far, start[i])
                _confirm_geometry(result.shape, base.cut(Part.makeBox(*sizes, Vector(*corner))))
                assert abs(result.shape.Volume - base.Volume + 100*depth) < 1e-6

            # An opposite parameterization of the same cutter may move its start.
            tool = dict(op="cylinder", start=list(Vector(*at) + direction * 6), end=list(start), radius=3)
            result = _resolve(_graph(tool), axis, succeed=True)
            _confirm_geometry(result.shape, base.cut(Part.makeCylinder(3, depth, start, direction)))
            assert math.isclose(result.shape.Volume, base.Volume - depth * 9 * math.pi, abs_tol=1e-6)
            changed = decode(result.record)["nodes"][1]
            assert changed["end"] == list(start) and changed["start"][i] == far

            # Profile coordinates are right handed (in particular XZ has normal -Y).
            plane = ("YZ", "XZ", "XY")[i]
            polygon = [[-3, -2], [5, -2], [5, 1], [2, 1], [2, 4], [-3, 4]]
            orientation = direction[i] * PLANE_NORMAL[plane][i]
            tool = dict(op="extrude", origin=list(start), plane=plane, profile=polygon, distance="$d")
            result = _resolve(dict(_graph(tool), params={"d": orientation*9}), axis, succeed=True)
            assert math.isclose(result.shape.Volume, base.Volume - 39 * depth, abs_tol=1e-6)
            assert decode(result.record)["params"]["d"] == orientation * depth
            report(True, f"Signed end condition {axis} preserved the other end of four real cutter profiles")

    tool = dict(op="box", origin=[-2, -7, -1], size=[10, 10, 10])
    plan = _graph(tool)
    _resolve(plan, "-Y", succeed=False, text="创建开口朝-Y的实体",
             probe=dict(kind="opening", at=at, axis="-Y"))
    _resolve(plan, "-Y", succeed=False, text="从(3,-2,4)沿-Y开口，反向有底，后壁保留5毫米")
    _resolve(plan, "-Y", succeed=False, tamper=True)
    _resolve(plan, "-Y", succeed=False, probe=dict(kind="opening", at=at, axis="-Y", radius=6, backed=True))
    _resolve(_graph(dict(tool, size=[10, 31, 10])), "-Y", succeed=False)  # wrong-way exit
    _resolve(_graph(dict(tool, origin=[-11, -7, -1], size=[20, 10, 10])), "-Y", succeed=False)
    shared = _graph(dict(tool, size=["$common", "$common", 10]))
    _resolve(dict(shared, params={"common": 10}), "-Y", succeed=False)
    stock = [dict(id="raw", op="box", origin=[-10, -15, -8], size=[32, 36, 30]),
             dict(id="extra", op="box", size=[1, 2, 1], origin=[0, -12, 2]),
             dict(id="input", op="cut", left="raw", right="extra")]
    # A void off the ray intersects the full swept profile.
    _resolve(_graph(tool, stock), "-Y", succeed=False)
    stock[1]["origin"] = [2.5, -12, 3.5]
    _resolve(_graph(tool, stock), "-Y", succeed=False)  # two walls on the ray
    report(True, "Untrusted point, extra size, altered rebuild, lost wall, shared driver and split wall abstained")


def _direction_controls(report):
    import Part
    from FreeCAD import Vector
    from agent.feature_model import _confirm_geometry
    from core.coordinates import AXES

    at = [3, -2, 4]
    low = [v-12 for v in at]
    stock = [dict(id="input", op="box", size=[24]*3, origin=low)]
    for key in "XYZ":
        for sign in "+-":
            axis = sign+key
            direction = Vector(*AXES[axis.lstrip("+")])
            tool = dict(op="cylinder", start=list(Vector(*at) + 6*direction),
                        end=list(Vector(*at) - 14*direction), radius=3)
            fixed = _resolve(_graph(tool, stock), axis, succeed=True)
            source = Part.makeBox(24, 24, 24, Vector(*low))
            expected = source.cut(Part.makeCylinder(3, 18, Vector(*at) - 6*direction, direction))
            _confirm_geometry(fixed.shape, expected)
            assert math.isclose(fixed.shape.Volume, 24**3-18*math.pi*9)
            assert set(fixed.rebuilt) == {"tool", "result"}
    report(True, "Six signed wrong-way exits transferred the same tool span with independent symmetry proof")

    tool = dict(op="box", size=[10, 20, 8], origin=[-1, -8, 0])
    good = _graph(tool, stock)
    _resolve(good, "-Y", succeed=True)
    _resolve(good, "-Y", succeed=False, text="从(3,-2,4)沿-Y开口",
             probe=dict(kind="opening", at=at, axis="-Y", backed=True))  # model alone requested a floor
    _resolve(good, "-Y", succeed=False, text="从(3,-1,4)沿-Y开口，反向有底。")  # wrong symmetry datum
    asymmetric = [dict(stock[0], id="raw"), dict(id="other", op="box", origin=[-8, 6, -7], size=[2, 6, 3]),
                  dict(id="input", op="cut", left="raw", right="other")]
    _resolve(_graph(tool, asymmetric), "-Y", succeed=False)
    report(True, "No floor from assumptions alone, no reflection across offset or asymmetric stock")

    # A late, feasible new draft may still use its only speculative rebuild
    # when an earlier diagnosis could not produce any trial at all.
    from agent.feature_drafts import Evaluation
    from agent.feature_model import _build
    from agent.intent_review import IntentReview
    from agent.spatial_repair import check_private
    from core.feature_plan import FeatureError

    intent = IntentReview("新建一个实体，从(3,-2,4)沿-Y开口，反向有底。")
    bad = _graph(dict(tool, size=[10, 32, 8], origin=[-1, -18, 0]), stock)
    intent.bind(dict(plan=bad, intent=dict(solids=1, assumptions=[])), None)
    for plan in (bad, good):
        evaluation = Evaluation()
        draft = _build(plan, evaluation=evaluation)
        try:
            revised = check_private(intent, draft, dict(plan=plan), evaluation, None)
        except FeatureError:
            assert plan is bad and not intent.trial_used
        else:
            assert plan is good and intent.trial_used and revised is not draft
    assert len(intent.adjustments) == 1
    report(True, "An infeasible first submission left the one real private rebuild available for the next draft")


def _traces(report):
    from agent import feature_model
    from agent.feature_drafts import Evaluation
    from agent.intent_review import IntentReview
    from agent.spatial_repair import check_private
    from core.feature_plan import FeatureError

    def diagnose(first, second):
        graph = dict(nodes=[
            dict(id="stock", op="box", size=[20]*3, origin=[-10]*3),
            dict(id="u", op="box", **first), dict(id="partial", op="cut", left="stock", right="u"),
            dict(id="v", op="box", **second), dict(id="out", op="cut", left="partial", right="v")],
            output="out")
        intent = IntentReview("创建单一实体，从原点沿-Z开口，反向有底。")
        intent.bind(dict(plan=graph, intent=dict(assumptions=["测试"], solids=1)), None)
        evaluation = Evaluation()
        model = feature_model._build(graph, evaluation=evaluation)
        original = model.shape.copy()
        try:
            check_private(intent, model, dict(plan=graph), evaluation, None)
        except FeatureError as error:
            feature_model._confirm_geometry(original, model.shape)
            return error.diagnostic
        raise AssertionError("A required wall was lost")

    thru = dict(origin=[-3, -3, -11], size=[6, 6, 22])
    other = dict(origin=[6, -2, -11], size=[2, 4, 6])
    side = dict(origin=[2, -1, -2], size=[9, 2, 4])
    for a, b, focus, label in ((thru, other, "u", "upstream"), (other, thru, "v", "last")):
        issue = diagnose(a, b)
        assert issue["focus"] == [focus] and issue["wall_sources"] == [label]
        assert issue["wall_failures"] == [dict(rear=True, lateral=0, blocked=False)]
    mixed = diagnose(thru, side)
    assert "focus" not in mixed and "wall_sources" not in mixed
    assert mixed["wall_failures"] == [dict(rear=True, lateral=1, blocked=False)]
    # A second through cut also destroys the wall restored by dropping the first cut.
    overlap = dict(origin=[-1, -1, -11], size=[6, 4, 22])
    unresolved = diagnose(thru, overlap)
    assert "focus" not in unresolved and "wall_sources" not in unresolved
    report(True, "Upstream wall loss localized, unrelated last cut and ambiguous overlapping causes excluded")


def _creation(report):
    import json
    import FreeCAD as App
    import Part
    from agent import tools
    from agent.controller import AgentController
    from agent.document_edit import reviewing
    from agent.feature_model import _confirm_geometry
    from agent.loop import AgentLoop, LoopActionKind, ToolExecution
    from core.design_checks import measure_requirements
    from core.session import ChatSession
    from core.snapshot import snapshot_count

    def fresh():
        for name in list(App.listDocuments()):
            App.closeDocument(name)
        tools.clear_persistent_vars()
        tools.set_param_store({})
        tools.set_code_history([])

    def state():
        return ({k: (d.Uid, len(d.Objects), d.UndoCount) for k, d in App.listDocuments().items()},
                snapshot_count(), list(tools.get_code_history()), dict(tools.get_param_store()))

    def begin(text, local=True):
        loop = AgentLoop(AgentController(ChatSession()), "")
        action = loop.start(text)
        assert loop.local_creation is local, (action.kind, text)
        if not local:
            assert action.kind == LoopActionKind.CALL_LLM  # request prepared, never sent
            return
        assert loop.budget.calls == 0 and action.kind == LoopActionKind.EXECUTE_TOOLS and not loop.intent
        call, = action.tool_calls
        assert call["function"]["name"] == "apply_features"
        return loop, call["function"]["arguments"]

    def dispatch(loop, inputs, *, success=False):
        with reviewing(loop.review, loop.drafts, loop.intent):
            result = tools.dispatch_tool("apply_features", inputs)
        failed = result.startswith(("ERROR", "FAIL"))
        step = loop.handle_tool_results([ToolExecution("apply_features", inputs, "local", "", result, failed)])
        assert step.kind == LoopActionKind.FINISH and step.success == success and failed != success, (
            step.kind, step.summary, result[:160])
        assert loop.budget.calls == 0
        if success:
            assert step.verified_count > 0 and loop.review.report["coverage"]["complete"]
            assert all(r["status"] == "pass" for r in loop.review.report["rows"])
        else:
            assert not step.verified_count and not loop.review.live
        return result

    request = ("创建长方体，最小角点(2,-8,-7)，沿XYZ正方向尺寸40×23×19。"
               "从(42,0,-1)沿-X钻直径6、深8的盲孔。")
    expected = Part.makeBox(40, 23, 19, App.Vector(2, -8, -7)).cut(
        Part.makeCylinder(3, 10, App.Vector(34, 0, -1), App.Vector(1, 0, 0)))
    fresh()
    try:
        for empty_doc in (False, True):
            if empty_doc:
                doc = App.newDocument("Untouched")
                doc.UndoMode = 1
            loop, args = begin(request)
            dispatch(loop, args, success=True)
            doc = App.ActiveDocument
            obj, = doc.Objects
            _confirm_geometry(obj.Shape, expected)
            assert abs(obj.Shape.Volume - (40*23*19-72*math.pi)) < 1e-6
            assert len(tools.get_code_history()) == 1
            begin(request, local=False)  # no implicit replacement of an occupied document
            fresh()
        report(True, "Empty workspace and empty document created identical signed bores without a provider")

        for description, shape in (
            ("新建长方体从(1,2,3)到(5,6,7)厘米。", Part.makeBox(40, 40, 40, App.Vector(10, 20, 30))),
            ("新建长方体从(1,2,3)mm到(5,6,7)厘米。", Part.makeBox(49, 58, 67, App.Vector(1, 2, 3))),
            ("创建半径5mm圆柱，轴线从(1,2,3)到(5,6,7)cm。",
             Part.makeCylinder(5, math.sqrt(4800), App.Vector(10, 20, 30), App.Vector(1, 1, 1))),
        ):
            dispatch(*begin(description), success=True)
            _confirm_geometry(App.ActiveDocument.Objects[0].Shape, shape)
            fresh()
        report(True, "Point-pair units and explicit overrides on offset blocks and an oblique axis")

        for change in ("switch", "appeared", "substitute", "unknown", "unknown_new", "placed"):
            if change != "unknown_new":
                doc = App.newDocument("Protected")
                doc.UndoMode = 1
            loop, args = begin(request)
            if change == "switch":
                App.newDocument("Different")
            elif change == "appeared":
                doc.addObject("Part::Feature", "UserObject").Shape = expected.copy()
                doc.recompute()
            elif change == "substitute":
                inputs = json.loads(args)
                inputs["plan"]["params"]["bore1_depth"] *= .5
                args = json.dumps(inputs)
            before = state()
            if change.startswith("unknown"):
                attempts = []

                def unavailable(shape, specs):
                    attempts.append(bool(App.ActiveDocument and App.ActiveDocument.Objects))
                    if attempts[-1]:
                        return [dict(status="unknown", measured="test measurement unavailable") for _ in specs]
                    return measure_requirements(shape, specs)

                with patch("core.design_checks.measure_requirements", side_effect=unavailable):
                    result = dispatch(loop, args)
                assert attempts == [False, True] and "rolled back" in result
            elif change == "placed":
                from agent import feature_model
                publish = feature_model.Model.publish

                def offset(model, document):
                    obj = publish(model, document)
                    obj.Placement = App.Placement(App.Vector(.01, 0, 0), App.Rotation())
                    document.recompute()
                    return obj

                with patch.object(feature_model.Model, "publish", offset):
                    assert "rolled back" in dispatch(loop, args)
            else:
                assert "changed" in dispatch(loop, args)
            assert state() == before, change
            if change == "appeared":
                _confirm_geometry(doc.Objects[0].Shape, expected)
            fresh()
        report(True, "Changed document, new content, substituted graph, displaced or unmeasured publication rejected")

        stock = "新建长方体，最小角点(0,0,0)，沿XYZ尺寸20×20×20。"
        for extra in ("从中减去最小角点(5,5,5)、尺寸6×6×6的方块，空腔与外界连通。",
                      "添加一个方块，最小角点(25,5,5)、尺寸2×5×10，两者连成一体。",
                      "减去最小角点(3,8,-1)、尺寸6×5×10的方块，形成封闭空腔。"):
            before = state()
            dispatch(*begin(stock + extra))
            assert state() == before
        report(True, "Contradictory connectivity and air access stayed unpublished")
    finally:
        fresh()


def run_contracts(report):
    _end_conditions(report)
    _traces(report)
    _direction_controls(report)
    _creation(report)
