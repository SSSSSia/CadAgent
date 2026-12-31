"""
Agent tools — the agent's interface to FreeCAD.

Each tool function takes a JSON arguments string, executes in the FreeCAD
environment, and returns a result string that becomes a role="tool" message.
"""
from __future__ import annotations

import base64
import contextlib
import io
import json
import os
import re
import traceback

import FreeCAD
import FreeCADGui
import Part
import math

from core.text_utils import strip_markdown
from core.logger import log_info, log_warning, log_quiet
from agent.code_fixes import (
    bind_cadquery_imports, cadquery_import_guard,
    error_hint, pre_validate_code, unsupported_cq_call,
)
from agent.assembly import assemble_links
from agent.document_edit import DocumentEdit, current_drafts, current_intent, current_review, managed_kind
from agent.feature_drafts import Evaluation
from agent import feature_model
from agent.verification import GeometryChecks, GeometryResult, verify_geometry
from agent.view_tool import set_view
from agent.cad_helpers import (
    extract_solid, safe_fuse, safe_cut,
    make_hollow_cylinder, make_ring, make_box_handle, make_arc_handle,
    ensure_doc, cq_show,
)
from agent.cq import Workplane as _CQWorkplane, _cq_module
from agent.tool_dispatch import register_tool, dispatch_tool  # noqa: F401


# ---------------------------------------------------------------------------
# Parametric design — module-level parameter store
# ---------------------------------------------------------------------------

_PARAM_STORE: dict[str, float | int] = {}

# Namespace that persists across execute_code calls so the LLM can reference
# variables (including FreeCAD shapes) defined in earlier iterations.
_EXEC_NAMESPACE: dict = {}
_LAST_MODEL = None
_BUILTIN_NAMES = frozenset({
    "FreeCAD", "FreeCADGui", "Part", "math", "doc", "__builtins__",
    "extract_solid", "safe_fuse", "safe_cut",
    "make_hollow_cylinder", "make_ring", "make_box_handle", "make_arc_handle", "ensure_doc",
    "cq", "Workplane", "cq_show", "assemble_links", "check_geometry",
})

# Only these types are safe to serialize to disk for session persistence.
_PERSISTABLE_TYPES = (int, float, str, bool, type(None))

# Loop temporaries that LLM-generated code commonly uses — excluded from
# session persistence because they are meaningless across sessions.
_LOOP_TEMPORARY_NAMES = frozenset({
    "i", "j", "k", "n", "idx", "count",
    "x", "y", "z", "dx", "dy", "dz",
    "r", "t", "angle", "s",
})

_PARAM_PATTERN = re.compile(
    r'^([A-Z][A-Z0-9_]*)\s*=\s*'
    r'([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)'
    r'\s*(#(?:.*))?$'
)


def _parse_args(args_json: str) -> dict:
    """Parse tool-call arguments with the parser's own leniency (S11-R4).

    react_parser accepts raw newlines inside JSON strings (strict=False);
    re-parsing with default strict settings rejected exactly the calls the
    parser had accepted. Malformed JSON that survives still gets an
    actionable message instead of a bare traceback.
    """
    try:
        return json.loads(args_json, strict=False)
    except json.JSONDecodeError as e:
        raise ValueError(
            f"Malformed JSON arguments: {e}. Re-send the tool call; "
            "escape newlines inside string values as \\n."
        ) from e


def _save_user_vars(namespace: dict) -> None:
    """Copy all user-defined variables from exec namespace into _EXEC_NAMESPACE.

    Keeps FreeCAD objects in memory so the next iteration can reference them.
    Disk serialization (get_persistent_vars) filters to safe types.
    """
    for name, value in namespace.items():
        if name.startswith("_") or name in _BUILTIN_NAMES:
            continue
        # Helpers capture this call's target and check recorder. Never keep
        # aliases bound to a previous document or its verification state.
        if value is namespace["cq_show"] or value is namespace["check_geometry"]:
            continue
        _EXEC_NAMESPACE[name] = value


def clear_persistent_vars() -> None:
    """Clear all persisted variables (call on new session)."""
    global _LAST_MODEL
    _LAST_MODEL = None
    _EXEC_NAMESPACE.clear()
    _REPORTED_EDGE_NOTES.clear()


# ids of Workplane objects whose fillet/chamfer note was already reported —
# a saved object must not re-report on every later execute_code (S11-R3).
_REPORTED_EDGE_NOTES: set[int] = set()


def _collect_edge_notes(namespace) -> list[str]:
    """fillet/chamfer applied/skipped notes not reported yet.

    The statistics live on the returned Workplane (_edge_note) and used to
    have no path to the LLM: a partly-skipped dress-up looked like a fully
    applied one (S11-R3).
    """
    notes = []
    for value in list(namespace.values()):
        try:
            note = getattr(value, "_edge_note", None)
        except Exception:
            continue
        if note and id(value) not in _REPORTED_EDGE_NOTES:
            _REPORTED_EDGE_NOTES.add(id(value))
            notes.append(str(note))
    return notes


def _clean_stale_namespace_vars() -> list[str]:
    """Remove stale FreeCAD object references from _EXEC_NAMESPACE.

    After undo restores a snapshot, Python references to FreeCAD C++ objects
    become invalid (document was closed and reopened). This function detects
    and removes them, keeping primitive types (int, float, str, etc.) intact.
    Also handles cq.Workplane objects whose internal shapes are stale.
    Returns list of removed variable names.
    """
    import FreeCAD

    try:
        open_doc_names = set(FreeCAD.listDocuments().keys())
    except Exception:
        open_doc_names = set()
    stale_keys = []
    for key, val in list(_EXEC_NAMESPACE.items()):
        if isinstance(val, _PERSISTABLE_TYPES):
            continue
        # Handle cq.Workplane objects — probe internal shape for staleness
        if isinstance(val, _CQWorkplane):
            try:
                if val._shapes:
                    _ = val._shapes[-1].isNull()
            except (ReferenceError, RuntimeError, AttributeError, IndexError):
                stale_keys.append(key)
            continue
        try:
            doc_attr = getattr(val, "Document", None)
            # Stale = the owning document no longer exists. Comparing
            # against the ACTIVE document used to nuke legitimate references
            # held for a document=-targeted exec (S11-R4).
            if doc_attr is not None and (
                getattr(doc_attr, "Name", None) not in open_doc_names
            ):
                stale_keys.append(key)
        except (ReferenceError, RuntimeError, AttributeError):
            stale_keys.append(key)
    for key in stale_keys:
        del _EXEC_NAMESPACE[key]
    return stale_keys


def get_persistent_vars() -> dict:
    """Return serializable subset of exec namespace (for session persistence to disk).

    FreeCAD C++ objects are excluded — they can't be serialized and would be
    stale after deserialization. Loop temporaries (i, x, z, angle, etc.) are
    also excluded to avoid polluting new sessions with meaningless values.
    Only primitive types with meaningful names survive disk round-trips.
    """
    return {
        k: v for k, v in _EXEC_NAMESPACE.items()
        if isinstance(v, _PERSISTABLE_TYPES) and k not in _LOOP_TEMPORARY_NAMES
    }


def set_persistent_vars(vars: dict) -> None:
    """Restore persistent vars (for session deserialization from disk)."""
    _EXEC_NAMESPACE.clear()
    _EXEC_NAMESPACE.update(vars)


def _extract_parameters(code: str) -> dict:
    """Extract column-0 parameter definitions (UPPER_NAME = number).

    Any top-level matching line counts, including ones after other
    statements (S8-B). Indented assignments are left alone so loop
    locals are not captured. Expressions are not numeric literals and
    are ignored.
    """
    params = {}
    for line in code.splitlines():
        m = _PARAM_PATTERN.match(line)
        if not m:
            continue
        raw = m.group(2)
        if "." in raw or "e" in raw or "E" in raw:
            val = float(raw)
        else:
            val = int(raw)
        params[m.group(1)] = val
    return params


def get_param_store() -> dict:
    """Return a copy of the current parameter store."""
    return dict(_PARAM_STORE)


def set_param_store(params: dict) -> None:
    """Replace the parameter store with given params."""
    _PARAM_STORE.clear()
    _PARAM_STORE.update(params)


