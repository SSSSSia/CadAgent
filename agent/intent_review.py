"""One creation brief per user revision. No grants of edit authority or stored CAD objects."""
from __future__ import annotations

import json
import re

from agent.design_state import capture_design, current_shape, same_output
from core.design_intent import (
    CHECK_GUIDE, CONCEPT_GUIDE, GUIDE, MAX_CHECKS, POINT_GUIDE, RELATION_GUIDE,
    DesignBrief, distinct_requirements, explicit_solid_count, needs_intent, specifies_access,
)
from core.feature_plan import FeatureError
from core.spatial_checks import failure_deltas, measure_spatial


def _draft_snapshot(doc, label, shape):
    """A lightweight identity for one open-ended draft, never a design verification."""
    import math
    obj = doc.getObject(label.partition(".")[2])
    if not getattr(getattr(obj, "ViewObject", None), "Visibility", True):
        raise ValueError("The result is hidden. Show the finished solid with cq_show.")
    box = shape.optimalBoundingBox(False, False)
    size = tuple(getattr(box, axis + "Length") for axis in "XYZ")
    if not all(math.isfinite(v) and v > 0 for v in (*size, shape.Volume)):
        raise ValueError("Publish a solid with a positive volume and finite dimensions.")
    return dict(target=label, identity=(doc.Uid, obj.ID), stamp=obj.Shape.hashCode(), size=size)


def _preflight_reference(proposed, rows):
    """Check the proposed contract against the user's material, never the generated plan.

    A contradiction here is a brief error. It would be wrong to freeze it and
    repeatedly change the geometry to satisfy an impossible pair of targets.
    Absence of a reliable reference provides no evidence in either direction.
    """
    materials = [r for r in rows if r["kind"] == "material"]
    if len(materials) != 1 or any(r.get("inherited") or r["kind"] == "unknown" for r in rows):
        return
    from core.material_checks import material_reference

    try:
        reference = material_reference(materials[0], [r for r in rows if r["kind"] == "bore_group"])
        measurements = measure_spatial(reference, proposed)
    except Exception:
        return  # The independent candidate and document gates still run.
    conflicts = []
    for i, row in enumerate(measurements):
        if row["status"] == "fail":
            spec = {k: v for k, v in row["spec"].items() if k != "node"}
            conflicts.append({"path": f"checks[{i-1}]" if i else "solids", "spec": spec,
                              "reference": row["measured"]})
    if conflicts:
        issue = FeatureError(
            "invalid_intent",
            "The proposed checks conflict with the user's explicit material. No plan ran. "
            "Correct the brief using the reference readings below, without changing the design. "
            + json.dumps(conflicts, separators=(",", ":")), "intent." + conflicts[0]["path"])
        issue.diagnostic.update(intent_issue="reference_conflict", reference_conflicts=conflicts)
        raise issue


def _anchor_conflicts(request, plan):
    explicit = [p for p in distinct_requirements(request) if "at" in p]
    if not explicit or not plan:
        return []
    from core.witness_regions import Regions
    try:
        return Regions(plan).anchor_conflicts(explicit)
    except (ArithmeticError, ValueError, TypeError, RecursionError):
        return []  # Do not infer a plan fault from an ambiguous or invalid graph.


