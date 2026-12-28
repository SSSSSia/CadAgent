"""One private, versioned draft per Agent turn. No storage in the FCStd or session."""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import uuid

from core.feature_plan import FeatureError
from core.feature_repair import candidate_json, changed_nodes, repair_plan


@dataclass
class Evaluation:
    """Reusable private shapes, never document objects or published models."""
    nodes: list = field(default_factory=list)
    shapes: dict = field(default_factory=dict)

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
    """At most the last rejected plan in one unchanged active document."""

    def __init__(self):
        self.clear()

    def clear(self):
        self.base = self.operation = self.signature = ""
        self._document = self._version = self._encoded = self._evaluation = None

    def reject(self, plan, doc, evaluation, diagnostic):
        self.clear()
        try:
            encoded = candidate_json(plan)
            if not encoded:
                return
            self._version = _scope(doc)
            self._document = doc
            self._encoded = encoded
            self._evaluation = evaluation
            self.operation = diagnostic.get("operation", "")
            if not self.operation:
                self.operation = next((n["op"] for n in plan["nodes"] if n["id"] == diagnostic.get("node")), "")
            self.signature = hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).digest()
            self.base = uuid.uuid4().hex[:12]
        except (ValueError, AttributeError, RuntimeError, TypeError, ReferenceError, RecursionError):
            # Failed optional caching must not hide the original diagnostic.
            self.clear()

    def resume(self, patch, doc):
        if not self.base or patch.get("base") != self.base:
            raise FeatureError("stale_repair", "Use the latest rejected draft id or send a complete plan.",
                               "repair.base")
        try:
            fresh = self._document is doc and self._version == _scope(doc)
        except (ValueError, AttributeError, RuntimeError, TypeError, ReferenceError):
            fresh = False
        if not fresh:
            self.clear()
            raise FeatureError("stale_repair", "Active document or output changed. Refresh the model.",
                               "repair.base")
        return repair_plan(self._encoded, patch), self._evaluation

    def hint(self):
        if not self.base:
            return ""
        return (f'\nDraft {self.base} rejected, not committed. Prefer apply_features with '
                f'{{"repair":{{"base":"{self.base}","edits":[{{"node":"ID","path":"field","value":0}}]}}}}. '
                'Use real node ids and inputs, e.g. origin[1]. Use repair.params for named values, '
                'null removes a field or parameter. Use a complete plan to change nodes or operations.')