def _undo_inputs():
    """Keep scalar inputs and identities only. Do not retain old CAD document proxies."""
    objects = {k: id(v) for k, v in _EXEC_NAMESPACE.items() if not isinstance(v, _PERSISTABLE_TYPES)}
    return get_param_store(), get_persistent_vars(), objects


def _restore_inputs(state):
    global _LAST_MODEL
    params, variables, identities = state
    # An object newly introduced or replaced by the undone step can remain
    # a valid in-memory shape even though it no longer represents the design.
    for name, obj in list(_EXEC_NAMESPACE.items()):
        if identities.get(name) != id(obj):
            del _EXEC_NAMESPACE[name]
    _EXEC_NAMESPACE.update(variables)
    set_param_store(params)
    _LAST_MODEL = None


# Successful execute_code segments in execution order: (doc_name, code).
# The rebuild engine (rebuild_with_params) replays these with new parameter
# values, so users get deterministic parametric regeneration without the LLM.
_CODE_HISTORY: list[tuple[str, str]] = []


def get_code_history() -> list[tuple[str, str]]:
    """Return a copy of the successful-code history."""
    return list(_CODE_HISTORY)


# How many successful segments FIFO has discarded in this process.
# Session reload resets it: dropped rows are simply absent from the file.
_CODE_HISTORY_DROPPED = 0


def _history_limit() -> int:
    import core.config as cfg
    try:
        limit = int(getattr(cfg, "MAX_CODE_HISTORY", 50))
    except (TypeError, ValueError):
        limit = 50
    return max(1, limit)


def _drop_oldest_true_frame() -> None:
    """The oldest history-owning undo frame no longer has a row to pop.

    The frame stays in the list so it remains aligned with its snapshot.
    A leading False (a failed attempt) is left alone — this is not pop(0).
    """
    for index, owns_history in enumerate(_UNDO_FRAMES):
        if owns_history:
            _UNDO_FRAMES[index] = False
            return


def _trim_code_history() -> None:
    """Keep at most MAX_CODE_HISTORY successful segments (oldest first)."""
    global _CODE_HISTORY_DROPPED
    limit = _history_limit()
    while len(_CODE_HISTORY) > limit:
        _CODE_HISTORY.pop(0)
        _drop_oldest_true_frame()
        _CODE_HISTORY_DROPPED += 1


def _history_replay_note() -> str:
    """Honest rebuild note when older segments are no longer replayed."""
    if _CODE_HISTORY_DROPPED <= 0:
        return ""
    kept = len(_CODE_HISTORY)
    total = kept + _CODE_HISTORY_DROPPED
    return (
        f"NOTE: Replaying the most recent {kept} segment(s) of {total} total."
    )


def set_code_history(history: list) -> None:
    """Replace the code history (session restore)."""
    global _CODE_HISTORY_DROPPED
    _CODE_HISTORY.clear()
    _UNDO_FRAMES.clear()
    _CODE_HISTORY_DROPPED = 0
    for entry in history:
        _CODE_HISTORY.append((entry[0], entry[1]))
        # Restored segments are undoable one-for-one until a live execute
        # pushes a newer frame on top.
        _UNDO_FRAMES.append(True)
    _trim_code_history()


def _record_code_history(doc, code: str) -> None:
    """Append a successfully executed segment with its target document."""
    from core.snapshot import history_name
    _CODE_HISTORY.append((history_name(doc), code))
    _trim_code_history()


# Parallel to snapshots: True when that snapshot has a history row to drop
# on undo. Quality failures and exec errors push False so a later undo does
# not discard an earlier successful segment (S8-R2).
_UNDO_FRAMES: list[bool] = []


def _note_undo_frame(recorded: bool) -> None:
    """Remember whether the snapshot just taken owns a history row."""
    _UNDO_FRAMES.append(bool(recorded))


def _pop_undo_frame(doc_name: str, restored_label: str | None = None) -> None:
    """Drop the history row that belonged to the snapshot just restored.

    The restored document's internal Name is the snapshot basename, not the
    name the history rows were recorded under (S11-R3) — the restored doc's
    Label (restored to the original label) is the reliable match.
    """
    if not _UNDO_FRAMES:
        return
    recorded = _UNDO_FRAMES.pop()
    if not recorded or not _CODE_HISTORY:
        return
    last_name, _code = _CODE_HISTORY[-1]
    if last_name == (doc_name or "") or (
        restored_label and last_name == restored_label
    ):
        _CODE_HISTORY.pop()


def _build_exec_namespace(doc, checks=None) -> dict:
    """Fresh sandbox namespace for exec(), merging persisted variables.

    Single source of the exec environment (P12.2): was duplicated inline in
    _tool_execute_code and _attempt_auto_fix; the rebuild engine reuses it
    so replayed code sees an identical environment.
    """
    if checks is None:
        checks = GeometryChecks()
    target = doc

    def show_in_target(result, label="Part", doc=doc):
        if target is not None and doc is not target:
            raise ValueError("cq_show must write to the execute_code target document.")
        obj = cq_show(result, label, doc=doc)
        checks.output = obj.Name
        return obj

    namespace = {
        "FreeCAD": FreeCAD,
        "FreeCADGui": FreeCADGui,
        "Part": Part,
        "math": math,
        "doc": doc,
        "__builtins__": SANDBOX_BUILTINS,
        "extract_solid": extract_solid,
        "safe_fuse": safe_fuse,
        "safe_cut": safe_cut,
        "make_hollow_cylinder": make_hollow_cylinder,
        "make_ring": make_ring,
        "make_box_handle": make_box_handle,
        "make_arc_handle": make_arc_handle,
        "ensure_doc": ensure_doc,
        # CQ-style chain API (CadQuery-like wrapper over FreeCAD Part)
        "cq": _cq_module,
        "Workplane": _CQWorkplane,
        "cq_show": show_in_target,
        "check_geometry": checks.check,
        "assemble_links": assemble_links,
    }
    # Inject variables from previous execute_code calls (includes FreeCAD objects).
    # `doc` must stay the document resolved for THIS call. A previous undo or
    # auto-fix used to stash a Document in _EXEC_NAMESPACE, and update()
    # overwrote the binding (S8-R1).
    namespace.update(_EXEC_NAMESPACE)
    namespace["doc"] = doc
    _EXEC_NAMESPACE.pop("doc", None)
    return namespace


def format_params_label(params: dict, max_items: int = 3) -> str:
    """Format the parameter store for the status-bar label (S7-F2).

    Parameters are extracted from executed code and injected into later
    turns' context — surfacing them in the UI makes that contract visible.
    Returns "" when there is nothing to show (label hides itself).
    """
    if not params:
        return ""
    items = [f"{k}={v}" for k, v in params.items()]
    shown = ", ".join(items[:max_items])
    extra = len(items) - max_items
    if extra > 0:
        shown += f" (+{extra} more)"
    return f"Params: {shown}"


# ---------------------------------------------------------------------------
# Document resolution helper
# ---------------------------------------------------------------------------

def _resolve_doc(doc_name: str | None):
    """Resolve a document name to a FreeCAD.Document.

    Returns FreeCAD.ActiveDocument if doc_name is None or empty.
    Returns None if the named document does not exist.
    """
    if not doc_name:
        return FreeCAD.ActiveDocument
    try:
        return FreeCAD.getDocument(doc_name)
    except (NameError, RuntimeError):
        return None


def _doc_list_str() -> str:
    """Return comma-separated list of open document names."""
    try:
        return ", ".join(FreeCAD.listDocuments().keys())
    except Exception:
        return ""


def _safe_active_doc():
    """Return a valid active document after exec.

    After exec, code may have closed/created documents, leaving
    FreeCAD.ActiveDocument pointing to a deleted C++ object.
    This validates the reference and falls back to listDocuments().
    """
    doc = FreeCAD.ActiveDocument
    if doc is not None:
        try:
            _ = doc.Name
            return doc
        except (ReferenceError, RuntimeError):
            pass
    # ActiveDocument is stale — pick the first available document
    try:
        docs = FreeCAD.listDocuments()
        if docs:
            return next(iter(docs.values()))
    except Exception:
        pass
    return None


