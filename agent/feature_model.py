"""Compile a single-output feature plan to private Part shapes, then publish once.

Only the versioned data is stored in a document. A session cache improves
repeat edits but never establishes document identity or geometric agreement.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass

from core.coordinates import AXES, PLANE_NORMAL, rotate_vec
from core.feature_plan import (
    MAX_PATTERN_INSTANCES, PATTERN_OPS, FeatureError, compile_plan, decode, impacted,
)

HISTORY_PREFIX = "# CadAgentPlan v1 "
_PROPERTY = "CadAgentPlan"
_MAX_LENGTH = 65536
_MAX_FACES = 2048


class Rejection(str):
    """Carry a machine-readable rejection in-process and a short repair hint on the wire."""

    def __new__(cls, exc, *, plan=None, drafts=None):
        details = getattr(exc, "diagnostic", None)
        if not details:
            details = dict(code="invalid_plan" if isinstance(exc, ValueError) else "kernel_error",
                           path="plan", node="", operation="")
        message = ("ERROR: Feature plan rejected before editing. "
                   f"[{details['code']}] {details['path']}: {exc}")
        if trims := details.get("trims"):
            message += (f"\nUpstream intersect reduces planned {details['axis']} extents (mm): "
                        + ", ".join(f"{t['source']} {t['before']:.9g} -> {t['node']} at most "
                                    f"{t['after']:.9g}" for t in trims)
                        + ". Only shared material survives, possibly much less. No geometry measured. "
                        "Check whether this trim was intended before changing the span. "
                        "If it removes required material, rebuild the support and submit a complete plan.")
        issues = []
        invalid = []
        if plan is not None and details["code"] in {
                "invalid_plan", "invalid_value", "unknown_field", "missing_parameter", "missing_node",
                "duplicate_node", "unused_node", "cycle", "unsupported_operation"}:
            from core.plan_diagnostics import invalid_inputs, placement_issues, reference_issues
            issues = reference_issues(plan)
            invalid = invalid_inputs(plan)
            if conflicts := placement_issues(plan):
                message += ("\n" + "\n".join(conflicts) + "\nUse offset for displacement. "
                            "For a tilt, use rotate with a pivot origin or extrude a sloping profile. "
                            "Use null to delete an optional field in repair.edits.")
            if invalid:
                message += ("\nFix all invalid numeric slots together. No arithmetic strings. "
                            'Use a number, "$name", {"terms":{"name":-0.5},"offset":1} '
                            'or @id.center.X for a length. '
                            + json.dumps(invalid, ensure_ascii=False, separators=(",", ":")))
            if issues:
                message += "\nRepair all listed references together. Node ids are bare. Declare "
                message += "numeric params before using $name or bare keys in terms.\n"
                message += json.dumps(issues, ensure_ascii=False, separators=(",", ":"))
            nodes = plan.get("nodes") if isinstance(plan, dict) else None
            if details.get("operation") == "add_arch" or (
                    details["code"] == "unused_node" and isinstance(nodes, list)
                    and any(isinstance(n, dict) and n.get("op") == "add_arch" for n in nodes[:128])):
                message += ("\nadd_arch returns the support plus a fused span. For direct mounting, input is "
                            "the supporting body. Set side perpendicular to the span axis. "
                            "Use gap for the clear distance from the body. Omit offset for centered placement.")
        if details["code"] == "invalid_intent" and (gap := details.get("join_gap")):
            from core.concept_checks import gap_message
            message += ("\nThe unbuilt plan also has a connection problem. " + gap_message(gap)
                        + " Correct the graph and the brief together before building.")
        if conflicts := details.get("anchor_conflicts"):
            message += ("\nThe unbuilt graph also places material at requested air coordinates "
                        + json.dumps(conflicts, separators=(",", ":"))
                        + ". This is a plan prediction. Repair the graph and intent together. "
                        "Keep the user's point and direction fixed. Check cutter bounds and anchor offsets.")
        if delta := details.get("preview_failures"):
            message += ("\nThe rejected graph also has spatial conflicts (private preview, world mm). "
                        "Index 0 is solid count, checks begin at 1. Fix inputs and bindings together. "
                        "No document was changed. " + json.dumps(delta, separators=(",", ":")))
        if lost := details.get("lost_checks"):
            message += ("\nDiscarded trial. Previously passing spatial indices now failed or uncertain: "
                        + json.dumps(lost) + ". Next repair must use the retained earlier graph, "
                        "not the last trial. Preserve those checks.")
        elif details.get("kept_measured_draft"):
            message += "\nDiscarded trial. Apply the next patch to the retained earlier measured graph."
        if (drafts and drafts.base and not drafts.focus and not drafts.brief_pending
                and any(i["code"] in ("unused_node", "duplicate_node") for i in issues)):
            message += ("\nNo edit. Send a complete corrected plan without repair. Remove unused nodes and "
                        "parameters. An input patch cannot remove nodes.")
        elif drafts and drafts.base and not (trims and not drafts.focus and not drafts.brief_pending):
            message += drafts.hint()
        result = super().__new__(cls, message)
        result.diagnostic = details.copy()
        result.reference_issues = issues
        result.invalid_inputs = invalid
        if drafts and drafts.base:
            result.repair_base = drafts.base
            result.draft_signature = drafts.signature
        return result


def _pattern(node, seed):
    """Create independent placements of one solid. Never mutate the cached input."""
    from FreeCAD import Vector
    import Part

    name, count = node["id"], node["count"]
    if seed.ShapeType != "Solid" or len(seed.Solids) != 1:
        raise FeatureError("invalid_solid", "A pattern requires exactly one solid as its seed.",
                           f"{name}.input")
    if len(seed.Faces) * count > _MAX_FACES:
        raise FeatureError("limit", "Pattern exceeds the feature face limit.", f"{name}.count")
    tolerance = seed.getTolerance(1)  # Maximum local tolerance on the kernel shape.
    linear = node["op"] == "linear_pattern"
    if not linear:
        pivot = Vector(*node["origin"])
        axis = Vector(*AXES[node["axis"]])
        span = node["angle"]
        increment = span / (count if abs(span) == 360 else count - 1)
    instances = [seed.copy()]
    for index in range(1, count):
        instance = seed.copy()
        if linear:
            instance.translate(Vector(*(index * d for d in node["step"])))
        else:
            instance.rotate(pivot, axis, index * increment)
        # Every pair i,j has the same separation as 0,j-i: all placements
        # are powers of the same rigid transform. Include non-neighbours.
        distance = seed.distToShape(instance)[0]
        if not math.isfinite(distance) or distance <= tolerance:
            raise FeatureError("invalid_solid", f"Pattern instances 1 and {index + 1} touch or overlap. "
                               "Increase their separation or move the seed away from the axis.", name)
        instances.append(instance)
    return Part.makeCompound(instances)


def _unwrap(shape):
    # Each sequential OCC cut can add a new singleton compound. Keep real
    # assemblies and any lower-dimensional siblings intact.
    while not shape.isNull() and shape.ShapeType == "Compound":
        children = shape.childShapes()
        if len(children) != 1 or children[0].ShapeType not in ("Solid", "Compound"):
            break
        shape = children[0]
    return shape


def _intervals(shape):
    """A failed optional measurement must not replace the original rejection."""
    try:
        box = shape.optimalBoundingBox(False, False)
        return [[round(getattr(box, axis + side), 7) for side in ("Min", "Max")] for axis in "XYZ"]
    except Exception:
        return "unavailable"


def _check_body_joins(nodes, shapes, output, *, require_single=False):
    """Check new single-body unions before a later addition can mask a failed join.

    A group of tools used on the right of a cut, or a pattern of instances,
    may legitimately remain separate. Only follow the material of the output.
    Saved plans are replayed with their original semantics.
    """
    if len(shapes[output].Solids) != 1 and not require_single:
        return  # Final multibody results have their own quality and assembly rules.
    body = {output}
    by_id = {n["id"]: n for n in nodes}
    for node in reversed(nodes):
        name, op = node["id"], node["op"]
        if name not in body:
            continue
        if op in ("translate", "rotate", "attach", "add_arch"):
            body.add(node["input"])
        elif op == "cut":
            body.add(node["left"])
        elif op == "union":
            a, b = node["left"], node["right"]
            body.update((a, b))
            if len(shapes[name].Solids) == 1 or any(len(shapes[k].Solids) != 1 for k in (a, b)):
                continue
            from agent.cad_helpers import _union_diagnostic
            try:
                detail = _union_diagnostic(shapes[a], shapes[b])
            except Exception:
                detail = ""
            sources = []
            for key in (a, b):
                source = by_id[key]
                if source["op"] == "cut":
                    stock, tool = shapes[source["left"]], shapes[source["right"]]
                    sources.append(f"Check {key}: stock XYZ {_intervals(stock)}, cutter XYZ {_intervals(tool)}.")
            raise FeatureError(
                "disconnected_join",
                f"{name}: {a} and {b} remain separate. "
                + ("Expected a single solid. " if require_single else "A later operation masks this. ")
                + detail + " "
                + " ".join(sources) + " Check cut direction and anchors. If a bridge is intentional, "
                "join it first and then add the other body. Keep requested dimensions.",
                name, node=name, operation=op,
            )


def _cut(node, left, right):
    # A positive total volume difference can mask a missing hole. Check every
    # solid in the cutter, including patterns that have subsequently moved.
    cutters = right.Solids
    result = left
    for index, tool in enumerate(cutters if len(cutters) > 1 else [right], 1):
        before = result.Volume
        stock = result
        result = _unwrap(stock.cut(tool))
        if not result.isNull() and result.Volume >= before - 1e-8:
            which = f" instance {index} of {len(cutters)}" if len(cutters) > 1 else ""
            raise FeatureError("empty_cut", f"Cut{which} removed no material. World X,Y,Z intervals (mm) "
                               f"of remaining stock: {_intervals(stock)}, cutter: {_intervals(tool)}. Check anchors, "
                               "direction and penetration. Surface contact alone cannot cut.", node["id"])
        if result.isNull() or not result.Solids:
            break  # The ordinary single-feature validity check rejects this result.
        if len(result.Faces) > _MAX_FACES:
            raise FeatureError("limit", "Cut exceeds the feature face limit.", node["id"])
    return result


def _add_arch(node, support):
    import Part
    from FreeCAD import Vector
    from core.arch_feature import Arch

    arch = Arch.from_node(node)
    for u in (-arch.half, arch.half):
        seat = arch.point(u, -arch.inset)
        if not support.isInside(Vector(*seat), 1e-6, False):
            raise FeatureError("disconnected_join", f"Seat {seat} is not inside {node['input']}. "
                               "Check the chosen side, span and in-plane offset. "
                               "Both feet must penetrate material.", node["id"])
    path = [[Vector(*p) for p in segment] for segment in arch.path()]
    edges = [Part.makeLine(*pts) if len(pts) == 2 else Part.Arc(*pts).toShape() for pts in path]
    rim = Part.makeCircle(arch.radius, path[0][0], path[0][1]-path[0][0])
    rail = Part.Wire(edges).makePipeShell([Part.Wire([rim])], True, False)
    length = 2*(arch.inset + arch.rise + arch.half - 2*arch.bend) + math.pi*arch.bend
    if (len(rail.Solids) != 1 or not rail.isValid()
            or not math.isclose(rail.Volume, math.pi*arch.radius**2*length, rel_tol=1e-6)):
        raise FeatureError("invalid_solid", "Unreliable round span. Check section and bend radii.", node["id"])
    result = support.fuse(rail)
    if len(result.Solids) > len(support.Solids) or not support.Volume < result.Volume < support.Volume + rail.Volume:
        raise FeatureError("disconnected_join", "No reliable volumetric join for the two feet.", node["id"])
    return result


def _evaluate(node, shapes):
    from FreeCAD import Vector
    import Part

    op = node["op"]
    if op == "box":
        return Part.makeBox(*node["size"], Vector(*node["origin"]))
    if op == "cylinder":
        direction = node["direction"] if "direction" in node else AXES[node["axis"]]
        return Part.makeCylinder(node["radius"], node["height"], Vector(*node["origin"]),
                                 Vector(*direction))
    if op == "arc_sweep":
        from core.arc_sweep import Arc
        arc = Arc.from_node(node)
        rim = Part.makeCircle(arc.radius, Vector(*node["start"]), Vector(*arc.tangent))
        disk = Part.Face(Part.Wire([rim]))
        return disk.revolve(Vector(*arc.center), Vector(*arc.normal), math.degrees(arc.angle))
    if op == "add_arch":
        return _add_arch(node, shapes[node["input"]])
    if op in ("extrude", "revolve"):
        plane = node["plane"]
        origin = Vector(*node["origin"])
        points = [origin + Vector(*rotate_vec(u, v, 0, plane)) for u, v in node["profile"]]
        face = Part.Face(Part.makePolygon([*points, points[0]]))
        if op == "extrude":
            return face.extrude(Vector(*(node["distance"] * d for d in PLANE_NORMAL[plane])))
        # OCC takes a positive sweep. Reverse the direction for a negative
        # angle, with the axis always passing through the workplane origin.
        angle = node["angle"]
        sign = 1 if angle > 0 else -1
        u, v = (sign, 0) if node["axis"] == "U" else (0, sign)
        direction = Vector(*rotate_vec(u, v, 0, plane))
        return face.revolve(origin, direction, abs(angle))
    if op in PATTERN_OPS:
        return _pattern(node, shapes[node["input"]])
    if op == "attach":
        from agent.feature_references import attach

        return attach(node, shapes)
    if op == "translate":
        result = shapes[node["input"]].copy()
        result.translate(Vector(*node["offset"]))
        return result
    if op == "rotate":
        result = shapes[node["input"]].copy()
        result.rotate(Vector(*node["origin"]), Vector(*AXES[node["axis"]]), node["angle"])
        return result
    left, right = shapes[node["left"]], shapes[node["right"]]
    if op == "cut":
        return _cut(node, left, right)
    if op == "union":
        return left.fuse(right)
    if op == "intersect":
        return left.common(right)
    raise ValueError("Unknown operation")


@dataclass
class Model:
    record: str
    shapes: dict
    rebuilt: list[str]
    local_summary: str = ""
    protected: tuple = ()
    clearance_readings: tuple = ()

    def verify_clearances(self, shape):
        if self.protected:
            from agent.cut_review import verify_clearances
            self.clearance_readings = ()
            self.clearance_readings = tuple(verify_clearances(self.protected, shape))

    @property
    def shape(self):
        return self.shapes[decode(self.record)["output"]]

    def publish(self, doc):
        from agent.cad_helpers import cq_show

        # Retain object identity after a user renames the output.
        old = _owned(doc)
        obj = cq_show(self.shape.copy(), old[0].Label if old else "Features", doc)
        if _PROPERTY not in obj.PropertiesList:
            obj.addProperty("App::PropertyString", _PROPERTY, "CadAgent", "Versioned feature plan")
        obj.CadAgentPlan = self.record
        obj.setEditorMode(_PROPERTY, 1)
        doc.recompute()
        if self.protected:
            self.verify_clearances(obj.Shape)
        return obj


def _owned(doc):
    from agent.cad_helpers import _CQ_OBJ_PREFIX

    objects = [o for o in doc.Objects if o.Name.startswith(_CQ_OBJ_PREFIX)] if doc else []
    if len(objects) > 1:
        raise FeatureError("ambiguous_target", "Ambiguous feature output. Use a single CadAgent object.", "document")
    if objects:
        from agent.verification import parent_transform
        if parent_transform(objects[0]) is not None:
            raise FeatureError("ambiguous_target", "A transformed parent would change world coordinates.", "document")
    return objects


def editor_state(doc):
    """Detached editor input, kept separate from the mutable document and session variables."""
    if not doc or not any(getattr(o, _PROPERTY, "") for o in doc.Objects):
        return None
    objects = _owned(doc)
    record = getattr(objects[0], _PROPERTY, "") if objects else ""
    if not record:
        return None
    plan = decode(record)
    compile_plan(plan)
    obj = objects[0]
    return dict(target=f"{doc.Name}.{obj.Name}", identity=f"{doc.Uid}:{obj.ID}",
                record=record, plan=plan)


def driver_guard(doc, live):
    """Remember the specific parameterized output before a Python extension runs."""
    from agent.verification import _output
    state = editor_state(doc)
    if not state or state["identity"] != live["identity"] or state["target"] != live["target"]:
        return None
    plan = state["plan"]
    if not plan.get("params") and not any(
            node.get("dimensions") or node.get("keep_clear") or node["op"] == "attach" for node in compile_plan(plan)):
        return None
    return state, _output(doc, state["target"].partition(".")[2])[1].copy()


def retained_graph(doc, guard):
    """A matching body alone cannot prove a Python edit retained the parametric model."""
    from agent.verification import _output
    state, original = guard
    try:
        if editor_state(doc) != state:
            return False
        _confirm_geometry(_output(doc, state["target"].partition(".")[2])[1], original)
        return True
    except Exception:
        return False


def check_candidate(model, review):
    """Reject provable mismatches on a complete graph before publishing anything.

    A partial or unknown measurement never becomes a pass. The normal post-edit
    review of the actual document remains authoritative.
    """
    check_targets(model.shape, review, decode(model.record)["output"],
                  require_material=bool(getattr(review, "creation_record", None)))


def check_targets(shape, review, output, *, require_material=False):
    from core.design_checks import measure_requirements

    specs = [{k: v for k, v in row.items() if k not in ("source", "inherited")}
             for row in review.requirements.rows if row["kind"] != "unknown"]
    if require_material and (sum(target["kind"] == "material" for target in specs) != 1
                             or len(specs) != len(review.requirements.rows)):
        raise FeatureError("measurement_unavailable", "Missing material reference.", "output", node=output)
    if not specs:
        return
    failures = []
    for target, measured in zip(specs, measure_requirements(shape, specs), strict=True):
        if target["kind"] == "cut_section" and measured["status"] != "pass":
            from agent.build_events import notify
            confirmed = measured["status"] == "fail"
            notify("miss", "section" if confirmed else "uncertain")
            issue = FeatureError("target_mismatch" if confirmed else "measurement_unavailable",
                                 "Final solid, world mm. " + measured["measured"] +
                                 ". Keep user constraints fixed. Do not infer dimensions from the tool.",
                                 "output", node=output)
            issue.diagnostic["section_issue"] = dict(target=target, status=measured["status"])
            raise issue
        if require_material and (measured["status"] != "pass" or not measured.get("measured")):
            raise FeatureError("target_mismatch" if measured["status"] == "fail" else "measurement_unavailable",
                               f"Confirm {target['kind']} against the reference before publication. "
                               + measured["measured"], "output", node=output)
        if measured["status"] == "fail":
            failures.append(f"Expected {json.dumps(target, ensure_ascii=False)}, measured {measured['measured']}")
    if failures:
        raise FeatureError("target_mismatch", " | ".join(failures[:4]) +
                           ". Correct the plan and resubmit it. No document was changed.",
                           "output", node=output)


def _check_dimensions(node, shapes, measured):
    """Verify links against upstream world geometry, including reused private shapes."""
    if not node.get("dimensions"):
        return
    from core.feature_dimensions import parse_dimension, quantity
    from core.spatial_checks import _bounds
    for token, target in node["dimensions"].items():
        source, field, axis = parse_dimension(token)
        try:
            if source not in measured:
                measured[source] = _bounds(shapes[source])
            actual = quantity(*measured[source], field, axis)
        except Exception as exc:
            raise FeatureError("unresolved_dimension", f"Cannot measure {token} on its source.",
                               f"{node['id']}.{token}") from exc
        if not math.isclose(actual, target, abs_tol=1e-5, rel_tol=0):
            raise FeatureError("dimension_mismatch", f"{token} expected {target:.9g} mm, "
                               f"measured {actual:.9g} mm on its source. Check the source geometry.",
                               f"{node['id']}.{token}")


def _build(plan, previous=None, dirty=None, *, submitted=False, preserve=None, requirements=(), evaluation=None):
    from core.feature_bindings import compile_submission
    from core.plan_preflight import preflight

    nodes = compile_submission(plan, preserve=preserve) if submitted else compile_plan(plan)
    record = json.dumps({"version": 1, "plan": plan}, separators=(",", ":"), allow_nan=False)
    if len(record) > _MAX_LENGTH:
        raise FeatureError("limit", "Feature plan is too large.")
    if submitted or dirty is not None:
        from agent.build_events import proposing
        proposing(nodes, dirty)
    preflight(nodes, requirements)
    if submitted or dirty is not None:
        from agent.build_events import notify
        notify("build")
    cache = dict(previous.shapes) if previous else {}
    if evaluation is not None:
        cache = evaluation.start(nodes)
    rebuilt = []
    measured = {}
    cut_instances = 0
    for node in nodes:
        name = node["id"]
        try:
            _check_dimensions(node, cache, measured)
            # Count all uses, even when only part of the graph is dirty. A
            # saved edit must remain rebuildable without the in-memory cache.
            if node["op"] == "cut":
                count = len(cache[node["right"]].Solids)
                if count > 1:
                    cut_instances += count
                    if cut_instances > MAX_PATTERN_INSTANCES:
                        raise FeatureError("limit", "Multi-solid cut budget exceeded.", f"{name}.right")
            if previous and name not in dirty or evaluation is not None and name in cache:
                continue
            shape = _unwrap(_evaluate(node, cache))
            if (shape.isNull() or not shape.Solids or not shape.isValid()
                    or not math.isfinite(shape.Volume) or shape.Volume <= 0):
                raise FeatureError("invalid_solid", f"Feature {name} ({node['op']}) produced no valid solid. "
                                   "Check overlap and dimensions of its inputs.", name)
            if len(shape.Faces) > _MAX_FACES:
                raise FeatureError("limit", "Result exceeds the feature complexity limit.", name)
            if node["op"] in PATTERN_OPS:
                if len(shape.Solids) != node["count"]:
                    raise FeatureError("invalid_solid", "Pattern lost one or more instances.", name)
                try:
                    shape.check(True)
                except ValueError as exc:
                    raise FeatureError("invalid_solid", "Pattern failed strict geometry checks. "
                                       "Check for touching or overlapping instances.", name) from exc
            elif node["op"] in ("revolve", "arc_sweep", "add_arch"):
                # Topological validity alone misses radial faces that overlap
                # within OCC's tolerance. The gap depends on the profile too.
                try:
                    shape.check(True)
                except ValueError as exc:
                    raise FeatureError(
                        "invalid_solid", "Sweep or revolution failed the kernel's strict geometry check. "
                        "Check for self-intersections or nearly coincident sweep faces.", name,
                    ) from exc
        except FeatureError as exc:
            exc.diagnostic.update(node=name, operation=node["op"])
            raise
        except Exception as exc:
            raise FeatureError("kernel_error", f"Feature {name} ({node['op']}): {exc}", name,
                               node=name, operation=node["op"]) from exc
        cache[name] = shape
        rebuilt.append(name)
    if submitted:
        _check_body_joins(nodes, cache, plan["output"])
    from agent.cut_review import protected_regions
    model = Model(record, cache, rebuilt, protected=protected_regions(nodes, cache))
    if model.protected:
        model.verify_clearances(cache[plan["output"]])
    return model


def _confirm_geometry(live, expected):
    # Equality of bounding boxes, total mass and even surface area alone can
    # miss relocated material. Test both directions, including on file reopen.
    from core.local_changes import _volume

    try:
        # Never equate a failed or non-solid Boolean with an empty difference.
        left, right = _volume(live), _volume(expected)
        same = (len(live.Solids) == len(expected.Solids)
                and math.isclose(left, right, rel_tol=0, abs_tol=1e-6)
                and math.isclose(live.Area, expected.Area, rel_tol=0, abs_tol=1e-6))
        if same:
            extra = _volume(live.cut(expected), allow_empty=True)
            missing = _volume(expected.cut(live), allow_empty=True)
            same = (extra + missing <= 1e-6
                    and math.isclose(left - right, extra - missing, rel_tol=0, abs_tol=1e-6))
    except Exception as error:
        raise FeatureError("comparison_failed", "Unable to establish solid equivalence. "
                           "Inspect both shapes before replacing the output.", "document") from error
    if not same:
        raise FeatureError("stale_plan", "Geometry differs from the saved plan. "
                           "Inspect changes before replacing it.", "document")


def prepare(args, doc, cached=None, *, regions=None, preview=None, preserve_bindings=False, requirements=(),
            evaluation=None):
    """Validate the request and evaluate the graph before opening any transaction."""
    from agent.verification import _output
    from core.local_changes import compare_changes, infer_regions

    if (not isinstance(args, dict) or set(args) - {"plan", "changes", "document", "description"}
            or ("plan" in args) == ("changes" in args)):
        raise FeatureError("invalid_request", "Supply either plan or changes, never both or arbitrary code.")
    for name in ("document", "description"):
        if not isinstance(args.get(name, ""), str):
            raise FeatureError("invalid_request", f"{name} must be text.", name)
    objects = _owned(doc)
    if "plan" in args:
        if regions is not None:
            raise FeatureError("invalid_request", "A local edit requires parameter changes to an existing plan.")
        prior = getattr(objects[0], _PROPERTY, "") if preserve_bindings and objects else ""
        return _build(args["plan"], submitted=True, preserve=decode(prior) if prior else None,
                      requirements=requirements, evaluation=evaluation)
    patch = args["changes"]
    if not isinstance(patch, dict) or not patch or len(patch) > 128:
        raise FeatureError("invalid_request", "changes must contain 1 to 128 parameter values.", "changes")
    record = getattr(objects[0], _PROPERTY, "") if objects else ""
    if not record:
        raise FeatureError("missing_plan", "No saved feature plan on the selected document.", "document")
    plan = decode(record)
    previous = cached if cached and cached.record == record else _build(plan)
    _, shape = _output(doc, objects[0].Name)
    _confirm_geometry(shape, previous.shape)
    params = plan.get("params", {})
    if all(type(v) in (float, int) and params.get(k) == v for k, v in patch.items()):
        raise FeatureError("invalid_request", "No parameter values changed.", "changes")
    for name in patch:
        if not impacted(plan, [name]):
            raise FeatureError("invalid_value", f"No features consume parameter {name!r}.", "changes")
    params.update(patch)
    dirty = set(impacted(plan, patch))
    model = _build(plan, previous, dirty, requirements=requirements)
    # Host-derived only. A model-supplied argument cannot widen this boundary.
    inferred = infer_regions(previous, model)
    delta = None
    if inferred:
        delta = compare_changes(shape, model.shape, inferred)
    if regions is not None or (preview is not None and delta is None):
        delta = compare_changes(shape, model.shape, regions)
    if delta is not None:
        if preview is not None:
            preview.update(delta, rebuilt=model.rebuilt, inferred_regions=inferred)
        if inferred or regions is not None:
            scope = "user" if regions is not None else "affected feature"
            model.local_summary = (f"Material changes within {scope} bounds. "
                                   f"Added {delta['added_volume']:.9g}, removed {delta['removed_volume']:.9g} mm3.")
    return model


def reassess_change(state, design_state, shape=None):
    """Re-measure previous, validated targets. Do not reinterpret them as a new mandate."""
    from agent.design_state import bare, current_shape, previous_constraints
    from core.design_checks import measure_requirements

    if not design_state or any(not state.get(k) or state[k] != design_state.get(k)
                               for k in ("target", "identity")):
        return None
    try:
        rows = previous_constraints(design_state)
        if not rows:
            return None
        if shape is None:
            doc, label, shape = current_shape(state["target"])
            obj = doc.getObject(label.partition(".")[2])
            if f"{doc.Uid}:{obj.ID}" != state["identity"]:
                return None
        evidence = measure_requirements(shape, [bare(row) for row in rows])
        return dict(target=state["target"], revision=design_state["revision"],
                    rows=[{**row, **obs} for row, obs in zip(rows, evidence, strict=True)])
    except (ValueError, KeyError, TypeError, AttributeError, ReferenceError, RuntimeError, RecursionError):
        return None


def preview_changes(state, changes, *, design_state=None):
    """Evaluate a detached draft against the live target. Nothing is published or cached."""
    import FreeCAD
    doc = FreeCAD.ActiveDocument
    current = editor_state(doc)
    if not current or not isinstance(state, dict) or any(
            current[k] != state.get(k) for k in ("target", "identity", "record")):
        raise FeatureError("stale_plan", "Active model changed. Reopen the editor.", "document")
    result = {}
    model = prepare({"changes": changes}, doc, preview=result)
    from agent.parameter_review import ParameterPreview
    result["draft"] = ParameterPreview.capture(doc, current, changes, model)
    result["report"] = reassess_change(current, design_state, model.shape)
    return result


def replay(record, doc):
    """A structured history segment never enters Python execution."""
    return _build(decode(record)).publish(doc)
