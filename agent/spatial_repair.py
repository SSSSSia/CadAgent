"""One speculative local rebuild at most, before touching a FreeCAD document."""
from __future__ import annotations

from agent import feature_model
from core.coordinates import AXES
from core.feature_plan import FeatureError, compile_plan, decode
from core.spatial_checks import _bounds, failure_deltas, measure_spatial
from core.spatial_repair import align_output, propose, repair_focus


def diagnose_unbound(intent, exc, plan, evaluation, review):
    """Expose simultaneous faults once, never accept or rewrite unused parameters.

    An unused driver is diagnosed *after* compile_plan has validated every
    node. The unchanged graph therefore has a measurable interpretation,
    even though it cannot be submitted. No diagnostic shape enters a draft,
    user history, or a document. Successful rows are not evidence.
    """
    if (not intent.brief or intent.live or intent.preview_used
            or exc.diagnostic["code"] != "unused_parameter"):
        return
    intent.preview_used = True
    try:
        targets = review.requirements.rows if review else ()
        preview = feature_model._build(plan, evaluation=evaluation.fork(), requirements=targets)
        failures = failure_deltas(measure_spatial(preview.shape, intent.brief))
        if failures:
            exc.diagnostic["preview_failures"] = failures
    except Exception:
        pass  # Keep the original compiler rejection on any diagnostic failure.


def _expected(shape, spec):
    """Prove that *only* the material in the measured correction can change."""
    from FreeCAD import Vector
    import Part

    low, high = _bounds(shape)
    if spec["kind"] == "bounds":
        expected = shape.copy()
        expected.translate(Vector(*(a-b for a, b in zip(spec["min"], low))))
        return expected
    axis, start = spec["axis"], spec["at"]
    i = "XYZ".index(axis[1])
    length = high[i]-start[i] if axis[0] == "+" else start[i]-low[i]
    corridor = Part.makeCylinder(spec["radius"], length + 1, Vector(*start),
                                 Vector(*AXES[axis.lstrip("+")]))
    expected = shape.cut(corridor)
    if expected.isNull() or not expected.isValid() or shape.Volume - expected.Volume <= 1e-7:
        raise ValueError("No measurable local correction.")
    return expected


def _try_one(intent, model, evaluation, review, focus, failures):
    from core.design_intent import explicit_relations

    from agent.termination import resolve_exit

    plan = decode(model.record)
    extension = None
    if len(failures) == 1 and focus:
        row = failures[0]
        extension = resolve_exit(intent, plan, model, row, focus, review)
        if not extension:
            correction = propose(plan, row, focus, _bounds(model.shape))
    elif any("at" in requirement for _, requirement in explicit_relations(intent.request)):
        correction = align_output(plan, failures)
        row = next((r for r in failures if r["spec"]["kind"] == "bounds"), None)
    else:
        return None
    if extension:
        revised, adjustments, expected = extension
    else:
        if not correction:
            return None
        revised, adjustment = correction
        adjustments = [adjustment]
        expected = _expected(model.shape, row["spec"])
    # A failed trial must not overwrite the original cached subgraphs.
    trial = evaluation.fork()
    targets = review.requirements.rows if review else ()
    intent.trial_used = True
    candidate = feature_model._build(revised, submitted=True, evaluation=trial, requirements=targets)
    feature_model._confirm_geometry(candidate.shape, expected)
    if review:
        feature_model.check_candidate(candidate, review)
    from agent.build_events import notify
    notify("measure")
    readings = measure_spatial(candidate.shape, intent.brief)
    if any(r["status"] != "pass" for r in readings):
        return None
    intent.readings = readings
    intent.adjustments.extend(adjustments)
    summary = ", ".join(f"{a['node']}.{a['path']} {a['before']} -> {a['after']} mm" for a in adjustments)
    candidate.local_summary = f"Local correction {summary}. All spatial checks repeated."
    return candidate


