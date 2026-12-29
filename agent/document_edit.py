"""Keep a tool's document mutations tentative until geometry validation succeeds."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path


# The host supplies this binding, never the tool payload. Limit its lifetime
# to a synchronous dispatch, including the tool's internal auto-fix retry.
_REVIEW = ContextVar("cadagent_review", default=None)
_DRAFTS = ContextVar("cadagent_drafts", default=None)
_INTENT = ContextVar("cadagent_intent", default=None)
_EDIT = ContextVar("cadagent_document_edit", default=None)


@contextmanager
def reviewing(review, drafts=None, intent=None):
    token = _REVIEW.set(review)
    draft_token = _DRAFTS.set(drafts)
    intent_token = _INTENT.set(intent)
    try:
        yield
    finally:
        _INTENT.reset(intent_token)
        _DRAFTS.reset(draft_token)
        _REVIEW.reset(token)


def current_review():
    return _REVIEW.get()


def current_drafts():
    return _DRAFTS.get()


def current_intent():
    return _INTENT.get()


def current_edit():
    return _EDIT.get()


def managed_kind(doc):
    for obj in getattr(doc, "Objects", ()):
        props = getattr(obj, "PropertiesList", ())
        if "CadAgentNativePlan" in props:
            return "native"
        if "CadAgentAssembly" in props:
            return "assembly"
    return ""


def active_kind():
    try:
        import FreeCAD
        return managed_kind(getattr(FreeCAD, "ActiveDocument", None))
    except (ImportError, ReferenceError, RuntimeError):
        return ""


class _TouchedDocuments:
    """FreeCAD may open an empty transaction on the active tab for a named edit."""

    def __init__(self):
        self.names = set()

    def slotChangedObject(self, obj, prop=None):
        if obj.Document:
            self.names.add(obj.Document.Name)

    slotCreatedObject = slotChangedObject
    slotDeletedObject = slotChangedObject


class DocumentEdit:
    """One synchronous FreeCAD edit. Never commit or abort a user's transaction."""

    def __init__(self, app, doc):
        self.app = app
        self.doc = doc
        self.originals = dict(app.listDocuments())
        self.before = set(self.originals)
        self.active_before = app.ActiveDocument
        self.active_name = getattr(self.active_before, "Name", "")
        self.transaction = None
        self.restore_undo_mode = {}
        self.assembly = None
        self.assembly_path = None
        self._saved_assembly = False
        self.assembly_failed = False
        self.validate_assembly = None
        self.observer = None

    @contextmanager
    def executing(self):
        """Allow injected assembly helpers to join this exact transaction."""
        token = _EDIT.set(self)
        try:
            yield
        finally:
            _EDIT.reset(token)

    def _restore_modes(self):
        if self.observer is not None:
            self.app.removeDocumentObserver(self.observer)
            self.observer = None
        live = self.app.listDocuments()
        for name, doc in self.restore_undo_mode.items():
            if live.get(name) is doc:
                doc.UndoMode = 0
        self.restore_undo_mode.clear()

    def begin(self):
        if isinstance(self.app.getActiveTransaction(), tuple):
            raise RuntimeError("Finish the current FreeCAD edit before running CAD code.")
        if self.doc is None and not self.originals:
            return  # new documents are handled by rollback()
        # The application transaction covers multiple documents, but FreeCAD
        # ignores abort for *each* document whose own UndoMode is off.
        try:
            for name, existing in self.originals.items():
                if existing.UndoMode == 0:
                    existing.UndoMode = 1
                    self.restore_undo_mode[name] = existing
            owner = self.doc if self.doc is not None else next(iter(self.originals.values()))
            if hasattr(self.app, "addDocumentObserver"):
                watch = _TouchedDocuments()
                self.app.addDocumentObserver(watch)
                self.observer = watch
            owner.openTransaction("CadAgent")
            self.transaction = self.app.getActiveTransaction()
        except Exception:
            self._restore_modes()
            raise

    def _finish(self, commit):
        if self.transaction is None:
            self._restore_modes()
            return
        try:
            if self.app.getActiveTransaction() != self.transaction:
                raise RuntimeError("Generated code changed the active transaction.")
            live = self.app.listDocuments()
            changed = [doc for name, doc in self.originals.items()
                       if live.get(name) is doc and doc.HasPendingTransaction is True]
            # An empty transaction is pending at application level only.
            # doc.abortTransaction() alone leaves it open on FreeCAD 1.1.
            self.app.closeActiveTransaction(not commit)
            if not commit:
                for doc in changed:
                    doc.recompute()
        finally:
            self.transaction = None
            self._restore_modes()

    def check_scope(self, *, replay_targets=None):
        """A tool may change its target or an assembly, never its source parts."""
        if self.assembly_failed:
            raise RuntimeError("Incomplete assembly. Roll back the entire edit.")
        target = self.assembly if self.assembly is not None else self.doc
        live = self.app.listDocuments()
        allowed = (target,) if replay_targets is None else tuple(replay_targets)
        if replay_targets is not None:
            if self.assembly is not None or any(name not in self.before and d not in allowed
                                                for name, d in live.items()):
                raise RuntimeError("Replay created an unexpected document or assembly.")
            if any(live.get(d.Name) is not d for d in allowed):
                raise RuntimeError("A replay target was closed or replaced.")
        for name, doc in self.originals.items():
            if live.get(name) is not doc:
                raise RuntimeError("An original document was closed or replaced. Check the open documents.")
            if (all(doc is not d for d in allowed) and doc.HasPendingTransaction is True
                    and (self.observer is None or name in self.observer.names)):
                raise RuntimeError(f"Unexpected change to {name}. Use a separate edit for each document.")

    def commit(self, *, replay_targets=None):
        self.check_scope(replay_targets=replay_targets)
        if self.validate_assembly is not None:
            self.validate_assembly()
        if self.assembly_path is not None:
            path = self.assembly_path
            doc = self.assembly
            if (path.exists() or self.app.listDocuments().get(doc.Name) is not doc
                    or path != Path(doc.FileName)):
                raise RuntimeError("Assembly target changed before commit.")
            # Only the newly reserved, private file is ever saved here.
            doc.save()
            if not path.is_file() or path.stat().st_size == 0:
                raise RuntimeError("FreeCAD did not save the new assembly.")
            self._saved_assembly = True
        self._finish(True)

    def rollback(self):
        try:
            self._finish(False)
        finally:
            # The auto-created output (and other unsaved documents created by
            # this synchronous call) did not exist at the transaction boundary.
            for name, doc in list(self.app.listDocuments().items()):
                if name not in self.before and (not doc.FileName or doc is self.assembly):
                    self.app.closeDocument(name)
            if self.assembly_path is not None:
                if self._saved_assembly:
                    self.assembly_path.unlink(missing_ok=True)
                try:
                    self.assembly_path.parent.rmdir()  # reserved by us, only if still empty
                except OSError:
                    pass
            # Closing a temporary document can leave ActiveDocument unset.
            # Never reactivate a replacement that merely reused the name.
            if (self.active_before is not None
                    and self.app.ActiveDocument is not self.active_before
                    and self.app.listDocuments().get(self.active_name) is self.active_before):
                self.app.setActiveDocument(self.active_name)
