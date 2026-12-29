"""One creation brief per user revision. No grants of edit authority or stored CAD objects."""
from __future__ import annotations

import json
import re

from agent.design_state import capture_design, current_shape, same_output
from core.design_intent import DesignBrief, GUIDE, explicit_relations, explicit_solid_count
from core.feature_plan import FeatureError
from core.spatial_checks import failure_deltas, measure_spatial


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


class IntentReview:
    """Only the synchronous host can bind, measure and publish these hypotheses."""

    def __init__(self, request):
        self.request = request
        self.brief = self.live = None
        self.readings = []
        self.stage = "pending"
        self.failures = 0
        self.adjustments = []
        self.trial_used = False
        self.preview_used = False
        self.restoration_failed = False
        self.invalid_issue = ""
        self.invalid_witnesses = []
        self.reference_conflicts = []
        self.reasons = []

    def needs_reply(self):
        """Leave non-geometric deliverables to the model, never assume they are done."""
        from agent.request_context import requested_capability
        return (requested_capability("capture_view", self.request)
                or requested_capability("analyze_image", self.request)
                or bool(re.search(
                    r"解释|说明|理由|描述|汇报|报告|总结|概述|列出|给出|告诉|计算|比较|对比|分析|建议|示例|代码|步骤|[?？]|"
                    r"\b(?:explain|describe|why|report|list|summari[sz]e|summary|compute|calculate|compare|"
                    r"suggest|code|steps)\b",
                    self.request, re.I)))

    def context(self, *, brief_only=False):
        if not self.brief:
            required = [spec for _, spec in explicit_relations(self.request)]
            if count := explicit_solid_count(self.request):
                required.append({"solids": count["value"]})
            guide = GUIDE.partition("\n")[2] if brief_only else GUIDE
            return "\n" + guide + ("\nExplicit relations: " + json.dumps(required) if required else "")
        action = ("Already measured on the document. Do not rebuild. Report the assumptions and limits."
                  if self.live else "Repair the geometry only. Omit intent. The original checks still apply.")
        return "\nFrozen AI hypotheses in world mm. " + action + "\n" + self.brief.context()

    def bind(self, args, review):
        """Freeze criteria even if the following compilation or edit fails."""
        if self.live:
            raise FeatureError("published_design", "The checked result is already published. Do not rebuild.")
        if "intent" in args or not self.brief:
            try:
                rows = review.requirements.rows if review else []
                proposed = DesignBrief.freeze(self.request, rows, args.pop("intent", None))
                if not self.brief:
                    _preflight_reference(proposed, rows)
            except FeatureError as exc:
                if not self.brief:
                    self.invalid_issue = exc.diagnostic.get("intent_issue", "format")
                    self.invalid_witnesses = exc.diagnostic.get("witness_bounds", [])
                    self.reference_conflicts = exc.diagnostic.get("reference_conflicts", [])
                self.failures += 1
                raise
            if self.brief and proposed != self.brief:
                self.failures += 1
                raise FeatureError("frozen_intent", "The design brief is locked. Omit intent and fix the geometry.",
                                   "intent")
            self.invalid_witnesses = []
            self.reference_conflicts = []
            self.invalid_issue = ""
            self.brief = proposed

    def check(self, shape):
        """Check a candidate before graph publication or transaction commit."""
        self.readings = measure_spatial(shape, self.brief)
        self.stage = "candidate"
        return [r for r in self.readings if r["status"] != "pass"]

    def rejection(self, failures, *, focus=(), hint=""):
        self.failures += 1
        for failure in failures:
            actual = failure["measured"]
            mode = ("uncertain" if failure["status"] == "unknown" else
                    "outside" if "location" in actual else "direction" if actual.get("conflicts") else
                    "wall" if actual.get("missing_walls") else
                    "obstruction" if "path_clearance" in actual else "coverage" if "clearance" in actual
                    else "other")
            self.reasons.append(failure["spec"]["kind"] + "." + mode)
        # All conditions are already in the locked context. Return a compact
        # measured delta for each failure, without repeating the whole brief.
        detail = json.dumps(failure_deltas(self.readings), ensure_ascii=False, separators=(",", ":"))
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
        return error

    def tentative(self, doc, name, model=None, review=None, *, existing=()):
        """Read actual world geometry inside the open transaction, including Python output."""
        from agent.feature_model import _confirm_geometry, check_targets
        from agent.verification import _output

        label, shape = _output(doc, name)
        if model:
            _confirm_geometry(shape, model.shape)
        else:
            # cq_show names one result. A correct result cannot vouch for other
            # newly created solids, even hidden ones. Allow native feature history.
            output = doc.getObject(label.split(".", 1)[1])
            if not name and output.ID in existing:
                raise ValueError("No new output. Publish the complete result with cq_show.")
            history = {obj.ID for obj in output.OutListRecursive if obj.Document is doc}
            for obj in doc.Objects:
                if obj.ID in existing or obj.ID == output.ID or obj.ID in history:
                    continue
                candidate = getattr(obj, "Shape", None)
                if candidate is not None and not candidate.isNull() and candidate.Solids:
                    self.failures += 1
                    raise ValueError("Additional independent solid output. Keep intermediate shapes "
                                     "in memory and publish only the complete result.")
        if review:
            check_targets(shape, review, name)
        failures = self.check(shape)
        if failures:
            raise self.rejection(failures)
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
            if same_output(self.live, capture_design(name)):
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
                                "reference_conflicts": self.reference_conflicts}
        else:
            report["intent"] = {
                "stage": self.stage, "sources": list(self.brief.sources),
                "assumptions": self.brief.data["assumptions"], "readings": self.readings,
                "adjustments": self.adjustments.copy(),
            }
        if self.restoration_failed:
            report["restore_failed"] = True
        if self.stage == "stale":
            report["stale"] = True
        coverage = dict(report.get("coverage", {}))
        coverage["complete"] = False
        coverage["reasons"] = [*coverage.get("reasons", []), "assumptions"]
        report["coverage"] = coverage
        return report