def _locate_material(model, spec, nodes):
    """Trace a misplaced volume to a unique Boolean branch, never by feature name."""
    from FreeCAD import Vector
    import Part
    from core.local_changes import _volume

    ball = Part.makeSphere(spec["radius"], Vector(*spec["at"]))
    total = _volume(ball)
    tolerance = min(1e-6, total * 1e-5)

    def material(name):
        return _volume(ball.common(model.shapes[name]), allow_empty=True)

    # Only a diagnostic hint. Do not infer a missing branch when neither
    # operand reaches the region, or choose between overlapping contributors.
    model_output = name = decode(model.record)["output"]
    want = spec["kind"] == "filled"
    for _ in range(8):
        node = nodes[name]
        if node["op"] not in ("cut", "union", "intersect"):
            # An absent Boolean operation cannot be attributed to its stock.
            return name if name != model_output else None
        left, right = node["left"], node["right"]
        a, b = material(left), material(right)
        if node["op"] == "cut":
            if want and abs(a-total) < tolerance and b > tolerance:
                name, want = right, False
            elif b < tolerance and want:
                name = left
            else:
                return None
        elif node["op"] == "union" and not want and (a > tolerance) != (b > tolerance):
            name = left if a > tolerance else right
        elif (node["op"] == "intersect" and want and
              (abs(a-total) < tolerance) != (abs(b-total) < tolerance)):
            name = right if abs(a-total) < tolerance else left
        else:
            return None
    return None


def _locate_failures(model, failures, traces=None):
    plan = decode(model.record)
    nodes = {n["id"]: n for n in plan["nodes"]}
    localized = []
    for index, row in enumerate(failures):
        spec = row["spec"]
        if spec["kind"] == "opening" and row["measured"].get("missing_walls"):
            from agent.wall_trace import trace
            try:
                evidence = trace(model, nodes, plan["output"], row) if index < 3 else None
            except Exception:
                evidence = None
            if not evidence:
                return ()  # Never infer the last cutter from a lost wall.
            if traces is not None:
                traces.append(evidence)
            if row["measured"].get("material_span") and evidence["earlier"]:
                return ()  # An additional obstruction can have a different cause.
            row = {**row, "spec": {**spec, "node": evidence["node"]}}
        if (index < 3 and row["status"] == "fail" and "radius" in spec and spec["kind"] in ("filled", "void")
                and "location" not in row["measured"]):
            try:
                owner = _locate_material(model, spec, nodes)
            except Exception:
                owner = None
            if owner:
                row = {**row, "spec": {**spec, "node": owner}}
        localized.append(row)
    return repair_focus(plan, localized)


def check_private(intent, model, args, evaluation, review):
    failures = intent.check(model.shape, model)
    if not failures:
        return model
    traces = []
    focus = _locate_failures(model, failures, traces)
    if evaluation and "plan" in args and not intent.trial_used:
        try:
            candidate = _try_one(intent, model, evaluation, review, focus, failures)
        except Exception:
            # Non-unique, out of scope, invalid B-rep, or uncertain equivalence:
            # preserve the original failure and the editable draft.
            candidate = None
        if candidate:
            return candidate
        if intent.trial_used:
            from agent.build_events import notify
            notify("trial_discarded")
    hint = ""
    if intent.brief.data["solids"] == 1 and len(model.shape.Solids) > 1:
        # Diagnose the earliest disconnected Boolean inputs in their own frame.
        # An overlapping envelope alone cannot identify a physical connection.
        try:
            plan = decode(model.record)
            feature_model._check_body_joins(compile_plan(plan), model.shapes, plan["output"], require_single=True)
        except FeatureError as exc:
            if exc.diagnostic["code"] == "disconnected_join":
                hint = str(exc)[:900]
        except Exception:
            pass  # Optional localization must not hide the failed measurements.
    if traces:
        import json
        hint += " Wall loss traced to cut operands in world mm: " + json.dumps(
            traces, ensure_ascii=False, separators=(",", ":"))
    error = intent.rejection(failures, focus=focus, hint=hint)
    if traces:
        error.diagnostic["wall_sources"] = ["upstream" if r["earlier"] else "last" for r in traces]
    raise error