# ---------------------------------------------------------------------------
# __builtins__ whitelist for the execute_code namespace (CODE-1)
#
# SECURITY NOTE (S6-A16): this is NOT a security boundary. Except for
# CadQuery compatibility, __import__ permits generated code to run anything the
# FreeCAD Python process can — reading/writing files, network calls, shell.
# It exists only to surface common NameErrors (missing builtin names) as
# clear errors instead of surprises, and to keep the sandbox namespace
# minimal. Run the agent only in environments you trust with LLM output.
# ---------------------------------------------------------------------------
SANDBOX_BUILTINS = {
    "__import__": cadquery_import_guard(__import__),
    "print": print, "range": range, "len": len, "int": int,
    "float": float, "str": str, "list": list, "dict": dict,
    "tuple": tuple, "set": set, "bool": bool, "bytes": bytes,
    "abs": abs, "min": min, "max": max, "round": round, "sum": sum,
    "sorted": sorted, "reversed": reversed, "enumerate": enumerate,
    "zip": zip, "map": map, "filter": filter, "any": any, "all": all,
    "isinstance": isinstance, "type": type, "hasattr": hasattr,
    "getattr": getattr, "setattr": setattr, "repr": repr,
    "ValueError": ValueError, "TypeError": TypeError,
    "KeyError": KeyError, "IndexError": IndexError,
    "RuntimeError": RuntimeError, "Exception": Exception,
    "NotImplementedError": NotImplementedError,
    "AttributeError": AttributeError, "OSError": OSError,
}


def _quality_report_for_doc(target):
    """Run the CAD quality gate with automatic assembly downgrade (S2-B11).

    If the only fail-level issues are MULTI_SOLID / COMPOUND_SHAPE and the
    same document passes in assembly mode, return the assembly report so a
    legitimate multi-part design is not hard-failed every iteration.
    Returns (report, used_assembly_mode).
    """
    from core.quality import analyze_document_quality
    q_report = analyze_document_quality(target)
    if not q_report.passed:
        fail_codes = {i.code for i in q_report.issues if i.severity == "fail"}
        if fail_codes and fail_codes <= {"MULTI_SOLID", "COMPOUND_SHAPE"}:
            asm_report = analyze_document_quality(target, assembly_mode=True)
            if asm_report.passed:
                return asm_report, True
    return q_report, False


_ASSEMBLY_NOTE = (
    "NOTE: Assembly mode — multiple separate solids are allowed. "
    "Confirm this matches the design intent; if a single solid was "
    "intended, the shapes must physically overlap before union."
)


# ---------------------------------------------------------------------------
# Tool: execute_code
# ---------------------------------------------------------------------------

def _tool_execute_code(args_json: str, *, _retry=True) -> str:
    """Execute FreeCAD Python code and return stdout + error."""
    from core.snapshot import defer_snapshot_cleanup
    with defer_snapshot_cleanup():
        return _execute_code_in_edit(args_json, _retry=_retry)


def _tool_apply_features(args_json: str, *, regions=None, approval=None) -> str:
    """Share the document transaction, validation and undo path, without exec."""
    from core.snapshot import defer_snapshot_cleanup
    with defer_snapshot_cleanup():
        return _execute_code_in_edit(args_json, _retry=False, structured=True, regions=regions, approval=approval)


def get_feature_editor_state() -> dict | None:
    """Read the active document on the GUI thread, without retaining live objects."""
    try:
        return feature_model.editor_state(FreeCAD.ActiveDocument)
    except (ReferenceError, RuntimeError, TypeError) as exc:
        raise ValueError("Feature model cannot be read. Reopen or repair the document.") from exc


def update_feature_parameters(state: dict, changes: dict, *, regions=None, approval=None) -> str:
    """Apply the parameter dialog's patch only to its original version and target."""
    try:
        current = get_feature_editor_state()
        if not current or not isinstance(state, dict) or any(
            current[key] != state.get(key) for key in ("target", "identity", "record")
        ):
            return "ERROR: Active feature model changed. Reopen the parameter editor."
        if not isinstance(changes, dict) or not changes:
            return "ERROR: No parameter changes supplied."
        values = current["plan"].get("params", {})
        if all(type(v) in (int, float) and values.get(k) == v for k, v in changes.items()):
            return "ERROR: No parameter values changed."
        document = current["target"].partition(".")[0]
        payload = json.dumps({"changes": changes, "document": document}, allow_nan=False)
    except (ValueError, TypeError, ReferenceError, RuntimeError, RecursionError) as exc:
        return f"ERROR: Cannot update the active feature model. {exc}"
    return _tool_apply_features(payload, regions=regions, approval=approval)


