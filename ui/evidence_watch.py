"""Invalidate displayed evidence on document changes. Never use this to certify geometry."""
from __future__ import annotations

from dataclasses import dataclass
from html import escape


@dataclass(frozen=True)
class Target:
    document: str
    name: str
    identity: str
    shape: int
    orientation: str
    placement: tuple


def active_target(app, target):
    """Cheap invalidation fallback for missed events. No kernel measurements or shape copies."""
    if not isinstance(target, str):
        return None
    doc_name, _, name = target.partition(".")
    try:
        doc = app.ActiveDocument
        if not name or not doc or doc.Name != doc_name:
            return None
        obj = doc.getObject(name)
        if obj is None:
            return None
        shape = obj.Shape
        if shape.isNull() or any(state in ("Invalid", "Error", "Touched") for state in obj.State):
            return None
        world = obj.getGlobalPlacement()
        return Target(doc_name, name, f"{doc.Uid}:{obj.ID}", shape.hashCode(), str(shape.Orientation),
                      (*world.Base, *world.Rotation.Q))
    except (AttributeError, RuntimeError, ReferenceError, TypeError, ValueError):
        return None


class EvidenceWatch:
    """FreeCAD callbacks only mark evidence dirty. The panel reacts on the Qt thread."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.target = ""
        self.pin = None
        self.dirty = False

    def bind(self, app, target, identity=""):
        self.target = target
        self.pin = active_target(app, target)
        self.dirty = not self.pin or bool(identity and self.pin.identity != identity)

    def stale(self, app):
        if self.pin and not self.dirty:
            self.dirty = self.pin != active_target(app, self.target)
        return self.dirty

    def slotChangedObject(self, obj, prop=None):
        if not self.pin or self.dirty or prop in ("Label", "Label2", "Visibility"):
            return
        try:
            if obj.Document.Name == self.pin.document and obj.Name == self.pin.name:
                self.dirty = True
        except (AttributeError, ReferenceError, RuntimeError):
            self.dirty = True

    slotDeletedObject = slotChangedObject

    def slotActivateDocument(self, doc):
        if self.pin and getattr(doc, "Name", "") != self.pin.document:
            self.dirty = True

    def slotDeletedDocument(self, doc):
        if self.pin and getattr(doc, "Name", None) in (None, self.pin.document):
            self.dirty = True


def marked_request(request, report, color):
    """Only mark host-provided offsets inside the exact current request. Escape all user text."""
    from ui.report_state import uncovered_spans
    spans = {s for s in uncovered_spans(report) if s[1] <= len(request)}
    parts, cursor = [], 0
    for a, b in sorted(spans):
        if b <= cursor:
            continue
        parts.append(escape(request[cursor:a]))
        parts.append(f'<b style="color:{color}"><u>{escape(request[max(cursor, a):b])}</u></b>')
        cursor = b
    parts.append(escape(request[cursor:]))
    return "".join(parts).replace("\n", "<br>"), bool(spans)
