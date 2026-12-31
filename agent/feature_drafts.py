"""One private, versioned draft per Agent turn. No storage in the FCStd or session."""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import uuid

from core.feature_bindings import clearance_links, preserve_clearances
from core.feature_plan import FeatureError
from core.feature_repair import candidate_json, changed_nodes, repair_plan


@dataclass
class Evaluation:
    """Reusable private shapes, never document objects or published models."""
    nodes: list = field(default_factory=list)
    shapes: dict = field(default_factory=dict)

    def fork(self):
        """Share immutable shapes, never the mutable index of a rejected trial."""
        return Evaluation(nodes=self.nodes.copy(), shapes=self.shapes.copy())

    def start(self, nodes):
        dirty = changed_nodes(self.nodes, nodes)
        self.nodes = nodes
        self.shapes = {n["id"]: self.shapes[n["id"]] for n in nodes
                       if n["id"] not in dirty and n["id"] in self.shapes}
        return self.shapes


def _scope(doc):
    """Guard even the first unpublished creation, when review.live is absent."""
    from agent.feature_model import _owned

    if doc is None:
        return None
    objects = _owned(doc)
    addresses = tuple((obj.Name, obj.ID) for obj in doc.Objects)
    if not objects:
        return doc.Uid, addresses
    obj, = objects
    # A label or tessellation change must not grant authority to overwrite
    # edited geometry. Keep the private digest local to the synchronous turn.
    shape = obj.Shape
    version = hashlib.sha256(shape.cleaned().exportBrepToString().encode()).digest()
    return doc.Uid, addresses, obj.Label, getattr(obj, "CadAgentPlan", ""), version