class IntentReview:
    """Only the synchronous host can bind, measure and publish these hypotheses."""

    def __init__(self, request, *, dimensional=False, reference_rows=()):
        self.request = request
        requirements = list(distinct_requirements(request))
        self.anchors = (requirements if 0 < len(requirements) <= MAX_CHECKS and all(
            p.get("kind") == "opening" and "at" in p and "axis" in p for p in requirements) else [])
        self._reference_points = False
        self.using_reference = False
        if reference_rows and not self.anchors:
            from core.reference_points import reference_points
            self.anchors = reference_points(reference_rows, requirements)
            self._reference_points = bool(self.anchors)
        # Keep literal fields available for user coordinates, image/selection
        # references and dimensions even if extraction only covered part of them.
        self._prefer_automatic = not dimensional and not re.search(r"\d|\[(?:mark|image)\b", request, re.I)
        self._concept = (self._prefer_automatic and not reference_rows and not requirements
                         and not needs_intent(request, dimensional=True))
        self.derived = False
        self.brief = self.live = None
        self._proposal = None
        self.readings = []
        self.refills = []
        self.clearances = []
        self.cut_sections = []
        self.stage = "pending"
        self.failures = 0
        self.preflight_failures = 0
        self.replanning = False
        self.direct = False
        self.adjustments = []
        self.trial_used = False
        self.preview_used = False
        self.restoration_failed = False
        self.invalid_issue = ""
        self.invalid_witnesses = []
        self.reference_conflicts = []
        self.anchor_conflicts = []
        self.reasons = []

    @property
    def concept(self):
        return self._concept and self.automatic

    @property
    def automatic(self):
        # If the analytic selector is unavailable, a second declaration for
        # the same unbuilt graph may use literal points. Never after locking.
        return self._prefer_automatic and self.invalid_issue != "witness"

    def needs_reply(self):
        """Leave non-geometric deliverables to the model, never assume they are done."""
        from agent.request_context import requested_capability
        from core.design_action import polite_request
        return (requested_capability("capture_view", self.request)
                or requested_capability("analyze_image", self.request)
                or bool(re.search(r"[?？]", self.request) and not polite_request(self.request))
                or bool(re.search(
                    r"解释|说明|理由|描述|汇报|报告|总结|概述|列出|给出|告诉|计算|比较|对比|分析|建议|示例|代码|步骤|"
                    r"\b(?:explain|describe|why|report|list|summari[sz]e|summary|compute|calculate|compare|"
                    r"suggest|code|steps)\b",
                    self.request, re.I)))

    def context(self, *, brief_only=False, allow_python=True):
        if not self.brief:
            required = list(distinct_requirements(self.request))
            if count := explicit_solid_count(self.request):
                required.append({"solids": count["value"]})
            guide = GUIDE.partition("\n")[2] if brief_only else GUIDE
            if self.replanning:
                return ("\n" + GUIDE + "\nThe previous feature plans never built. Start over from the user's "
                        "request with one execute_code call. Use a simpler construction and keep all requested "
                        "functions. Include 1-12 intent.checks with literal world mm points for the essential "
                        "material, connections and usable spaces. The host checks the result.\n" + CHECK_GUIDE)
            if self.anchors:
                # The graph tool has no check list when every explicit relation
                # is already grounded. Keep the extension interface independent.
                guide = ("Supply intent={assumptions:[brief design choices in the user's language],"
                         "solids:final solid count} with apply_features. The host supplies the fixed checks "
                         "in world mm. Keep their positions unchanged. Publish one complete result. "
                         "For execute_code only, also include intent.checks with the fixed checks. "
                         "Fixed checks: " + json.dumps(self.anchors, separators=(",", ":")))
            elif self.concept:
                guide += "\n" + CONCEPT_GUIDE
                if allow_python:
                    guide += ("\nOnly for execute_code include 1-12 intent.checks with literal points.\n"
                              + CHECK_GUIDE)
            else:
                guide += "\nInclude intent.checks with 1-12 geometric checks."
                guide += "\n" + (RELATION_GUIDE if self.automatic else POINT_GUIDE)
                guide += "\n" + CHECK_GUIDE
            return "\n" + guide + ("\nExplicit relations: " + json.dumps(required) if required else "")
        action = ("Already measured on the document. Do not rebuild. Report the assumptions and limits."
                  if self.live else "Repair the geometry only. Omit intent. The original checks still apply.")
        return "\nFrozen AI hypotheses in world mm. " + action + "\n" + self.brief.context()

    def bind(self, args, review):
        """Freeze criteria even if the following compilation or edit fails."""
        if self.live:
            raise FeatureError("published_design", "The checked result is already published. Do not rebuild.")
        if self.direct:
            if review or "code" not in args or args.get("document") or "intent" in args:
                raise FeatureError("invalid_request", "Call execute_code with code and optional description only.")
            return
        if "intent" in args or not self.brief:
            try:
                rows = review.requirements.rows if review else []
                payload = args.pop("intent", None)
                original = payload
                derived = False
                from_reference = False
                if (self.anchors and "code" not in args and "plan" in args and isinstance(payload, dict)
                        and payload.keys() == {"assumptions", "solids"}):
                    payload = dict(payload, checks=self.anchors)
                    from_reference = self._reference_points
                if self.brief and (self.brief.witnesses or self.derived):
                    # Never resample after a repair, even when the original
                    # symbolic declaration is repeated alongside a new graph.
                    if payload == self._proposal or payload == self.brief.data:
                        return
                    raise FeatureError("frozen_intent", "Omit intent. Original sample points are locked.", "intent")
                plan = args.get("plan") if "code" not in args and not self.brief else None
                if (self.concept and all(row["kind"] == "cut_section" for row in rows)
                        and plan is not None and isinstance(payload, dict)
                        and payload.keys() - {"openings"} == {"assumptions", "solids"}):
                    from core.concept_checks import declared_checks
                    payload = dict(payload)
                    openings = payload.pop("openings", [])
                    payload["checks"] = declared_checks(
                        plan, payload["solids"], openings, inferred=not rows and not specifies_access(self.request))
                    derived = True
                proposed = DesignBrief.freeze(self.request, rows, payload, plan=plan)
                if not self.brief:
                    if from_reference and len([r for r in rows if r["kind"] == "material"]) != 1:
                        raise FeatureError("invalid_intent", "The reference is unavailable. Supply explicit checks.",
                                           "intent")
                    _preflight_reference(proposed, rows)
            except FeatureError as exc:
                if not self.brief and exc.diagnostic["code"] != "invalid_intent":
                    # Locating an automatic point can compile the graph.
                    # A graph fault here did not evaluate a hypothesis.
                    self.preflight_failures += 1
                    self.invalid_issue = ""
                    self.invalid_witnesses = []
                    self.reference_conflicts = []
                    self.anchor_conflicts = []
                    raise
                if not self.brief:
                    self.invalid_issue = exc.diagnostic.get("intent_issue", "format")
                    self.invalid_witnesses = exc.diagnostic.get("witness_bounds", [])
                    self.reference_conflicts = exc.diagnostic.get("reference_conflicts", [])
                    self.anchor_conflicts = []
                    if exc.diagnostic["code"] == "invalid_intent":
                        self.anchor_conflicts = _anchor_conflicts(self.request, plan)
                        if self.anchor_conflicts:
                            exc.diagnostic["anchor_conflicts"] = self.anchor_conflicts
                        if plan and isinstance(payload, dict) and payload.get("solids") == 1:
                            from core.concept_checks import join_gap
                            from core.witness_regions import Regions
                            try:
                                if gap := join_gap(Regions(plan)):
                                    exc.diagnostic["join_gap"] = gap
                            except (ArithmeticError, ValueError, TypeError, RecursionError):
                                pass  # Preserve the primary diagnosis.
                self.failures += 1
                raise
            if self.brief and proposed != self.brief:
                self.failures += 1
                raise FeatureError("frozen_intent", "The design brief is locked. Omit intent and fix the geometry.",
                                   "intent")
            self.invalid_witnesses = []
            self.reference_conflicts = []
            self.anchor_conflicts = []
            self.invalid_issue = ""
            if proposed.witnesses or derived:
                from copy import deepcopy
                self._proposal = deepcopy(original if derived else payload)
            if not self.brief:
                self.using_reference = from_reference
                self.derived = derived
            self.brief = proposed
            self.replanning = False

    def check(self, shape, model=None):
        """Check a candidate before graph publication or transaction commit."""
        from agent.build_events import notify, observed_miss
        notify("measure")
        self.readings = measure_spatial(shape, self.brief)
        from agent.cut_review import refilled_regions
        self.refills = refilled_regions(model, shape, self.brief)
        self.clearances = [dict(r) for r in getattr(model, "clearance_readings", ())]
        self.cut_sections = []
        self.stage = "candidate"
        failures = [r for r in self.readings if r["status"] != "pass"]
        if failures:
            observed_miss(failures)
        return failures

    def rejection(self, failures, *, focus=(), hint=""):
        self.failures += 1
        for failure in failures:
            actual = failure["measured"]
            mode = ("uncertain" if failure["status"] == "unknown" else
                    "outside" if "location" in actual else "direction" if actual.get("conflicts") else
                    "unsealed" if actual.get("sealed") is False else
                    "blocked" if actual.get("sealed") is True else
                    "wall" if actual.get("missing_walls") else
                    "obstruction" if "path_clearance" in actual else "coverage" if "clearance" in actual
                    else "other")
            self.reasons.append(failure["spec"]["kind"] + "." + mode)
        # All conditions are already in the locked context. Return a compact
        # measured delta for each failure, without repeating the whole brief.
        detail = json.dumps(failure_deltas(self.readings), ensure_ascii=False, separators=(",", ":"))
        if self.refills:
            detail += " Later material inside an earlier removal (informational, mm3): " + json.dumps(
                self.refills, separators=(",", ":"))
        node = focus[0] if focus else ""
        error = FeatureError("spatial_mismatch",
                             "Spatial checks failed or were inconclusive (world mm). "
                             "Index 0 is solid count, checks begin at 1. "
                             "Keep criteria fixed. Repair only the implicated features. " + hint + " " + detail,
                             "intent.checks", node=node)
        # Only the host can supply these indices. The same frozen brief is
        # used for every attempt in the current turn.
        error.diagnostic["passed_checks"] = [i for i, r in enumerate(self.readings) if r["status"] == "pass"]
        if focus:
            error.diagnostic["focus"] = list(focus)
        from agent.wall_trace import classify
        failures_by_wall = [issue for row in failures if (issue := classify(row))]
        if failures_by_wall:
            error.diagnostic["wall_failures"] = failures_by_wall
        return error

    def tentative(self, doc, name, model=None, review=None, *, existing=()):
        """Read actual world geometry inside the open transaction, including Python output."""
        from agent.feature_model import check_targets
        from agent.verification import checked_output

        try:
            label, shape = checked_output(doc, name, model, existing)
        except ValueError:
            self.failures += 1
            raise
        if self.direct:
            # A direct sketch has no invented acceptance points. Validate the
            # published solid and measure its actual extent inside the transaction.
            return _draft_snapshot(doc, label, shape)
        if self.using_reference and not review:
            raise FeatureError("measurement_unavailable", "The original material reference is missing.", "output")
        if review:
            check_targets(shape, review, name, require_material=self.using_reference)
        failures = self.check(shape, model)
        if failures:
            raise self.rejection(failures)
        from agent.cut_review import section_observations
        self.cut_sections = section_observations(model, shape)
        live = capture_design(label)
        if not live or live["target"] != label:
            raise ValueError("No stable identity for the planned output.")
        return live

    def committed(self, live):
        self.live = live
        self.stage = "document"

    def fresh(self):
        if not self.live or self.stage != "document":
            return False
        try:
            name = self.live["target"]
            if self.direct:
                doc, label, shape = current_shape(name)
                if self.live == _draft_snapshot(doc, label, shape):
                    return True
            elif same_output(self.live, capture_design(name)):
                _, _, shape = current_shape(name)
                self.readings = measure_spatial(shape, self.brief)
                if all(r["status"] == "pass" for r in self.readings):
                    return True
        except Exception:
            pass
        self.stage = "stale"
        return False

    def report(self, original=None):
        """A separate, display-only evidence channel. Never merge into inherited user rows."""
        if not self.brief and not self.invalid_issue:
            return original
        report = dict(original or {"rows": [], "target": (self.live or {}).get("target", "")})
        if not self.brief:
            report["intent"] = {"stage": "pending", "issue": self.invalid_issue,
                                "witness_bounds": self.invalid_witnesses,
                                "reference_conflicts": self.reference_conflicts,
                                "anchor_conflicts": self.anchor_conflicts}
        else:
            report["intent"] = {
                "stage": self.stage, "sources": list(self.brief.sources),
                "reference_points": self.using_reference,
                "graph_checks": self.derived,
                "assumptions": self.brief.data["assumptions"], "readings": self.readings,
                "adjustments": self.adjustments.copy(), "refills": [dict(r) for r in self.refills],
                "clearances": [dict(r) for r in self.clearances],
                "witnesses": [dict(index=i, field=k, source=value) for i, k, value in self.brief.witnesses],
            }
            if self.stage == "document" and self.live:
                if self.cut_sections:
                    report["intent"]["cut_sections"] = [dict(r) for r in self.cut_sections]
                # The observation comes only from the published shape snapshot.
                # Never display the planned envelope as measured dimensions.
                bounds = self.live.get("snapshot", {}).get("bounds", {})
                if all(k in bounds for k in "XYZ"):
                    report["intent"]["size_mm"] = [bounds[k][1]-bounds[k][0] for k in "XYZ"]
        if self.restoration_failed:
            report["restore_failed"] = True
        if self.stage == "stale":
            report["stale"] = True
        coverage = dict(report.get("coverage", {}))
        coverage["complete"] = False
        coverage["reasons"] = [*coverage.get("reasons", []), "assumptions"]
        report["coverage"] = coverage
        return report