def _execute_code_in_edit(args_json: str, *, _retry: bool, structured=False, regions=None, approval=None) -> str:
    global _LAST_MODEL
    intent = current_intent()
    drafts = current_drafts()
    if structured:
        from core.feature_request import decode_request
        try:
            args, request_form = decode_request(args_json)
        except feature_model.FeatureError as exc:
            return feature_model.Rejection(exc)
    elif intent:
        from core.feature_request import load_unique
        try:
            args = load_unique(args_json)
        except feature_model.FeatureError as exc:
            return feature_model.Rejection(exc)
    else:
        args = _parse_args(args_json)
    if not isinstance(args, dict):
        return "ERROR: Tool arguments must be a JSON object."
    if "intent" in args and not intent:
        return "ERROR: No creation brief requested. Do not include intent in this operation."
    if intent and structured and request_form == "changes":
        return feature_model.Rejection(feature_model.FeatureError(
            "invalid_request", "A creation requires a complete plan, not edits to existing parameters.", "changes"),
            drafts=drafts)
    if drafts and drafts.focus and (not structured or request_form != "repair"):
        return feature_model.Rejection(feature_model.FeatureError(
            "repair_scope", "Fix only the current draft before attempting a replacement.", "repair"),
            drafts=drafts)
    if not structured and "code" not in args:
        # Malformed tool-call arguments (e.g. the ReAct parser's last-resort
        # wrapper) — tell the model exactly how to resend (S2-A12)
        return (
            "ERROR: execute_code arguments must include a 'code' key with the "
            "Python source. Resend the tool call with valid JSON arguments "
            "like {\"code\": \"...\", \"description\": \"...\"}."
        )
    code = "# apply_features" if structured else args["code"].strip()
    description = args.get("description", "")
    doc_name = args.get("document", "")

    code = strip_markdown(code)

    if not code:
        return "ERROR: Empty code block."

    # Log the code being executed
    if not structured:
        log_info(f"execute_code [{description or 'no desc'}]:\n{code}")

    # Resolve target document
    target_doc = _resolve_doc(doc_name)
    if doc_name and target_doc is None:
        return f"ERROR: Document '{doc_name}' not found. Available: {_doc_list_str()}"
    if managed_kind(target_doc):
        return ("ERROR: This document is a managed native model or assembly. "
                "Use /graph to continue editing a native copy or /assembly update for its links. "
                "Use verify_geometry for measurements.")
    review = current_review()
    receipt = None
    if approval is not None:
        from agent.parameter_review import ReviewedEdit
        if (not isinstance(approval, ReviewedEdit) or not structured or request_form != "changes"
                or review or intent or drafts or regions is not None):
            return "ERROR: A reviewed edit must be a separate local parameter change."
    creation = bool(review and getattr(review, "creation_record", None))
    section_check = bool(review and getattr(review, "requires_sections", False))
    if creation:
        from agent.contract_plan import require_original
        try:
            if not structured or args.keys() != {"plan"} or target_doc is not FreeCAD.ActiveDocument:
                raise ValueError("Wrong creation target")
            require_original(review, args["plan"])
        except (AttributeError, ValueError, TypeError, RuntimeError, ReferenceError):
            return "ERROR: Local creation inputs or document changed. No geometry was changed."
    if section_check and (review.section_stop or review.section_edit and not review.local_changes):
        return "ERROR: A protected change requires a unique section and driver. No geometry was changed."
    deferred = None
    revised_opening = None
    if intent and drafts and (drafts.brief_pending or
                              (not intent.brief and structured and request_form == "repair")):
        if not structured or request_form != "repair":
            return feature_model.Rejection(feature_model.FeatureError(
                "repair_scope", "The previous graph is cached. Only correct intent.", "repair"), drafts=drafts)
        try:
            patch = args.pop("repair")
            deferred = drafts.resume(patch, target_doc)
            revised_opening = drafts.revised_opening(patch, args.get("intent"))
            args["plan"] = deferred[0]
        except feature_model.FeatureError as exc:
            return feature_model.Rejection(exc, drafts=drafts)
    if intent:
        supplied = "intent" in args
        try:
            intent.bind(args, review)
            if supplied and intent.brief:
                from agent.build_events import notify, proposed_checks
                if revised_opening:
                    notify("opening", revised_opening["kind"])
                proposed_checks(intent.brief)
        except feature_model.FeatureError as exc:
            if (supplied and not intent.brief and drafts and (not deferred or not drafts.brief_pending) and structured
                    and "plan" in args and target_doc is FreeCAD.ActiveDocument):
                drafts.reject(args["plan"], target_doc, Evaluation(), exc.diagnostic)
            # Sampling can now discover a graph error before prepare().
            # Return the same batch of diagnostics on either path.
            return feature_model.Rejection(exc, plan=args.get("plan") if structured else None, drafts=drafts)
    local_changes = getattr(review, "local_changes", None)
    if getattr(review, "edit_regions", None) or local_changes is not None:
        if not structured or "changes" not in args or target_doc != FreeCAD.ActiveDocument:
            return "ERROR: Bounded edits require parameter changes on the active model."
        if local_changes is not None and args["changes"] != local_changes:
            return "ERROR: The proposed parameter change differs from the local edit."
        try:
            current = feature_model.editor_state(target_doc)
            if not current or current["record"] != review.edit_record or current["identity"] != review.live["identity"]:
                return "ERROR: Bounded edit target changed. No geometry was changed."
        except (ValueError, RuntimeError, ReferenceError, RecursionError):
            return "ERROR: Bounded edit target is no longer available."
        regions = review.edit_regions
    if review is not None and not review.can_edit(getattr(target_doc, "Name", "")):
        return "ERROR: Target or geometry changed outside this edit. No code was executed."

    model = None
    binding_note = ""
    keep_drivers = bool(review and review.live and review.operation != "remove")
    driver_guard = None
    if drafts is not None and (not structured or request_form != "repair"):
        try:
            drafts.guard(args.get("plan") if structured else None, target_doc)
        except feature_model.FeatureError as exc:
            return feature_model.Rejection(exc, drafts=drafts)
        if not (structured and "plan" in args and drafts.protects(target_doc)):
            drafts.clear()
    if structured:
        evaluation = None
        if deferred:
            args["plan"], evaluation = deferred
        elif request_form == "repair":
            if not drafts or not drafts.base or regions is not None:
                return feature_model.Rejection(feature_model.FeatureError(
                    "stale_repair", "No rejected graph for this turn. Use a full plan.", "repair.base"))
            try:
                args["plan"], evaluation = drafts.resume(args.pop("repair"), target_doc)
            except feature_model.FeatureError as exc:
                return feature_model.Rejection(exc, drafts=drafts)
        elif (drafts is not None and "plan" in args and regions is None
              and target_doc is FreeCAD.ActiveDocument):
            evaluation = Evaluation()
        try:
            model = feature_model.prepare(args, target_doc, _LAST_MODEL, regions=regions,
                                          preserve_bindings=keep_drivers, evaluation=evaluation, requirements=(
                                              review.requirements.rows if review and not review.guarded else ()))
            if approval is not None:
                approval.preflight(target_doc, args["changes"], model)
            if local_changes is not None and not review.preview_matches(model.shape):
                raise feature_model.FeatureError("protected_change", "Local preview did not confirm all "
                                                 "targets and preserved features. No changes made.", "output")
            if intent:
                from agent.spatial_repair import check_private
                model = check_private(intent, model, args, evaluation, review)
            if review is not None and (not review.guarded or section_check):
                from agent.build_events import notify
                notify("measure")
                try:
                    feature_model.check_candidate(model, review)
                except feature_model.FeatureError as exc:
                    candidate = None
                    if (section_check and "plan" in args and not keep_drivers and regions is None
                            and not (target_doc and target_doc.Objects)):
                        from agent.section_edit import try_private
                        candidate = try_private(model, evaluation, review, intent, exc.diagnostic.get("section_issue"))
                    if candidate is None:
                        # Keep all passing spatial checks on the original rejected graph.
                        if intent:
                            exc.diagnostic["passed_checks"] = list(range(len(intent.readings)))
                        raise
                    model = candidate
        except Exception as exc:
            if evaluation is not None:
                if intent and not keep_drivers and isinstance(exc, feature_model.FeatureError):
                    from agent.spatial_repair import diagnose_unbound
                    diagnose_unbound(intent, exc, args["plan"], evaluation, review)
                drafts.reject(args["plan"], target_doc, evaluation, getattr(exc, "diagnostic", {}))
            return feature_model.Rejection(exc, plan=args.get("plan"), drafts=drafts)
        if drafts is not None:
            drafts.clear()
        code = feature_model.HISTORY_PREFIX + model.record
        binding_note = "Rebuilt features: " + ", ".join(model.rebuilt)
        if request_form not in ("plan", "changes", "repair"):
            binding_note += "\nUsed the supplied graph inside plan. Send the plan object directly next time."
        if model.local_summary:
            binding_note += "\n" + model.local_summary
    else:
        if keep_drivers:
            try:
                driver_guard = feature_model.driver_guard(target_doc, review.live)
            except (ValueError, RuntimeError, ReferenceError, RecursionError):
                return "ERROR: Could not confirm the stored feature graph before this edit."
        ok, syntax_err = pre_validate_code(code)
        if not ok:
            return (
                f"ERROR: Code has a syntax error and cannot run.\n"
                f"{syntax_err}\n"
                f"Hint: Check for missing colons, unmatched brackets, or incorrect indentation.\n"
                f"Code that failed:\n{code}"
            )
        try:
            code, binding_note = bind_cadquery_imports(code)
        except ValueError as exc:
            return GeometryResult(f"ERROR: {exc}", failed="check_geometry" in code)
        missing = unsupported_cq_call(code)
        if missing:
            return missing

    # Auto-create document when none exists and code uses doc.XXX or cq_show()
    doc_is_none = (target_doc is None) and (FreeCAD.ActiveDocument is None)
    auto_created_doc = False
    needs_doc = ("doc." in code and "newDocument" not in code) or "cq_show(" in code
    new_draft = bool(doc_is_none and needs_doc and intent and intent.direct)
    if doc_is_none and (model or new_draft):
        auto_created_doc = True
    elif doc_is_none and needs_doc:
        doc_create_line = 'doc = FreeCAD.newDocument("CadAgentModel")\n'
        code = doc_create_line + code
        auto_created_doc = True

    stdout_capture = io.StringIO()

    # Drop references into closed documents before merging them into the
    # namespace — a stale shape used to crash the exec with an opaque
    # RuntimeError long after its document was undone (S11-R4).
    try:
        _clean_stale_namespace_vars()
    except Exception:
        pass

    checks = GeometryChecks()
    namespace = _build_exec_namespace(target_doc if target_doc else FreeCAD.ActiveDocument, checks)

    edit = DocumentEdit(FreeCAD, target_doc)
    existing = ({obj.ID for obj in target_doc.Objects}
                if (intent or section_check) and not model and target_doc else set())
    snapshot_path = None

    def discard_tentative_snapshot():
        if snapshot_path:
            from core.snapshot import discard_snapshot
            if not discard_snapshot(snapshot_path):
                _note_undo_frame(False)

    def rollback():
        try:
            edit.rollback()
        except Exception as exc:
            if intent:
                intent.restoration_failed = True
            if creation or section_check:
                review.restoration_failed = True
            log_warning(f"Could not roll back CAD edit: {exc}")
            if snapshot_path:
                _note_undo_frame(False)
            return f"Rollback failed: {exc}. Inspect the document before retrying."
        discard_tentative_snapshot()
        return ""

    try:
        # Keep the first draft undoable when starting on the welcome page.
        # The edit already captured the empty workspace, so a failed attempt
        # closes this document and discards the tentative empty snapshot.
        if new_draft:
            edit.begin()
            namespace["doc"] = target_doc = FreeCAD.newDocument("CadAgentModel")
        # Snapshot before execution (so user can undo)
        try:
            if doc_name and target_doc:
                from core.snapshot import take_snapshot_for_doc
                snapshot_path = take_snapshot_for_doc(target_doc)
            else:
                from core.snapshot import take_snapshot
                snapshot_path = take_snapshot()
        except Exception as e:
            log_warning(f"Snapshot failed, undo unavailable: {e}")

        if approval is not None and not snapshot_path:
            return "ERROR: No undo snapshot. Reviewed edit was not applied."
        if snapshot_path:
            from core.snapshot import bind_input_state
            bind_input_state(snapshot_path, _undo_inputs())
        if not new_draft:
            edit.begin()
        if model:
            doc = target_doc if target_doc else FreeCAD.newDocument("CadAgentModel")
            checks.output = model.publish(doc).Name
            if model.local_summary or model.protected:
                from agent.verification import _output
                # The checked private candidate and the published B-rep must agree.
                feature_model._confirm_geometry(_output(doc, checks.output)[1], model.shape)
        else:
            with edit.executing(), contextlib.redirect_stdout(stdout_capture):
                exec(code, namespace)

        edit.check_scope()
        target = edit.assembly or target_doc or _safe_active_doc()
        edited = (target is None or getattr(target, "HasPendingTransaction", None) is not False
                  or set(FreeCAD.listDocuments()) != edit.before)
        evidence = checks.verify(target) if checks.error or checks.specs else None
        parts = ["OK: Code executed."]
        if auto_created_doc:
            parts.append("Auto-created document 'CadAgentModel' (none was active).")

        # Quality gate — structured CAD quality check
        warnings = False
        try:
            from core.quality import format_quality_report
            if target:
                if edit.assembly is not None:
                    from core.quality import analyze_document_quality
                    q_report, used_assembly = analyze_document_quality(target, assembly_mode=True), True
                else:
                    q_report, used_assembly = _quality_report_for_doc(target)
                warnings = q_report.severity == "warn"
                parts = [format_quality_report(q_report)]
                if used_assembly:
                    parts.append(_ASSEMBLY_NOTE)
            else:
                parts[0] = "FAIL: NO_DOCUMENT. No document geometry to validate."
        except Exception as e:
            parts = [
                "FAIL: Code executed but CAD quality check crashed.",
                f"Quality check error: {type(e).__name__}: {e}",
            ]

        if binding_note:
            parts.append(binding_note)
        if model:
            parts[0] = parts[0].replace("Code executed", "Feature plan evaluated")
        if parts[0].startswith("OK:"):
            if not edited:
                parts[0] = "OK: Inspection only. No document edit."
            if evidence:
                parts.append(str(evidence))
            elif edited and intent:
                parts.append("Use the host measurements, not self-reported values.")
            elif edited and review is not None:
                parts.append("Use the host's design target statuses for this edit. "
                             "Only verify additional requirements or resolve a specific discrepancy.")
            else:
                parts.append("No target constraints verified. Use verify_geometry for a comparison.")

        # Surface fillet/chamfer edge statistics: skipped edges used to be
        # silent, so a partly-dressed model looked finished (S11-R3).
        import re as _re
        for note in _collect_edge_notes(namespace):
            m = _re.search(r"skipped=(\d+)", note)
            if m and int(m.group(1)) > 0:
                warnings = True
                parts.append(f"WARNING: {note} — some edges were skipped; "
                             "check the radius/length against the geometry.")
            else:
                parts.append(f"Note: {note}")

        # Rich document state feedback — critical for LLM to verify and plan
        try:
            from core.doc_analyzer import analyze_document
            if target and not evidence:
                doc_state = analyze_document(target, concise=True)
                if doc_state and "(No active document)" not in doc_state:
                    parts.append(f"Document state:\n{doc_state}")
        except Exception:
            pass

        stdout_text = stdout_capture.getvalue()
        if stdout_text:
            parts.append(f"Generated stdout (unverified, may echo inputs):\n{stdout_text}")

        # Record only a quality-passing segment (OK:, including warnings).
        # FAIL/ERROR must not enter replay history (S8-R2). Strip the
        # auto-create line — replay ensures the target document exists
        # itself (newDocument on an existing name would fork it).
        recorded = code
        if auto_created_doc:
            doc_create_line = 'doc = FreeCAD.newDocument("CadAgentModel")' + "\n"
            if recorded.startswith(doc_create_line):
                recorded = recorded[len(doc_create_line):]
        header = parts[0] if parts else ""
        # A rejected first edit closes its temporary document. Capture the
        # target identity only for accepted outputs and before closing the edit.
        output_name = ""
        if header.startswith("OK:"):
            if target is not None:
                output_name = evidence.target if evidence else f"{target.Name}.{checks.output}"
            lost_binding = bool(edited and driver_guard and not feature_model.retained_graph(target, driver_guard))
            if edited and review is not None and (review.guarded or lost_binding):
                rejected = review.candidate(output_name, lost_binding=lost_binding)
                if rejected is not None:
                    error = rollback()
                    review.rolled_back(rejected, error)
                    if lost_binding and not review.restoration_failed and not feature_model.retained_graph(
                            target, driver_guard):
                        review.rolled_back(rejected, "Graph not restored")
                    return GeometryResult.protected_rejection(rejected["rows"], review.restoration_failed)
            measured = None
            if creation:
                from agent.verification import _output
                if not edited or not target or len(target.Objects) != 1:
                    raise ValueError("Expected exactly one published result in the empty document")
                output_name, live_shape = _output(target, checks.output)
                feature_model._confirm_geometry(live_shape, model.shape)
                feature_model.check_targets(live_shape, review, checks.output, require_material=True)
            if edited and (intent or section_check):
                try:
                    if any(key not in edit.before and doc is not target
                           for key, doc in FreeCAD.listDocuments().items()):
                        raise ValueError("A single planned result cannot leave auxiliary documents open.")
                    if intent:
                        measured = intent.tentative(target, checks.output, model, review, existing=existing)
                        output_name = measured["target"]
                    else:
                        from agent.verification import checked_output
                        output_name, actual = checked_output(target, checks.output, model, existing,
                                                             allow_existing=review.guarded)
                        feature_model.check_targets(actual, review, checks.output)
                except Exception as exc:
                    error = rollback()
                    rejected = GeometryResult("FAIL: Planned geometry not accepted. " + str(exc)
                                              + (" " + error if error else " Edit rolled back."))
                    if isinstance(exc, feature_model.FeatureError):
                        rejected.diagnostic = exc.diagnostic.copy()
                    return rejected
            if approval is not None:
                if not edited or target is not target_doc or edit.assembly:
                    raise ValueError("Reviewed edit produced no single-document change.")
                receipt = approval.confirm(target, checks.output)
            edit.commit()
            if measured:
                intent.committed(measured)
                if intent.direct:
                    parts.append("Draft created. Only geometric quality and extents were observed.")
                else:
                    parts.append(f"Host measured {len(intent.readings)} AI design checks on {output_name}. "
                                 "State assumptions and limits. This does not certify the whole request.")
            _save_user_vars(namespace)
            if edited:
                _LAST_MODEL = model
                _PARAM_STORE.update(_extract_parameters(code))
                _record_code_history(target, recorded)
                if edit.assembly is not None and edit.assembly is not target_doc:
                    # A source snapshot cannot undo an assembly. FreeCAD's own
                    # transaction is retained on an existing assembly target.
                    discard_tentative_snapshot()
                elif snapshot_path:
                    _note_undo_frame(True)
            else:
                discard_tentative_snapshot()
        else:
            parts.append(rollback() or "Edit rolled back. Measurements above describe the rejected result.")

        result = GeometryResult(
            "\n".join(parts), edited=edited and header.startswith("OK:"),
            checked=checks.specs if header.startswith("OK:") else (),
            target=output_name, warnings=warnings,
        )
        if receipt is not None:
            result.receipt = receipt
        tool_name = "apply_features" if model else "execute_code"
        log_info(f"{tool_name} result:\n{result}")
        return result

    except Exception as e:
        tb = traceback.format_exc()
        rollback_error = rollback()
        log_warning(f"execute_code FAILED: {type(e).__name__}: {e}\n{tb}")
        if approval is not None:
            note = rollback_error or "Reviewed parameter edit rolled back."
            return GeometryResult(f"ERROR: {type(e).__name__}: {e}. {note}")
        if creation:
            # A frozen local graph is data. A script retry must never run it
            # or silently change the user contract after failed publication.
            note = rollback_error or "Local creation rolled back."
            result = GeometryResult(f"ERROR: {type(e).__name__}: {e}. {note}")
            if isinstance(e, feature_model.FeatureError):
                result.diagnostic = e.diagnostic.copy()
            return result
        hint, fixed_code = error_hint(e, code)

        # The failed edit was aborted in place. Never restore an unrelated
        # snapshot (e.g. first call on an empty workspace).
        if fixed_code is not None and _retry and not rollback_error:
            auto_result = _attempt_auto_fix(
                e, code, fixed_code, hint, auto_created_doc, target_doc,
                rolled_back=True, document=doc_name,
            )
            if auto_result is not None:
                return auto_result

        parts = [f"ERROR: {type(e).__name__}: {e}"]
        if rollback_error:
            parts.append(rollback_error)
        else:
            parts.append("Edit rolled back. Reuse only variables from successful calls.")
        parts.append(f"Traceback:\n{tb}")
        if hint:
            parts.append(hint)
        if fixed_code is not None and _retry and not rollback_error:
            parts.append("Note: Automatic fix was attempted but failed. See error above.")

        # Document state after error helps LLM understand what exists
        try:
            from core.doc_analyzer import analyze_document
            target = target_doc or _safe_active_doc()
            if target:
                doc_state = analyze_document(target, concise=True)
                if doc_state and "(No active document)" not in doc_state:
                    parts.append(f"Document state after error:\n{doc_state}")
        except Exception:
            pass

        if checks.error or checks.specs:
            parts.append("Document comparison incomplete. Retry verify_geometry against the live output.")
            return GeometryResult("\n".join(parts), failed=True, attempted=checks.attempted,
                                  mismatch=checks.mismatch)
        return "\n".join(parts)


