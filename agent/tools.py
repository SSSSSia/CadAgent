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
    error_hint, pre_validate_code, unsupported_cq_call, vessel_floor_warning,
)
from agent.assembly import assemble_links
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
_BUILTIN_NAMES = frozenset({
    "FreeCAD", "FreeCADGui", "Part", "math", "doc", "__builtins__",
    "extract_solid", "safe_fuse", "safe_cut",
    "make_hollow_cylinder", "make_ring", "make_box_handle", "make_arc_handle", "ensure_doc",
    "cq", "Workplane", "cq_show", "assemble_links",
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
        _EXEC_NAMESPACE[name] = value


def clear_persistent_vars() -> None:
    """Clear all persisted variables (call on new session)."""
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
    name = getattr(doc, "Name", None) if doc is not None else None
    _CODE_HISTORY.append((name or "", code))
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


def _build_exec_namespace(doc) -> dict:
    """Fresh sandbox namespace for exec(), merging persisted variables.

    Single source of the exec environment (P12.2): was duplicated inline in
    _tool_execute_code and _attempt_auto_fix; the rebuild engine reuses it
    so replayed code sees an identical environment.
    """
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
        "cq_show": cq_show,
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
# SECURITY NOTE (S6-A16): this is NOT a security boundary. __import__ is
# included unrestricted, so LLM-generated code can execute anything the
# FreeCAD Python process can — reading/writing files, network calls, shell.
# It exists only to surface common NameErrors (missing builtin names) as
# clear errors instead of surprises, and to keep the sandbox namespace
# minimal. Run the agent only in environments you trust with LLM output.
# ---------------------------------------------------------------------------
SANDBOX_BUILTINS = {
    "__import__": __import__,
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

def _tool_execute_code(args_json: str) -> str:
    """Execute FreeCAD Python code and return stdout + error."""
    args = _parse_args(args_json)
    if "code" not in args:
        # Malformed tool-call arguments (e.g. the ReAct parser's last-resort
        # wrapper) — tell the model exactly how to resend (S2-A12)
        return (
            "ERROR: execute_code arguments must include a 'code' key with the "
            "Python source. Resend the tool call with valid JSON arguments "
            "like {\"code\": \"...\", \"description\": \"...\"}."
        )
    code = args["code"].strip()
    description = args.get("description", "")
    doc_name = args.get("document", "")

    code = strip_markdown(code)

    if not code:
        return "ERROR: Empty code block."

    # Log the code being executed
    log_info(f"execute_code [{description or 'no desc'}]:\n{code}")

    # Resolve target document
    target_doc = _resolve_doc(doc_name)
    if doc_name and target_doc is None:
        return f"ERROR: Document '{doc_name}' not found. Available: {_doc_list_str()}"

    # Pre-validate syntax
    ok, syntax_err = pre_validate_code(code)
    if not ok:
        return (
            f"ERROR: Code has a syntax error and cannot run.\n"
            f"{syntax_err}\n"
            f"Hint: Check for missing colons, unmatched brackets, or incorrect indentation.\n"
            f"Code that failed:\n{code}"
        )
    missing = unsupported_cq_call(code)
    if missing:
        return missing

    # Auto-create document when none exists and code uses doc.XXX or cq_show()
    doc_is_none = (target_doc is None) and (FreeCAD.ActiveDocument is None)
    auto_created_doc = False
    needs_doc = ("doc." in code and "newDocument" not in code) or "cq_show(" in code
    if doc_is_none and needs_doc:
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

    namespace = _build_exec_namespace(
        target_doc if target_doc else FreeCAD.ActiveDocument
    )

    snap_ok = False
    try:
        # Snapshot before execution (so user can undo)
        try:
            if doc_name and target_doc:
                from core.snapshot import take_snapshot_for_doc
                take_snapshot_for_doc(target_doc)
            else:
                from core.snapshot import take_snapshot
                take_snapshot()
            snap_ok = True
        except Exception as e:
            log_warning(f"Snapshot failed, undo unavailable: {e}")

        with contextlib.redirect_stdout(stdout_capture):
            exec(code, namespace)

        # Persist user-defined variables for subsequent execute_code calls
        _save_user_vars(namespace)

        parts = ["OK: Code executed."]
        if auto_created_doc:
            parts.append("Auto-created document 'CadAgentModel' (none was active).")

        # Quality gate — structured CAD quality check
        try:
            from core.quality import format_quality_report
            target = target_doc or _safe_active_doc()
            if target:
                q_report, used_assembly = _quality_report_for_doc(target)
                parts = [format_quality_report(q_report)]
                if used_assembly:
                    parts.append(_ASSEMBLY_NOTE)
        except Exception as e:
            parts = [
                "FAIL: Code executed but CAD quality check crashed.",
                f"Quality check error: {type(e).__name__}: {e}",
            ]

        floor = vessel_floor_warning(code, description)
        if floor and parts and parts[0].startswith("OK:"):
            if "tube open" in floor:
                title = "FAIL: Code executed but the solid cannot hold liquid."
            else:
                title = "FAIL: Code executed but the handle is a flat slab."
            parts[0] = f"{title}\n{floor}\n" + parts[0]

        # Surface fillet/chamfer edge statistics: skipped edges used to be
        # silent, so a partly-dressed model looked finished (S11-R3).
        import re as _re
        for note in _collect_edge_notes(namespace):
            m = _re.search(r"skipped=(\d+)", note)
            if m and int(m.group(1)) > 0:
                parts.append(f"WARNING: {note} — some edges were skipped; "
                             "check the radius/length against the geometry.")
            else:
                parts.append(f"Note: {note}")

        # Rich document state feedback — critical for LLM to verify and plan
        try:
            from core.doc_analyzer import analyze_document
            target = target_doc or _safe_active_doc()
            if target:
                doc_state = analyze_document(target, concise=True)
                if doc_state and "(No active document)" not in doc_state:
                    parts.append(f"Document state:\n{doc_state}")
        except Exception:
            pass

        stdout_text = stdout_capture.getvalue()
        if stdout_text:
            parts.append(f"Stdout:\n{stdout_text}")

        # Track parametric definitions silently
        params = _extract_parameters(code)
        if params:
            _PARAM_STORE.update(params)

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
        history_recorded = False
        if header.startswith("OK:"):
            _record_code_history(
                target_doc if target_doc else FreeCAD.ActiveDocument, recorded
            )
            history_recorded = True
        if snap_ok:
            _note_undo_frame(history_recorded)

        result = "\n".join(parts)
        log_info(f"execute_code result:\n{result}")
        return result

    except Exception as e:
        # Save partial namespace so variables defined before the error line
        # are available in subsequent execute_code calls
        _save_user_vars(namespace)
        tb = traceback.format_exc()
        log_warning(f"execute_code FAILED: {type(e).__name__}: {e}\n{tb}")
        hint, fixed_code = error_hint(e, code)

        # Phase 5: Auto-fix retry for high-confidence mechanical errors.
        # A successful auto-fix consumes the pre-exec snapshot and records
        # its own undo frame. Otherwise the original snapshot is still the
        # one undo will restore, and it has no history row (S8-R2).
        auto_result = None
        if fixed_code is not None:
            auto_result = _attempt_auto_fix(
                e, code, fixed_code, hint, auto_created_doc, target_doc,
            )
            if auto_result is not None:
                return auto_result
        if snap_ok and auto_result is None:
            _note_undo_frame(False)

        parts = [f"ERROR: {type(e).__name__}: {e}"]
        parts.append(f"Traceback:\n{tb}")
        if hint:
            parts.append(hint)
        if fixed_code is not None:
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
) -> str | None:
    """Retry execution with auto-fixed code after restoring pre-execution snapshot.

    Returns a result string on success, or None if the retry fails
    (caller should fall through to normal error handling).
    """
    from core.snapshot import restore_latest_snapshot

    # Restore pre-execution snapshot to get clean document state.
    restore_result = restore_latest_snapshot()
    if not restore_result.startswith("SUCCESS"):
        log_quiet(f"Auto-fix: snapshot restore failed: {restore_result}")
        return None

    # Get fresh document reference after restoration.
    restored_doc = FreeCAD.ActiveDocument
    if restored_doc is None:
        log_quiet("Auto-fix: no active document after snapshot restore")
        return None

    # Clean stale FreeCAD references from persistent namespace.
    stale = _clean_stale_namespace_vars()
    if stale:
        log_info(f"Auto-fix: cleared stale vars: {', '.join(stale)}")

    # Strip auto-creation prefix from fixed_code if applicable.
    execution_code = fixed_code
    if auto_created_doc:
        doc_create_line = 'doc = FreeCAD.newDocument("CadAgentModel")\n'
        if execution_code.startswith(doc_create_line):
            execution_code = execution_code[len(doc_create_line):]

    # Build fresh namespace for exec().
    namespace = _build_exec_namespace(restored_doc)

    # Execute the fixed code.
    stdout_capture = io.StringIO()
    try:
        with contextlib.redirect_stdout(stdout_capture):
            exec(execution_code, namespace)
    except Exception as retry_error:
        retry_tb = traceback.format_exc()
        log_quiet(
            f"Auto-fix retry failed: {type(retry_error).__name__}: "
            f"{retry_error}\n{retry_tb}"
        )
        # The restore consumed one undo level — re-take a snapshot of the
        # restored state so the user's undo depth survives the failed
        # auto-fix (S4-C12).
        try:
            from core.snapshot import take_snapshot
            take_snapshot()
        except Exception:
            pass
        return None

    # Success — persist user variables.
    _save_user_vars(namespace)

    # Take a new snapshot for future undo. (The bare take_snapshot() call
    # used to raise NameError — swallowed by the except below — so this
    # snapshot was never actually taken; import it properly. S4-C12.)
    # History is recorded only after the quality header is known (below).
    snap_ok = False
    try:
        from core.snapshot import take_snapshot
        take_snapshot()
        snap_ok = True
    except Exception:
        pass

    # Build result. The FIRST LINE carries the OK:/FAIL: prefix the agent
    # loop parses for quality tracking (loop.py handle_tool_results), so it
    # must reflect the quality outcome — a fixed "AUTO-FIX APPLIED:" header
    # used to be misread as a quality failure (S1-A1).
    detail_parts = [
        f"AUTO-FIX APPLIED: {hint_text}",
        f"Original error: {type(original_error).__name__}: {original_error}",
    ]

    if auto_created_doc:
        detail_parts.append("Auto-created document 'CadAgentModel' (none was active).")

    # Quality gate decides the first line.
    header = "OK: Auto-fix applied and code executed."
    quality_parts = []
    try:
        from core.quality import format_quality_report
        if restored_doc:
            q_report, used_assembly = _quality_report_for_doc(restored_doc)
            quality_parts.append(format_quality_report(q_report))
            if used_assembly:
                quality_parts.append(_ASSEMBLY_NOTE)
            if not q_report.passed:
                header = "FAIL: Auto-fix applied but CAD quality check failed."
    except Exception as e:
        quality_parts.append(
            f"FAIL: Auto-fixed code executed but CAD quality check crashed. "
            f"Quality check error: {type(e).__name__}: {e}"
        )
        header = "FAIL: Auto-fix applied but CAD quality check crashed."

    if header.startswith("OK:"):
        # Record under the ORIGINAL target document: the restored doc's
        # internal Name is the snapshot basename, and history rows keyed by
        # it would never route on rebuild (S11-R4).
        _record_code_history(
            target_doc if target_doc is not None else restored_doc,
            execution_code,
        )
    if snap_ok:
        _note_undo_frame(header.startswith("OK:"))

    parts = [header] + detail_parts + quality_parts

    # Document state feedback.
    try:
        from core.doc_analyzer import analyze_document
        if restored_doc:
            doc_state = analyze_document(restored_doc, concise=True)
            if doc_state and "(No active document)" not in doc_state:
                parts.append(f"Document state:\n{doc_state}")
    except Exception:
        pass

    stdout_text = stdout_capture.getvalue()
    if stdout_text:
        parts.append(f"Stdout:\n{stdout_text}")

    # Track parametric definitions from fixed code.
    params = _extract_parameters(execution_code)
    if params:
        _PARAM_STORE.update(params)

    result = "\n".join(parts)
    log_info(f"Auto-fix succeeded:\n{result}")
    return result


# ---------------------------------------------------------------------------
# Tool: undo_last
# ---------------------------------------------------------------------------

def _tool_undo_last(args_json: str) -> str:
    """Undo the last execute_code by restoring document snapshot."""
    from core.snapshot import restore_latest_with_entry
    result, entry = restore_latest_with_entry()
    if result.startswith("SUCCESS"):
        import FreeCAD
        active = FreeCAD.ActiveDocument
        doc_name = ""
        if active is not None:
            try:
                doc_name = active.Name or ""
            except (ReferenceError, RuntimeError):
                doc_name = ""
        # The restored doc's Label is the original label — history rows were
        # recorded under the pre-snapshot doc name, which the snapshot-basename
        # Name no longer matches (S11-R3).
        restored_label = ""
        if entry:
            restored_label = entry.get("original_label", "") or ""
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


def rebuild_with_params(params: dict) -> str:
    """Deterministically rebuild the model by replaying the successful code
    history with new parameter values (P12.2) — no LLM involved.

    Contract:
    - Snapshots every involved document FIRST: the rebuild is undoable, and
      a failure rolls all documents back to the pre-rebuild state.
    - Deletes only cq_show-owned objects (cqobj_ prefix) — user objects are
      never touched (same ownership model as cq_show).
    - First line carries OK:/FAIL:/ERROR: per the loop result protocol.
    """
    history = get_code_history()
    if not history:
        return "ERROR: No rebuildable code history in this session yet."

    # --- Resolve the document each segment targets -------------------------
    resolved: list[tuple] = []  # (doc, code)
    missing = []
    for doc_name, code in history:
        doc = None
        if doc_name:
            try:
                doc = FreeCAD.getDocument(doc_name)
            except (NameError, RuntimeError):
                doc = None
            if doc is None:
                # A restored snapshot renames the document after the snapshot
                # basename; the original name survives as the Label (S11-R3).
                for open_doc in FreeCAD.listDocuments().values():
                    if getattr(open_doc, "Label", "") == doc_name:
                        doc = open_doc
                        break
            if doc is None:
                # auto-created documents may have been closed; recreate by
                # name so the replay lands in the same document identity
                if doc_name == "CadAgentModel":
                    doc = FreeCAD.newDocument(doc_name)
                else:
                    missing.append(doc_name)
                    continue
        else:
            doc = FreeCAD.ActiveDocument
            if doc is None:
                missing.append("(active document)")
                continue
        resolved.append((doc, code))
    if missing:
        return (
            "ERROR: Cannot rebuild — target document(s) no longer open: "
            + ", ".join(sorted(set(missing)))
            + ". Reopen the document(s), or rebuild via the Agent."
        )

    # --- Snapshot every involved document (undo + rollback anchor) ---------
    involved = []
    seen = set()
    for doc, _code in resolved:
        if doc.Name not in seen:
            seen.add(doc.Name)
            involved.append(doc)
    taken = 0
    try:
        from core.snapshot import take_snapshot_for_doc
        for doc in involved:
            take_snapshot_for_doc(doc)
            taken += 1
    except Exception as e:
        log_warning(f"Rebuild: pre-snapshot failed, undo unavailable: {e}")

    # --- Clean state: vars, params, cq_show-owned objects -------------------
    previous_params = get_param_store()
    previous_vars = dict(_EXEC_NAMESPACE)
    clear_persistent_vars()
    set_param_store(dict(params))
    from agent.cad_helpers import clear_cq_objects
    cleared = 0
    for doc in involved:
        cleared += clear_cq_objects(doc)

    # --- Replay with cross-segment variable continuity ----------------------
    stdout_capture = io.StringIO()
    step = 0
    try:
        with contextlib.redirect_stdout(stdout_capture):
            for step, (doc, code) in enumerate(resolved, 1):
                try:
                    # cq_show without a doc argument lands in the ACTIVE
                    # document — activate the segment's target so replay
                    # matches the original execution (S11-R4).
                    FreeCAD.setActiveDocument(doc.Name)
                except Exception:
                    pass
                namespace = _build_exec_namespace(doc)
                exec(apply_param_values(code, params), namespace)
                _save_user_vars(namespace)
    except Exception as e:
        # Roll every pre-rebuild snapshot back (stack top order = take order)
        from core.snapshot import restore_latest_snapshot
        rolled = 0
        for _ in range(taken):
            if restore_latest_snapshot().startswith("SUCCESS"):
                rolled += 1
            else:
                break
        # Restore the pre-rebuild namespace too — the contract is "a failed
        # rebuild leaves everything as it was" (S11-R3).
        clear_persistent_vars()
        _EXEC_NAMESPACE.update(previous_vars)
        set_param_store(previous_params)
        log_quiet(
            f"Rebuild failed: {type(e).__name__}: {e}\n{traceback.format_exc()}"
        )
        note = _history_replay_note()
        rolled_back = (
            f"FAIL: Rebuild failed at step {step}: {type(e).__name__}: {e}\n"
            f"Rolled back {rolled}/{taken} document(s) to the pre-rebuild "
            f"state; session variables and parameters restored."
        )
        if note:
            rolled_back += "\n" + note
        return rolled_back

    # --- Success: quality gate decides the first line ------------------------
    parts = [
        f"OK: Model rebuilt with {len(params)} parameter(s) "
        f"across {len(resolved)} step(s) ({cleared} old object(s) replaced)."
    ]
    try:
        from core.quality import format_quality_report
        main_doc = resolved[-1][0]
        q_report, used_assembly = _quality_report_for_doc(main_doc)
        parts.append(format_quality_report(q_report))
        if used_assembly:
            parts.append(_ASSEMBLY_NOTE)
        if not q_report.passed:
            parts[0] = "FAIL: Rebuild completed but CAD quality check failed."
    except Exception as e:
        parts[0] = "FAIL: Rebuild completed but CAD quality check crashed."
        parts.append(f"Quality check error: {type(e).__name__}: {e}")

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

    try:
        view.viewIsometric()
        view.fitAll()
    except Exception:
        pass

    # Give Qt time to repaint the 3D view before capturing
    try:
        from PySide6.QtWidgets import QApplication
        QApplication.processEvents()
    except Exception:
        pass

    png_bytes = None
    capture_method = ""

    # Method 1: FreeCAD native saveImage (most reliable — uses Coin3D offscreen)
    import tempfile
    tmp_path = os.path.join(tempfile.gettempdir(), "cadagent_capture.png")
    try:
        view.saveImage(tmp_path, 1280, 720, "Current")
        with open(tmp_path, "rb") as f:
            png_bytes = f.read()
        capture_method = "saveImage"
    except Exception:
        png_bytes = None
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass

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
    return _call_vision_offthread(
        lambda: analyze_image(image_base64, prompt, mime_type="image/png"),
    )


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
register_tool("undo_last", _tool_undo_last)
register_tool("export_step", _tool_export_step)
register_tool("capture_view", _tool_capture_view)
register_tool("analyze_image", _tool_analyze_image)