class DraftStore:
    """One repair base in an unchanged document. A failed trial may be discarded."""

    def __init__(self):
        self.clear()

    def clear(self):
        self.base = self.operation = self.signature = ""
        self.focus = ()
        self.passed = frozenset()
        self.protected_cuts = {}
        self.brief_pending = False
        self.opening_conflict = ""
        self.numbered = False
        self._document = self._version = self._encoded = self._evaluation = None

    def _fresh(self, doc):
        try:
            return self._document is doc and self._version == _scope(doc)
        except (ValueError, AttributeError, RuntimeError, TypeError, ReferenceError):
            return False

    def protects(self, doc):
        return bool((self.passed or self.protected_cuts) and self._fresh(doc))

    def guard(self, plan, doc):
        """Disallow dropping a measured obligation by switching repair forms."""
        if self.protected_cuts and self._fresh(doc):
            preserve_clearances(plan, self.protected_cuts)

    def reject(self, plan, doc, evaluation, diagnostic):
        passed = frozenset(diagnostic.get("passed_checks", ()))
        if self.passed and self._fresh(doc):
            if "passed_checks" in diagnostic:
                lost = self.passed - passed
                if lost:
                    # A successful trial would have been published. Never
                    # replace a measured draft with a regressed failed one.
                    diagnostic["lost_checks"] = sorted(lost)
                    return
            else:
                # A compilation or kernel failure has no new evidence.
                diagnostic["kept_measured_draft"] = True
                return
        if self.protected_cuts and self._fresh(doc):
            try:
                self.guard(plan, doc)
            except FeatureError:
                return
            if not evaluation.nodes:
                return
        if self.focus:
            # Keep the last buildable graph and its authorization boundary.
            # A failed trial may not widen or move the allowed inputs.
            return
        self.clear()
        try:
            encoded = candidate_json(plan)
            if not encoded:
                return
            self._version = _scope(doc)
            self._document = doc
            self._encoded = encoded
            self._evaluation = evaluation
            if evaluation.nodes:
                self.protected_cuts = clearance_links({"nodes": evaluation.nodes})
            self.brief_pending = (diagnostic.get("code") == "invalid_intent"
                                  and not diagnostic.get("anchor_conflicts") and not diagnostic.get("join_gap"))
            if diagnostic.get("code") == "opening_conflict":
                self.opening_conflict = diagnostic.get("node", "")
            self.passed = passed
            self.focus = tuple(diagnostic.get("focus", ()))
            if self.focus and not self.local_fields():
                self.focus = ()
            self.operation = diagnostic.get("operation", "")
            if not self.operation:
                self.operation = next((n["op"] for n in plan["nodes"] if n["id"] == diagnostic.get("node")), "")
            self.signature = hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).digest()
            self.base = uuid.uuid4().hex[:12]
        except (ValueError, AttributeError, RuntimeError, TypeError, ReferenceError, RecursionError):
            # Failed optional caching must not hide the original diagnostic.
            self.clear()

    def revised_opening(self, patch, intent):
        """Allow an intent-only retry exclusively for a cached opening conflict."""
        if not self.opening_conflict or set(patch) != {"base"}:
            return None
        openings = intent.get("openings") if isinstance(intent, dict) else None
        if isinstance(openings, list):
            for entry in openings:
                if isinstance(entry, dict) and entry.get("node") == self.opening_conflict:
                    return entry
        raise FeatureError("repair_scope", "Re-declare the conflicting opening or change the plan.",
                           "intent.openings")

    def resume(self, patch, doc):
        if not self.base or patch.get("base") != self.base:
            raise FeatureError("stale_repair", "Use the latest draft id for the retained graph or send a complete plan.",
                               "repair.base")
        if not self._fresh(doc):
            self.clear()
            raise FeatureError("stale_repair", "Active document or output changed. Refresh the model.",
                               "repair.base")
        if self.opening_conflict and set(patch) == {"base"}:
            # A different declaration can resolve a conflict without a dummy
            # edit. This graph is unbuilt and its checks are not frozen yet.
            return json.loads(self._encoded), self._evaluation
        if self.brief_pending:
            if set(patch) != {"base"}:
                raise FeatureError("repair_scope", "Resubmit the corrected intent and the draft id only.",
                                   "repair")
            return json.loads(self._encoded), self._evaluation
        try:
            if "values" in patch:
                patch = self._expand_values(patch)
            plan = repair_plan(self._encoded, patch)
            self.guard(plan, doc)
            if self.focus:
                from core.spatial_repair import check_patch
                check_patch(json.loads(self._encoded), plan, self.focus)
        except FeatureError as exc:
            if self.focus and exc.diagnostic["code"] in ("invalid_repair", "repair_scope"):
                self.numbered = True
            raise
        if self.focus or self.passed or self.protected_cuts:
            return plan, self._evaluation.fork()
        return plan, self._evaluation

    def _expand_values(self, patch):
        """Resolve only numbers indexed by the current retained draft."""
        from core.feature_plan import _finite

        values = patch["values"]
        fields = {f["slot"]: f for f in self.local_fields()} if self.numbered else {}
        if (set(patch) != {"base", "values"} or not isinstance(values, dict)
                or not values or not values.keys() <= fields.keys()):
            raise FeatureError("invalid_repair", "Use only advertised numbers for this draft.", "repair.values")
        params, edits = {}, []
        for slot, value in values.items():
            row = fields[slot]
            number = _finite(value, "repair.values")
            if row["driver"]:
                params[row["driver"]] = number
            else:
                edits.append(dict(node=row["node"], path=row["path"], value=number))
        return dict(base=self.base, params=params, edits=edits)

    def local_fields(self):
        """Bounded hints. Never advertise a driver used outside the selected inputs."""
        if not self.focus:
            return []
        from core.feature_bindings import bindings
        from core.spatial_repair import outside_drivers
        plan = json.loads(self._encoded)
        shared = outside_drivers(plan, self.focus)
        candidates = []
        for row in bindings(plan):
            if row["node"] not in self.focus or row["driver"] in shared:
                continue
            if row["coefficient"] is not None:
                item = {k: row[k] for k in ("node", "path", "value", "driver")}
                if row["driver"]:
                    item["parameter"] = plan["params"][row["driver"]]
                    if row["coefficient"] != 1 or row["offset"] != 0:
                        item.update(coefficient=row["coefficient"], offset=row["offset"])
                candidates.append(item)
        fields = candidates[:12]
        if self.numbered:
            # Unlike guessed node names, these keys never depend on language.
            # The same driver always refers to the same editable number.
            slots = {}
            for entry in fields:
                key = entry["driver"] or (entry["node"], entry["path"])
                entry["slot"] = slots.setdefault(key, f"v{len(slots)+1}")
        return fields

    def hint(self):
        if not self.base:
            return ""
        if self.opening_conflict:
            return (f'\nDraft {self.base} rejected. Use apply_features with '
                    f'{{"repair":{{"base":"{self.base}"}},"intent":{{...}}}} to reuse the unbuilt plan. '
                    'Re-submit the corrected intent including openings. To change geometry also supply '
                    'repair.params or repair.edits, or send a new plan with intent instead.')
        if self.brief_pending:
            return (f'\nDraft {self.base} rejected. Use apply_features with '
                    f'{{"repair":{{"base":"{self.base}"}},"intent":{{...}}}}. '
                    'Send the entire corrected intent only. The graph has not run and will be reused.')
        if self.focus:
            fields = self.local_fields()
            if self.numbered:
                return (f'\nDraft {self.base} rejected. Use apply_features with repair.base={self.base} '
                        'and repair.values. Map only changed slot keys to numbers. For a driver set its parameter, '
                        'otherwise set the literal value. These are the retained inputs. '
                        + json.dumps(fields, ensure_ascii=False, separators=(",", ":")))
            methods = []
            if any(r["driver"] for r in fields):
                methods.append("repair.params changes the listed driver by name, using parameter units")
            if any(not r["driver"] for r in fields):
                methods.append("repair.edits changes only driver=null entries by exact node and path")
            return (f'\nDraft {self.base} rejected. Use apply_features with repair.base={self.base}. '
                    + ". ".join(methods) + ". Keep other branches, links, output and criteria unchanged. "
                    "Use the retained values below. A failed trial did not change them. "
                    + json.dumps(fields, ensure_ascii=False, separators=(",", ":")))
        return (f'\nDraft {self.base} rejected, not committed. Prefer apply_features with '
                f'{{"repair":{{"base":"{self.base}","edits":[{{"node":"ID","path":"field","value":0}}]}}}}. '
                'Use real node ids and inputs, e.g. origin[1]. Use repair.params for named values, '
                'null removes a field or parameter. Use a complete plan to change nodes or operations.')