# ---------------------------------------------------------------------------
# Phase 5: Auto-fix retry helper
# ---------------------------------------------------------------------------

def _attempt_auto_fix(
    original_error: Exception,
    original_code: str,
    fixed_code: str,
    hint_text: str,
    auto_created_doc: bool,
    target_doc=None,
    *,
    rolled_back: bool = False,
    document: str = "",
) -> str | None:
    """Retry once through the same transaction, checks and undo bookkeeping."""
    if not rolled_back:
        # Callers without a native edit must restore their snapshot first.
        from core.snapshot import restore_latest_snapshot
        if not restore_latest_snapshot().startswith("SUCCESS") or FreeCAD.ActiveDocument is None:
            return None
    if auto_created_doc:
        fixed_code = fixed_code.removeprefix('doc = FreeCAD.newDocument("CadAgentModel")\n')

    result = _tool_execute_code(
        json.dumps({"code": fixed_code, "document": document}), _retry=False,
    )
    if result.startswith("ERROR"):
        log_quiet(f"Auto-fix retry failed: {result[:240]}")
        return None
    if current_review() is not None and current_review().rejected:
        return result
    header = "OK: Auto-fix applied and code executed."
    if result.startswith("FAIL"):
        cause = "crashed" if "check crashed" in result.splitlines()[0] else "failed"
        header = f"FAIL: Auto-fix applied but CAD quality check {cause}."
    return GeometryResult(
        f"{header}\nAUTO-FIX APPLIED: {hint_text}\n"
        f"Original error: {type(original_error).__name__}: {original_error}\n{result}",
        edited=getattr(result, "edited", True), checked=getattr(result, "checked", ()),
        target=getattr(result, "target", ""), warnings=getattr(result, "warnings", False),
    )


