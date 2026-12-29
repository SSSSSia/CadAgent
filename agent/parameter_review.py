"""Bind a human-reviewed 3D draft to one exact FreeCAD parameter edit."""
from __future__ import annotations

from dataclasses import dataclass
import json

from core.contract_check import check, parse_request, parse_spec
from core.feature_plan import FeatureError
from core.local_changes import compare_changes, delta_locations
from core.parameter_proposal import revision


def _key(state):
    return revision(state["target"], state["identity"], state["record"])


def _patch(changes):
    return json.dumps(changes, sort_keys=True, allow_nan=False)


def _reject(message):
    raise FeatureError("review_mismatch", message, "document")


def _measure(goal, before, shape):
    if goal is None:
        return None
    # Only a user-supplied condition set. Reparse its frozen bytes on every
    # pass so mutable specs or an earlier report cannot approve publication.
    if goal.source == "spec":
        contract = parse_spec(goal.raw.decode("utf-8-sig"))
    elif goal.source == "request":
        contract = parse_request(goal.raw.decode("utf8"))
    else:
        _reject("Expected a separate specification or final construction.")
    if not contract:
        _reject("No complete check.")
    return check(shape, contract=contract, before=before if contract[2] else None)


@dataclass(frozen=True)
class ParameterPreview:
    document: object
    objects: tuple
    base: str
    result: str
    changes: str
    original: object
    expected: object

    @classmethod
    def capture(cls, doc, state, changes, candidate):
        from agent.verification import _output

        _, live = _output(doc, state["target"].partition(".")[2])
        objects = tuple((o.Name, o.ID) for o in doc.Objects)
        return cls(doc, objects, _key(state), revision(state["target"], state["identity"], candidate.record),
                   _patch(changes), live.copy(), candidate.shape.copy())

    def review(self, goal):
        report = _measure(goal, self.original, self.expected)
        accepted = report is None or report["status"] == "verified"
        return (ReviewedEdit(self, goal) if accepted else None), report


@dataclass(frozen=True)
class ReviewedEdit:
    """Host-only proof. A tool request has no field for this object."""
    preview: ParameterPreview
    goal: object

    def matches(self, changes):
        return _patch(changes) == self.preview.changes

    def _live(self, doc, expected):
        import FreeCAD
        from agent.feature_model import editor_state
        from agent.verification import _output

        if (doc is not self.preview.document or FreeCAD.ActiveDocument is not doc
                or tuple((o.Name, o.ID) for o in doc.Objects) != self.preview.objects):
            _reject("Active document or object set changed.")
        state = editor_state(doc)
        if not state or _key(state) != expected:
            _reject("Output identity or parameter revision changed.")
        name = state["target"].partition(".")[2]
        return name, _output(doc, name)[1]

    def preflight(self, doc, changes, candidate):
        from agent.feature_model import _confirm_geometry, editor_state

        _, live = self._live(doc, self.preview.base)
        state = editor_state(doc)
        if (not self.matches(changes)
                or revision(state["target"], state["identity"], candidate.record) != self.preview.result):
            _reject("Parameters differ from the reviewed draft.")
        _confirm_geometry(live, self.preview.original)
        _confirm_geometry(candidate.shape, self.preview.expected)

    def confirm(self, doc, output):
        """Read the actual live BREP before commit. Any exception aborts the edit."""
        import FreeCAD
        from agent.feature_model import _confirm_geometry

        name, live = self._live(doc, self.preview.result)
        if name != output:
            _reject("A different output was published.")
        _confirm_geometry(live, self.preview.expected)
        report = _measure(self.goal, self.preview.original, live)
        if report is not None and report["status"] != "verified":
            _reject("The published geometry did not pass all declared checks.")
        delta = compare_changes(self.preview.original, live)
        receipt = dict(schema="cadagent.review/1", freecad=list(FreeCAD.Version()[:3]),
                       before_revision=self.preview.base, after_revision=self.preview.result,
                       changes=json.loads(self.preview.changes), matches_preview=True,
                       added_mm3=delta["added_volume"], removed_mm3=delta["removed_volume"],
                       largest_added=delta_locations(delta["added"]), largest_removed=delta_locations(delta["removed"]),
                       source=self.goal.source if self.goal else "preview",
                       target_sha256=self.goal.checksum if self.goal else None, checks=report)
        json.dumps(receipt, allow_nan=False)
        return receipt