# ---------------------------------------------------------------------------
# Tool: undo_last
# ---------------------------------------------------------------------------

def _tool_undo_last(args_json: str) -> str:
    """Undo the last execute_code by restoring document snapshot."""
    from core.snapshot import restore_latest_with_entry
    import FreeCAD
    if managed_kind(getattr(FreeCAD, "ActiveDocument", None)):
        return "ERROR: Use FreeCAD undo in the active native or assembly document."
    result, entry = restore_latest_with_entry()
    if result.startswith("SUCCESS"):
        active = FreeCAD.ActiveDocument
        doc_name = ""
        if active is not None:
            try:
                doc_name = active.Name or ""
            except (ReferenceError, RuntimeError):
                doc_name = ""
        # History belongs to the pre-snapshot Name. Both the restored Name
        # and a user-edited Label may differ from it.
        restored_label = ""
        if entry:
            doc_name = entry.get("history_name") or entry.get("doc_name") or doc_name
            restored_label = entry.get("original_label", "") or ""
        if entry and "input_state" in entry:
            _restore_inputs(entry["input_state"])
        # A parameter replay owns a snapshot without appending any code.
        if not entry or not entry.get("replay_only"):
            _pop_undo_frame(doc_name, restored_label)
        stale = _clean_stale_namespace_vars()
        if stale:
            result += f"\nCleared stale variables: {', '.join(stale)}"
            active = FreeCAD.ActiveDocument
            if active:
                objs = [
                    o.Name for o in active.Objects
                    if hasattr(o, "Shape") and o.Shape is not None
                ]
                if objs:
                    result += (
                        f"\nObjects in restored doc: {', '.join(objs)}"
                        f" — re-reference with doc.getObject('Name')"
                    )
    return result


# ---------------------------------------------------------------------------
# Tool: parametric rebuild (P12.2)
# ---------------------------------------------------------------------------

def apply_param_values(code: str, params: dict) -> str:
    """Replace parameter definition lines in *code* with new values.

    Only lines matching the parameter pattern whose name is present in
    *params* are rewritten; everything else passes through untouched. A
    trailing comment on the definition line survives the rewrite (S11-R3).
    """
    out_lines = []
    for line in code.split("\n"):
        m = _PARAM_PATTERN.match(line.strip())
        if m and m.group(1) in params:
            rebuilt = f"{m.group(1)} = {params[m.group(1)]}"
            comment = m.group(3)
            if comment:
                rebuilt += f" {comment}"
            out_lines.append(rebuilt)
        else:
            out_lines.append(line)
    return "\n".join(out_lines)


def _params_missing_in_history(history, params) -> list[str]:
    """Parameter names that appear in no replayed code line.

    apply_param_values can never rewrite them, so the geometry would
    silently keep the old value while the rebuild reports success (S11-R3).
    """
    missing = []
    for name in params:
        found = False
        for _doc_name, code in history:
            for line in code.splitlines():
                m = _PARAM_PATTERN.match(line)
                if m and m.group(1) == name:
                    found = True
                    break
            if found:
                break
        if not found:
            missing.append(name)
    return missing


def _replay_targets(history):
    """Resolve the full replay before creating or clearing a document."""
    from core.snapshot import replay_name

    resolved, missing, targets = [], [], {}
    for name, code in history:
        if not name:
            doc = FreeCAD.ActiveDocument
        else:
            current = replay_name(name, FreeCAD)
            try:
                doc = FreeCAD.getDocument(current)
            except (NameError, RuntimeError):
                doc = None
            if doc is None:
                # Older sessions relied on a restored document's visible label.
                aliases = [d for d in FreeCAD.listDocuments().values() if d.Label == name]
                if len(aliases) > 1:
                    raise ValueError(f"Ambiguous replay target {name}. Use a unique document name.")
                doc = aliases[0] if aliases else None
        if doc is not None:
            targets[doc.Name] = doc
        elif name != "CadAgentModel":
            missing.append(name or "(active document)")
        # None represents a missing auto-created target, allocated only
        # inside the transaction after every other target was validated.
        resolved.append((doc, code))
    if missing:
        raise ValueError("Target document(s) no longer open: " + ", ".join(sorted(set(missing))))
    return resolved, list(targets.values())


def rebuild_with_params(params: dict) -> str:
    """Replay accepted segments locally and validate every involved document.

    FreeCAD's application transaction keeps document and object identities
    intact on failure. File snapshots are reserved for subsequent user undo.
    """
    from core.snapshot import defer_snapshot_cleanup, has_external_dependents

    history = get_code_history()
    if not history:
        return "ERROR: No rebuildable code history in this session yet."
    try:
        resolved, targets = _replay_targets(history)
    except (ValueError, RuntimeError, ReferenceError) as exc:
        return f"ERROR: Cannot rebuild. {exc}"
    if any(managed_kind(doc) or has_external_dependents(doc) for doc in targets):
        return "ERROR: Replaying would replace a native, managed or linked document. Use its own editor."
    if isinstance(FreeCAD.getActiveTransaction(), tuple):
        return "ERROR: Finish the current FreeCAD edit before rebuilding."
    with defer_snapshot_cleanup():
        return _replay_parameters(history, resolved, targets, params)


def _replay_parameters(history, resolved, targets, params):
    global _LAST_MODEL

    from agent.cad_helpers import _CQ_OBJ_PREFIX, clear_cq_objects
    from agent.verification import _output
    from core.quality import format_quality_report
    from core.snapshot import bind_input_state, discard_snapshot, take_snapshot_for_doc

    previous_params, previous_vars = get_param_store(), dict(_EXEC_NAMESPACE)
    previous_inputs = _undo_inputs()
    previous_model, previous_notes = _LAST_MODEL, set(_REPORTED_EDGE_NOTES)
    edit = DocumentEdit(FreeCAD, targets[0] if targets else None)
    snapshots, reports = [], []
    stdout_capture = io.StringIO()
    step, rejection = 0, ""

    def save(doc):
        path = take_snapshot_for_doc(doc)
        if not path:
            raise RuntimeError(f"No undo snapshot for {doc.Name}.")
        snapshots.append(path)
        bind_input_state(path, previous_inputs, replay=True)

    try:
        for doc in targets:
            save(doc)
        edit.begin()
        if any(doc is None for doc, _ in resolved):
            new = FreeCAD.newDocument("CadAgentModel")
            targets.append(new)
            resolved = [(new if doc is None else doc, code) for doc, code in resolved]
            save(new)
        clear_persistent_vars()
        set_param_store(dict(params))
        required = {d.Name for d in targets if any(obj.Name.startswith(_CQ_OBJ_PREFIX) for obj in d.Objects)}
        cleared = sum(clear_cq_objects(doc) for doc in targets)
        if any(obj.Name.startswith(_CQ_OBJ_PREFIX) for d in targets for obj in d.Objects):
            raise RuntimeError("Could not remove the prior output for replay.")
        with edit.executing(), contextlib.redirect_stdout(stdout_capture):
            for step, (doc, code) in enumerate(resolved, 1):
                FreeCAD.setActiveDocument(doc.Name)
                if code.startswith(feature_model.HISTORY_PREFIX):
                    feature_model.replay(code[len(feature_model.HISTORY_PREFIX):], doc)
                    continue
                checks = GeometryChecks()
                namespace = _build_exec_namespace(doc, checks)
                bound, _ = bind_cadquery_imports(apply_param_values(code, params))
                exec(bound, namespace)
                if checks.error or checks.specs:
                    checks.verify(doc)
                _save_user_vars(namespace)
        edit.check_scope(replay_targets=targets)
        for doc in targets:
            doc.recompute()
            report, assembly = _quality_report_for_doc(doc)
            reports.append(format_quality_report(report))
            if assembly:
                reports.append(_ASSEMBLY_NOTE)
            if not report.passed:
                rejection = f"FAIL: Rebuild completed but CAD quality check failed. Target: {doc.Name}."
                raise ValueError(rejection)
            # A separate solid in the same document may pass the general
            # quality gate even if the replay lost the entire agent output.
            if doc.Name in required:
                owned = feature_model._owned(doc)
                if not owned:
                    raise ValueError(f"Replay did not restore the modeled output in {doc.Name}.")
                _output(doc, owned[0].Name)
        edit.commit(replay_targets=targets)
    except BaseException as exc:
        try:
            edit.rollback()
        except Exception as error:
            rollback = f"Rollback failed: {error}. Inspect open documents before retrying."
        else:
            rollback = f"Rolled back {len(targets)} document(s)."
            for path in reversed(snapshots):
                if not discard_snapshot(path):
                    rollback += " Undo stack changed. Check remaining snapshots."
                    break
        clear_persistent_vars()
        _LAST_MODEL = previous_model
        _REPORTED_EDGE_NOTES.update(previous_notes)
        _EXEC_NAMESPACE.update(previous_vars)
        set_param_store(previous_params)
        if not isinstance(exc, Exception):
            raise
        log_quiet(f"Rebuild failed: {type(exc).__name__}: {exc}\n{traceback.format_exc()}")
        header = rejection or f"FAIL: Rebuild failed at step {step}: {type(exc).__name__}: {exc}"
        return "\n".join(filter(None, [header, *reports, rollback, _history_replay_note()]))

    parts = [
        f"OK: Model rebuilt with {len(params)} parameter(s) "
        f"across {len(resolved)} step(s) ({cleared} old object(s) replaced).",
        *reports,
    ]
    parts.append("Parameters: " + ", ".join(f"{k}={v}" for k, v in params.items()))
    unmatched = _params_missing_in_history(history, params)
    if unmatched:
        parts.append(
            "WARNING: parameter(s) " + ", ".join(unmatched)
            + " appear in no replayed code line — the geometry still uses "
            "the old value(s). Re-record the parameter in the Agent."
        )
    note = _history_replay_note()
    if note:
        parts.append(note)
    stdout_text = stdout_capture.getvalue()
    if stdout_text:
        parts.append(f"Stdout:\n{stdout_text}")
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Tool: export_step
# ---------------------------------------------------------------------------

def _tool_export_step(args_json: str) -> str:
    """Export current document to STEP, IGES, STL, or OBJ file.

    Inspired by text-to-cad's STEP-first export policy: runs quality check
    before export and warns if quality has not passed. Also extends format
    support to STL/OBJ via FreeCAD's Mesh module.
    """
    args = _parse_args(args_json)
    filename = args["filename"]
    fmt = args.get("format", "step")
    doc_name = args.get("document", "")

    doc = _resolve_doc(doc_name)
    if doc is None:
        if doc_name:
            return f"ERROR: Document '{doc_name}' not found. Available: {_doc_list_str()}"
        return "ERROR: No active document to export."

    # --- Quality pre-check (inspired by text-to-cad's validated export) ---
    quality_warning = ""
    try:
        from core.quality import analyze_document_quality, format_quality_report
        q_report = analyze_document_quality(doc)
        if not q_report.passed:
            quality_warning = (
                f"\nWARNING: CAD quality check FAILED — exporting anyway.\n"
                f"{format_quality_report(q_report)}\n"
                "Consider fixing quality issues before sharing this file."
            )
        elif q_report.severity == "warn":
            quality_warning = (
                f"\nNOTE: CAD quality check passed with warnings:\n"
                f"{format_quality_report(q_report)}"
            )
    except Exception:
        pass  # Non-blocking — export should still work

    ext = os.path.splitext(filename)[1].lower()
    fmt_lower = fmt.lower()

    # --- STL/OBJ export via Mesh module ---
    if fmt_lower in ("stl", "obj"):
        if not ext:
            filename += f".{fmt_lower}"
        elif ext != f".{fmt_lower}":
            return (
                f"ERROR: Format is '{fmt_lower}' but filename extension "
                f"is '{ext}'."
            )
        parent = os.path.dirname(filename)
        if parent and not os.path.isdir(parent):
            return f"ERROR: Directory does not exist: {parent}"

        try:
            import Mesh
            shapes = [o for o in doc.Objects
                      if hasattr(o, "Shape") and o.Shape and not o.Shape.isNull()]
            if not shapes:
                return "ERROR: No shape objects to export."
            # Export each shape as a mesh
            mesh = Mesh.Mesh(shapes[0].Shape.tessellate(0.1))
            for s in shapes[1:]:
                mesh.addMesh(Mesh.Mesh(s.Shape.tessellate(0.1)))
            # Mesh.write infers the format from the file extension
            mesh.write(filename)
            size_str = f"{os.path.getsize(filename)} bytes" if os.path.isfile(filename) else "unknown size"
            result = (
                f"SUCCESS: Exported {len(shapes)} shapes to {filename}\n"
                f"Format: {fmt_lower.upper()}\n"
                f"File size: {size_str}"
            )
            if quality_warning:
                result += quality_warning
            return result
        except Exception as e:
            return f"ERROR: {fmt_lower.upper()} export failed: {type(e).__name__}: {e}"

    # --- STEP/IGES export (original logic) ---
    if not ext:
        filename += ".step" if fmt_lower == "step" else ".iges"
    elif fmt_lower == "iges" and ext not in (".iges", ".igs"):
        return "ERROR: Format is 'iges' but filename extension is not .iges/.igs"
    elif fmt_lower == "step" and ext not in (".step", ".stp"):
        return "ERROR: Format is 'step' but filename extension is not .step/.stp"

    parent = os.path.dirname(filename)
    if parent and not os.path.isdir(parent):
        return f"ERROR: Directory does not exist: {parent}"

    try:
        import Import
        Import.export(doc.Objects, filename)
        result = (
            f"SUCCESS: Exported {len(doc.Objects)} objects to {filename}\n"
            f"Format: {fmt_lower.upper()}\n"
            f"File size: {os.path.getsize(filename)} bytes"
        )
        if quality_warning:
            result += quality_warning
        return result
    except Exception as e:
        try:
            shapes = [o for o in doc.Objects
                      if hasattr(o, "Shape") and o.Shape and not o.Shape.isNull()]
            if not shapes:
                return f"ERROR: No shape objects to export. Original error: {e}"
            Part.export(shapes, filename)
            result = (
                f"SUCCESS: Exported {len(shapes)} shapes to {filename} (Part.export fallback)\n"
                f"Format: {fmt_lower.upper()}\n"
                f"File size: {os.path.getsize(filename)} bytes"
            )
            if quality_warning:
                result += quality_warning
            return result
        except Exception as e2:
            return f"ERROR: Export failed: {type(e2).__name__}: {e2}"


# ---------------------------------------------------------------------------
# Tool: capture_view
# ---------------------------------------------------------------------------

def _call_vision_offthread(fn):
    """Run a vision API call off the main thread, waiting responsively.

    Tools execute on the main thread (FreeCAD constraint), but a vision
    call can block for up to VISION_TIMEOUT x retries — waiting directly
    froze the whole FreeCAD UI for minutes while Stop did nothing (S11-R3).
    The nested QEventLoop keeps paint/Stop alive; pressing Stop abandons
    the wait (the daemon worker is discarded once it finally returns).
    """
    try:
        from PySide6.QtCore import QEventLoop, QTimer
    except ImportError:
        return fn()

    import threading as _threading
    from core.llm_client import llm_cancel_requested

    outcome: dict = {}

    def _worker():
        try:
            outcome["result"] = fn()
        except BaseException as exc:  # delivered to the caller below
            outcome["error"] = exc

    worker = _threading.Thread(target=_worker, name="cadagent-vision", daemon=True)
    worker.start()

    loop = QEventLoop()
    state = {"cancelled": False}

    def _poll():
        if "result" in outcome or "error" in outcome:
            loop.quit()
        elif llm_cancel_requested():
            state["cancelled"] = True
            loop.quit()

    timer = QTimer()
    timer.setInterval(150)
    timer.timeout.connect(_poll)
    timer.start()
    try:
        loop.exec()
    finally:
        timer.stop()

    if state["cancelled"]:
        return "ERROR: Vision analysis cancelled by user."
    if "error" in outcome:
        raise outcome["error"]
    return outcome["result"]


def _tool_capture_view(args_json: str) -> str:
    """Capture the FreeCAD 3D viewport and analyze with vision model."""
    args = _parse_args(args_json)
    prompt = args.get(
        "prompt",
        "Describe the 3D model in this FreeCAD viewport. Identify shapes, "
        "dimensions if visible, any issues with the model, and whether it "
        "looks correct."
    )

    gui_doc = FreeCADGui.activeDocument()
    if gui_doc is None:
        return "ERROR: No active 3D view to capture. Open a document first."

    view = gui_doc.activeView()
    if view is None:
        return "ERROR: No active 3D view to capture."

    # Capture exactly the selected view. set_view and the post-edit fit
    # already control framing. A screenshot must not rotate the user's view.
    try:
        from PySide6.QtWidgets import QApplication
        QApplication.processEvents()
    except Exception:
        pass

    png_bytes = None
    capture_method = ""

    # Method 1: FreeCAD native saveImage (most reliable — uses Coin3D offscreen)
    import tempfile
    try:
        with tempfile.TemporaryDirectory(prefix="cadagent_view_") as directory:
            tmp_path = os.path.join(directory, "view.png")
            view.saveImage(tmp_path, 1280, 720, "Current")
            with open(tmp_path, "rb") as f:
                png_bytes = f.read() or None
            capture_method = "saveImage"
    except Exception:
        png_bytes = None

    # Method 2: Widget grab fallback
    if png_bytes is None:
        pixmap = None
        try:
            widget = view.getWidget()
            pixmap = widget.grab()
        except (AttributeError, RuntimeError):
            pass

        if pixmap is None:
            try:
                from PySide6 import QtWidgets
                main_window = FreeCADGui.getMainWindow()
                mdi_area = main_window.findChild(QtWidgets.QMdiArea)
                if mdi_area and mdi_area.activeSubWindow():
                    widget = mdi_area.activeSubWindow().widget()
                    pixmap = widget.grab()
            except Exception:
                pass

        if pixmap is not None:
            from PySide6.QtCore import QBuffer
            buf = QBuffer()
            buf.open(QBuffer.ReadWrite)
            pixmap.save(buf, "PNG")
            png_bytes = buf.data().data()
            buf.close()
            capture_method = "widget_grab"

    if png_bytes is None:
        return "ERROR: Cannot capture 3D viewport. No accessible widget found."

    image_base64 = base64.b64encode(png_bytes).decode("ascii")

    log_info(f"Captured viewport via {capture_method}: "
             f"{len(png_bytes)} bytes PNG")

    from core.vision_client import analyze_image
    result = _call_vision_offthread(
        lambda: analyze_image(image_base64, prompt, mime_type="image/png"),
    )
    if not result.startswith("ERROR:") or "cancelled" in result:
        return result
    lines = [
        result,
        "Viewport capture succeeded. Visual analysis unavailable. "
        "Do not modify the geometry in response. Compare the local measurements "
        "with the request and report anything unverified.",
    ]
    try:
        from core.doc_analyzer import analyze_document
        lines.append(analyze_document(FreeCAD.ActiveDocument, concise=True))
    except Exception:
        lines.append("Local measurements unavailable.")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Tool: analyze_image
# ---------------------------------------------------------------------------

def _tool_analyze_image(args_json: str) -> str:
    """Analyze a user-uploaded image file with the vision model."""
    args = _parse_args(args_json)
    image_path = args.get("image_path", "")
    prompt = args.get(
        "prompt",
        "Describe this image in detail. If it's a technical drawing or sketch, "
        "identify dimensions, features, and key design elements."
    )

    if not image_path:
        return "ERROR: image_path is required."

    if not os.path.isfile(image_path):
        return f"ERROR: Image file not found: {image_path}"

    from core.vision_client import image_file_to_base64, analyze_image
    try:
        image_base64, mime_type = image_file_to_base64(image_path)
    except ValueError as e:
        return f"ERROR: {e}"

    log_info(f"Analyzing image: {image_path} ({mime_type}, "
             f"{os.path.getsize(image_path)} bytes)")

    return _call_vision_offthread(
        lambda: analyze_image(image_base64, prompt, mime_type=mime_type),
    )


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

register_tool("execute_code", _tool_execute_code)
register_tool("apply_features", _tool_apply_features)
register_tool("verify_geometry", lambda args: verify_geometry(args, _resolve_doc))
register_tool("undo_last", _tool_undo_last)
register_tool("export_step", _tool_export_step)
register_tool("set_view", set_view)
register_tool("capture_view", _tool_capture_view)
register_tool("analyze_image", _tool_analyze_image)
