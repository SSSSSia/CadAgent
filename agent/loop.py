"""Agent loop state machine — pure-logic routing extracted from UI.

Owns: iteration count, mode, stop flag, timing.
References: AgentController (session + result).
Does NOT own: threads, UI, FreeCAD.

Usage:
    loop = AgentLoop(controller, context, last_mode)
    action = loop.start(user_text)
    # caller interprets action, starts LLM thread
    action = loop.handle_stream_done(llm_data, has_streaming_text)
    # caller interprets action...
    action = loop.handle_tool_results(executions)
    # caller interprets action...
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from enum import Enum

from agent.react_parser import parse_react_tool_calls
from agent.completion import VerificationProgress, completion_coverage, review_gaps
from agent.request_context import (
    compact_tool_results, output_only, requested_capability, requested_outputs, update_outputs, wire_tools,
)
from agent.request_scope import continued_request, inspection_request, read_only, requests_edit, unrequested_finish, view_only
from agent.tool_defs import GEOMETRY_EDIT_TOOLS, TOOL_DEFINITIONS
from agent.verification import GeometryResult, comparison_fields, measure_design
from agent.design_review import DesignReview, needs_review
from agent.feature_drafts import DraftStore
from agent.intent_review import IntentReview
from core.design_intent import explicit_solid_count, needs_intent
from agent.design_state import capture_design, same_output
from agent.semantic_edit import resolve_protected_edit
from core.design_requirements import classify_revision
from core.edit_scope import split_bounds
from agent.prompts import system_prompt
from agent.references import (
    REF_FIRST_ITERATION, REF_QUALITY_FAILURE, REF_REPAIR_LOOP,
    REF_ITERATION_URGENCY, REF_QUALITY_PASSED_WARN, QUALITY_FIX_MAP,
)
from core.context_history import compact_history
from core.token_budget import TurnBudget
from core.section_requirements import parse as cut_sections
import core.config as _config
from core.logger import log_info


class LoopActionKind(Enum):
    CALL_LLM = "call_llm"
    EXECUTE_TOOLS = "execute_tools"
    FINISH = "finish"


@dataclass
class LoopActionBase:
    """Fields every action carries. Kind-specific payloads live on subclasses."""

    kind: LoopActionKind
    status_state: str = ""
    system_message: str = ""


@dataclass
class CallLlmAction(LoopActionBase):
    messages: list[dict] | None = None
    tools: list[dict] | None = None
    iteration: int = 0
    token_used: int = 0
    token_budget: int = 0
    token_trimmed: bool = False
    history_compacted: bool = False
    extracting: bool = False


@dataclass
class ExecuteToolsAction(LoopActionBase):
    tool_calls: list[dict] = field(default_factory=list)


@dataclass
class FinishAction(LoopActionBase):
    success: bool = False
    summary: str = ""
    from_stream: bool = False
    iterations: int = 0
    verified_count: int = 0
    planned_count: int = 0
    draft_size: tuple = ()
    draft_warning: bool = False


_ACTION_FOR_KIND = {
    LoopActionKind.CALL_LLM: CallLlmAction,
    LoopActionKind.EXECUTE_TOOLS: ExecuteToolsAction,
    LoopActionKind.FINISH: FinishAction,
}


def LoopAction(kind: LoopActionKind, **kwargs):
    """Build the action subclass for *kind*. Unknown fields are rejected."""
    cls = _ACTION_FOR_KIND[kind]
    allowed = {item.name for item in cls.__dataclass_fields__.values()}
    unknown = set(kwargs) - allowed
    if unknown:
        names = ", ".join(sorted(unknown))
        raise TypeError(f"{cls.__name__} does not accept {names}")
    return cls(kind=kind, **kwargs)


@dataclass
class ToolExecution:
    tool_name: str
    tool_args: str
    tool_id: str
    description: str
    result: str
    is_error: bool


def _error_signature(result: str) -> str:
    """Normalized head of an error result, for repeat detection.

    Strips the result prefix, keeps the first line, and blanks the digits —
    FreeCAD tracebacks differ in line numbers every time (S11-R4).
    """
    diagnostic = getattr(result, "diagnostic", None)
    if diagnostic:
        # Keep node IDs and array indices. These digits identify different
        # repairs, unlike volatile line numbers in Python tracebacks.
        return json.dumps(diagnostic, sort_keys=True)
    text = result or ""
    for prefix in ("ERROR: ", "FAIL: ", "ERROR:", "FAIL:"):
        if text.startswith(prefix):
            text = text[len(prefix):]
            break
    first_line = text.strip().splitlines()[0] if text.strip() else ""
    return re.sub(r"\d+", "#", first_line)[:120]


class AgentLoop:
    """Pure-logic agent loop state machine.

    Returns LoopAction instructions for the caller (UI layer) to interpret.
    No Qt or FreeCAD dependencies.
    """

    def __init__(self, controller, context: str, last_mode: str = "auto", *,
                 measure=measure_design, capture=None, available_tools=None, direct=False):
        self._controller = controller
        self._prefer_direct = direct
        self._draft_calls = 0
        known = {t["function"]["name"] for t in TOOL_DEFINITIONS}
        self._available_tools = None if available_tools is None else known.intersection(available_tools)
        self._context = context
        self._mode: str = last_mode or "auto"
        self._iteration: int = 0
        self.budget = TurnBudget()
        self._turn_start = 1
        self._stopped: bool = False
        self._start_time: float = time.time()
        self._recent_errors: list[str] = []
        # Historical name. Both geometry tools now satisfy the edit prerequisite.
        self._execute_code_called: bool = False
        self._published = False
        self._last_quality_passed: bool | None = None
        self._last_quality_summary: str = ""
        self._last_quality_issue: str = ""
        self._quality_gate_blocks: int = 0  # escape hatch counter
        # Steering queue (Pi-style, decision point 7): user input received
        # while a turn is running, injected as user messages at the next
        # LLM call boundary.
        self._steering: list[str] = []
        self._request = ""
        self._view_only = False
        self._read_only = False
        self._view_ok = False
        self._vision_unavailable = False
        self._pending_verification: set[str] | None = None
        self._mismatches = []
        self._comparison_error = ""
        self._verified = None
        self._observed_geometry = False
        self._measure = measure
        self._capture = capture or (capture_design if measure is measure_design else None)
        self._inspection = False
        self._inspection_target = ""
        self.review = None
        self.drafts = DraftStore()
        self.intent = None
        self._checks = VerificationProgress()
        self.local_edit = False
        self.local_creation = False
        self._last_incomplete = None
        self._unchanged_edits = 0
        self._clean_edit_target = ""
        self._outstanding = {}
        self._bounded = False
        self._scope_invalid = False
        self._repair_tool = ""
        self._completed_outputs: set[str] = set()
        self._output_retry = False

    @property
    def iteration(self) -> int:
        return self._iteration

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def stopped(self) -> bool:
        return self._stopped

    @property
    def start_time(self) -> float:
        return self._start_time

    def request_stop(self) -> None:
        self._stopped = True

    def update_document_context(self, context: str) -> None:
        """Replace the turn-start snapshot before the next model request."""
        self._context = context

    @property
    def design_report(self):
        original = self.review.report if self.review else None
        return self.intent.report(original) if self.intent else original

    def _plan_creation(self):
        self.intent = None
        if self._read_only or self._bounded or self.review and self.review.guarded:
            return
        if not self._open_creation() and not (self.review and needs_review(self._request)
                                              and classify_revision(self._request) not in ("edit", "preserve")):
            return
        # A relation such as equal width leaves the dimensions of a draft open.
        numeric = self.review and any(
            r["kind"] != "unknown" and (r["kind"] != "cut_section" or re.search(r"\d", self._request))
            for r in self.review.requirements.rows)
        if needs_intent(self._request, dimensional=bool(numeric)):
            if self.review and requests_edit(self._request) and classify_revision(self._request) == "replace":
                if self.review.assign_spatial_points(self._request) and not self.review.requirements.rows:
                    # All numeric tokens belong to mandatory spatial checks.
                    # An empty dimension review issues an unrelated unknown.
                    self.review = None
            fixed = numeric and any(r.get("kind") not in ("unknown", "solid_count")
                                        for r in self.review.requirements.rows)
            reference = (self.review.requirements.rows if numeric and not self.review.collecting
                         and not self.review.live and not self.review.inherited else ())
            self.intent = IntentReview(self._request, dimensional=bool(fixed), reference_rows=reference)
            if (self._prefer_direct and self._free_creation() and not self.intent.needs_reply()
                    and not self._missing_outputs() and not self.tool_restriction("execute_code", "{}")):
                self.intent.direct = True
                self._draft_calls = 0

    @property
    def _direct(self):
        return bool(self.intent and self.intent.direct)

    def _free_creation(self):
        """Only choose the construction method when the user left it open."""
        return (self.intent.concept and self._open_creation() and not self._published and not self.intent.anchors
                and not explicit_solid_count(self._request) and not re.search(
                    r"参数化|特征树|特征图|脚本|代码|apply_features|execute_code|python|cadquery|"
                    r"\b(?:parametric|feature (?:tree|graph)|script|code)\b", self._request, re.I))

    @property
    def verification_notice(self):
        """UI message key and arguments based only on this turn's tool evidence."""
        if self._pending_verification is not None:
            return "verification_incomplete", {}
        if self._direct or self.design_report:
            return None  # the host recap supersedes the single-call notice
        if self._verified:
            return "verification_checked", self._verified
        if self._observed_geometry:
            return "verification_unchecked", {}
        return None

    def tool_restriction(self, name: str, args: str) -> str:
        """Apply the request scope even if a provider ignores its tool list."""
        if self._available_tools is not None and name not in self._available_tools:
            return "ERROR: This host does not provide that tool. Use only the available tools."
        if self._view_only and name != "set_view":
            return "ERROR: Camera-only request. Use set_view. No geometry was changed."
        if self._read_only and (name in GEOMETRY_EDIT_TOOLS or name == "undo_last"):
            return "ERROR: Read-only request. Use the document measurements. No geometry was changed."
        if self._steering:
            return "ERROR: Request revised. Wait for the latest instructions before executing more tools."
        if self._direct and name != "execute_code":
            return "ERROR: Build the complete draft with execute_code in one call."
        if self.intent and self.intent.replanning and name != "execute_code":
            return "ERROR: The unbuilt draft expired. Use one execute_code call with a fresh checked design."
        if self._output_retry and name not in self._missing_outputs():
            return "ERROR: Only the outstanding output actions are available. Keep the current geometry."
        if self._bounded:
            if name in ("execute_code", "undo_last"):
                return "ERROR: Local edits can only change existing parameters."
            if name == "apply_features" and self._execute_code_called and self._last_quality_passed:
                return "ERROR: Local edit already committed. Verify or report the result."
        if self.review and self.review.guarded and name == "undo_last":
            return "ERROR: Protected revision. Retry from the accepted geometry without undoing it."
        if self.intent and self.intent.restoration_failed:
            return "ERROR: Document restoration unconfirmed. Stop editing and inspect the document."
        if self.intent and self.intent.live and name in GEOMETRY_EDIT_TOOLS:
            return "ERROR: The planned output was published. Use read-only tools or finish."
        if (self.intent and not self.intent.live and (self.intent.brief or self.drafts.base)
                and name in ("verify_geometry", "capture_view", "export_step")):
            return "ERROR: No published result yet. The draft is private. Use the host's rejection measurements."
        if self.drafts.brief_pending and name == "execute_code":
            return "ERROR: Submit the revised intent with the current repair.base first."
        if self.drafts.focus and name == "execute_code":
            return "ERROR: A local draft repair is pending. Use apply_features with repair."
        if self._vision_unavailable and name in ("capture_view", "analyze_image"):
            return "ERROR: Vision unavailable for this turn. Use the measured geometry."
        if not requested_capability(name, self._request):
            return "ERROR: Tool not requested. Stay within the current request."
        if name == "execute_code":
            op = unrequested_finish(self._request, self._code_from_tool_args(args))
            if op:
                return (
                    f"ERROR: Unrequested {op} blocked before execution. Geometry unchanged. "
                    "Keep the last valid geometry if complete. For display use set_view."
                )
        return ""

    def queue_steering(self, text: str) -> bool:
        """Queue user input for injection at the next LLM call boundary.

        Returns False (input not accepted) when the loop has been stopped —
        the caller should treat it as a normal follow-up message instead.
        """
        if not text or self._stopped:
            return False
        self._steering.append(text)
        return True

    def _drain_steering(self) -> None:
        """Inject queued steering messages as user messages (in order)."""
        while self._steering:
            self.drafts.clear()
            self._checks.reset()
            self._last_incomplete = None
            self._unchanged_edits = 0
            self._repair_tool = ""
            self._completed_outputs.clear()
            self._output_retry = False
            self._clean_edit_target = ""
            text = self._steering.pop(0)
            self._request = continued_request(self._request, text)
            restarting = self._request == text
            if (self.review and self.review.restoration_failed) or (self.intent and self.intent.restoration_failed):
                self._controller.session.add_user_message(text)
                continue
            try:
                _, regions = split_bounds(text)
            except ValueError:
                self._scope_invalid = True
                regions = None
            if self._bounded or regions or self._scope_invalid:
                # Never silently drop or replace an in-flight user's boundary.
                self._scope_invalid = True
                self._controller.session.add_user_message(text)
                continue
            inspect = inspection_request(text)
            if inspect or view_only(text) or read_only(text):
                self.review = None
                if inspect and (re.search(r"\d", text) or cut_sections(text)):
                    self.review = self._new_review(text, inspection=True)
            elif needs_review(text) or requests_edit(text):
                if restarting:
                    self._published = False
                    self.review = self._new_review(text) if needs_review(text) else None
                elif self.review and not self.review.inspection:
                    self.review.steer(text)
                elif not (self.intent and not self.intent.live and not needs_review(text)):
                    self.review = self._new_review(text)
                self._execute_code_called = False
                self._last_quality_passed = None
            if needs_review(text) or requests_edit(text) or read_only(text) or view_only(text) or inspect:
                self._inspection = inspect
                self._inspection_target = ""
                self._pending_verification = self._verified = None
                self._mismatches.clear()
                self._comparison_error = ""
                self._quality_gate_blocks = 0
                self._view_only = view_only(text)
                self._view_ok = False
                self._read_only = read_only(text) or self._view_only or inspect
            self._controller.session.add_user_message(text)
            if (self.intent and self.intent.live and not self._read_only
                    and not needs_review(text) and not requests_edit(text)):
                # A request for an explanation or delivery does not grant a
                # second publication, or erase the live result's evidence.
                continue
            self._plan_creation()

    def _new_review(self, text, inspection=False):
        return DesignReview(text, self._measure, capture=self._capture,
                            previous=self._controller.session.design_state, inspection=inspection)

    def _gaps(self):
        gaps = review_gaps(self.review, self._request)
        pending = self._missing_outputs()
        if pending:
            gaps["reasons"].append("pending_output")
            gaps["outputs"] = sorted(pending)
        if self._pending_verification is not None:
            gaps["reasons"].append("comparison_pending")
        return gaps

    def _finish_action(self, **fields) -> LoopAction:
        """Build a FINISH action, first draining queued steering.

        A turn can end without ever reaching the next LLM call boundary
        (plain-text finish, stop, API error, iteration cap) — so
        prepare_llm_call is never entered and its drain never runs. Without
        this, input the panel already announced as queued would silently
        vanish with the loop (S11-R2).
        """
        if self._outstanding:
            self._close_outstanding()
            fields.update(success=False, from_stream=False)
        if self._steering:
            self._drain_steering()
            if fields.get("success"):
                fields.update(success=False, from_stream=False, summary="design_superseded")
        if fields.get("success") and self.intent and not self.intent.fresh():
            self._controller.session.discard_rejected_summary()
            fields.update(success=False, from_stream=False, summary="design_unknown",
                          verified_count=0, planned_count=0, draft_size=())
        if (self.review and self.review.restoration_failed) or (self.intent and self.intent.restoration_failed):
            fields.update(success=False, from_stream=False, summary="design_restore_failed")
        if self.review and self.review.report:
            self.review.report["gaps"] = self._gaps()
        if self.review and self.review.report and not self.review.inspection:
            coverage = completion_coverage(self.review, self._request)
            if not fields.get("success"):
                coverage["complete"] = False
                coverage["reasons"].append("turn_incomplete")
            self.review.report["coverage"] = coverage
        if self.intent and self.intent.live:
            # Do not carry a replaced model's accepted targets into a new creation.
            self._controller.session.design_state = {}
        if fields.get("success") and self.review and not self._read_only:
            self._controller.session.design_state = self.review.accepted_state()
        self.drafts.clear()
        return LoopAction(kind=LoopActionKind.FINISH, **fields)

    def start(self, user_text: str) -> LoopAction:
        self.drafts.clear()
        original = user_text
        try:
            user_text, regions = split_bounds(original)
        except ValueError:
            self._controller.session.add_user_message(original)
            return self._finish_action(success=False, summary="local_syntax")
        self._request = user_text
        self._view_only = view_only(user_text)
        self._inspection = inspection_request(user_text)
        self._read_only = read_only(user_text) or self._view_only or self._inspection or output_only(user_text)
        if self._inspection and (re.search(r"\d", user_text) or cut_sections(user_text)):
            self.review = self._new_review(user_text, inspection=True)
        elif not self._read_only and (needs_review(user_text)
                or classify_revision(user_text) in ("edit", "preserve") and
                self._controller.session.design_state and requests_edit(user_text)):
            self.review = self._new_review(user_text)
        if regions:
            if self._read_only or not self.review or not self.review.bind_regions(regions):
                self._controller.session.add_user_message(original)
                return self._finish_action(success=False, summary="local_requires_plan")
            self._bounded = True
            available = self._available_tools
            allowed = {"apply_features", "verify_geometry", "set_view"}
            self._available_tools = allowed if available is None else available & allowed
        plan = None
        if (self.review and not self._bounded and not self._read_only and not self._missing_outputs()
                and not self.tool_restriction("apply_features", "{}")):
            from agent.contract_plan import prepare_creation
            plan = prepare_creation(self.review)
        if plan is None:
            self._plan_creation()
        self._refresh_system_prompt()
        self._turn_start = self._controller.session.message_count()
        self._controller.session.add_user_message(original)
        log_info(f"Agent loop started: mode=auto, context={len(self._context)} chars")
        if (self.review and not self._read_only and not self._missing_outputs()
                and not self.tool_restriction("apply_features", "{}")):
            patch = None if plan is not None else resolve_protected_edit(self.review)
            if plan is not None or patch:
                self.local_edit = True
                self.local_creation = plan is not None
                args = json.dumps({"plan": plan} if self.local_creation else {"changes": patch}, allow_nan=False)
                return LoopAction(kind=LoopActionKind.EXECUTE_TOOLS, tool_calls=[{
                    "id": "local", "type": "function",
                    "function": {"name": "apply_features", "arguments": args},
                }])
        if self.review and not self._read_only and not self._bounded:
            if self.review.section_stop or self.review.section_edit:
                return self._finish_action(success=False, summary=self.review.section_stop or "section_driver")
        return self.prepare_llm_call()

    def _build_context(self) -> str:
        """Build full context string including parameters, document state,
        and phase-aware reference snippets injected based on agent state.

        Inspired by text-to-cad's progressive documentation pattern:
        instead of sending the full reference every turn, inject only
        what's relevant for the current phase. This saves tokens (24K budget)
        and focuses the LLM's attention.
        """
        parts: list[str] = []

        # --- Always: parameters ---
        try:
            from agent.tools import get_param_store
            params = get_param_store()
        except ImportError:
            params = {}
        if params:
            lines = ["CURRENT DESIGN PARAMETERS:"]
            for name, value in sorted(params.items()):
                lines.append(f"  {name} = {value}")
            parts.append("\n" + "\n".join(lines))

        # --- Always: document context ---
        if self._context:
            parts.append(f"\nCURRENT DOCUMENT CONTEXT:\n{self._context}")
        if self._direct:
            # A direct request needs neither a graph grammar nor a sampling brief.
            return "".join(parts)
        if self.intent:
            parts.append(self.intent.context(brief_only=self.drafts.brief_pending,
                                             allow_python=not self.tool_restriction("execute_code", "{}")))
        if self.review:
            parts.append(self.review.context())
            if self.review.report:
                gaps = self._gaps()
                if gaps["reasons"]:
                    parts.append("\nScope incomplete. Address any remaining user instructions. "
                                 "Do not infer full compliance from passing rows. Repair only a measured "
                                 "mismatch. Repeating a check cannot resolve an unrecognized requirement. "
                                 "Report unresolved gaps without rebuilding. "
                                 "Uncovered offsets in the request are zero-based, end exclusive: "
                                 + json.dumps(gaps, separators=(",", ":")))
        if self._checks.repeats and not (self.intent and self.intent.replanning):
            parts.append("\nThe same tool sequence returned unchanged evidence. Do not repeat it. "
                         "Complete outstanding tasks, correct a confirmed mismatch, or report unknowns now.")

        if self._pending_verification is not None:
            fields = ", ".join(sorted(self._pending_verification)) or "requested fields"
            if self._supplementary_check():
                parts.append(f"\nUnresolved supplemental comparison: {fields}. Report the uncertainty. "
                             "Do not repeat a failed check without new evidence or rebuild to match an assumption.")
            else:
                parts.append(f"\nDocument verification incomplete. Retry verify_geometry with {fields}. "
                             "Printed values cannot clear a failed check.")

        if self._output_retry:
            parts.append("\nKeep the current result. Complete only the outstanding output actions.")
            return "".join(parts)
        if self._read_only:
            # Avoid conflicting build/repair checklists in camera and inspection turns.
            parts.append("\nThis turn is read-only. Keep the current model and its history intact.")
            if self._available_tools is None or "set_view" in self._available_tools:
                parts.append(" Use set_view for camera changes.")
            if self._inspection and (self._available_tools is None or "verify_geometry" in self._available_tools):
                parts.append(" Use verify_geometry for fresh document measurements before reporting.")
            return "".join(parts)

        # --- Phase-aware: first execution checklist ---
        # iteration 0 is start(); the first prepare_llm_call and a same-turn
        # ReAct switch both observe iteration 1. Keep the checklist through
        # that first model call (S8-R6).
        if self.drafts.brief_pending:
            parts.append("\nOnly resubmit the corrected intent with repair.base=" + self.drafts.base +
                         ". The unexecuted plan is cached. Do not repeat its nodes or parameters.")
        elif self.drafts.base:
            parts.append("\nFor a patch use repair.base=" + self.drafts.base
                         + ". Keep unaffected nodes and parameter bindings.")
            if not self.drafts.focus:
                parts.append(" To remove, add or replace nodes send the complete corrected plan without repair.")
            if self.intent and not self.intent.brief:
                parts.append("\nIntent has not been frozen. Include intent together with the repaired graph or patch.")
            if self.drafts.passed:
                parts.append("\nRetained draft passed spatial indices " + json.dumps(sorted(self.drafts.passed))
                             + ". Count is 0, checks start at 1. Preserve them on the next trial.")
        elif self._creating_graph():
            parts.append("\nGraph preflight: check all references, positive lengths, signed directions, "
                         "world origin and cutter overlap. Apply one connected plan. "
                         "If rejected, correct the plan before resubmitting.")
        elif self._iteration <= 1 and (self._available_tools is None or "execute_code" in self._available_tools):
            parts.append("\nFor execute_code only:" + REF_FIRST_ITERATION)

        # --- Phase-aware: quality failure guidance ---
        if self._last_quality_passed is False and self._repair_tool != "apply_features":
            parts.append(REF_QUALITY_FAILURE)

        # --- Phase-aware: repeated errors ---
        if len(self._recent_errors) >= 2 and self._repair_tool != "apply_features":
            parts.append(REF_REPAIR_LOOP)

        # --- Phase-aware: quality passed with warnings ---
        if self._last_quality_passed is True and self._last_quality_summary:
            if "warn" in self._last_quality_summary.lower():
                parts.append(REF_QUALITY_PASSED_WARN)

        # --- Phase-aware: approaching iteration limit ---
        current = self._iteration + self.budget.extractions
        if current >= _config.MAX_ITERATIONS - 2 and self._iteration > 0:
            parts.append(
                REF_ITERATION_URGENCY.format(
                    max_iter=_config.MAX_ITERATIONS,
                    current=current,
                )
            )

        return "".join(parts)

    def prepare_llm_call(self) -> LoopAction:
        if self._stopped:
            return self._finish_action(
                success=False,
                summary="Agent stopped.",
                iterations=self._iteration,
            )

        if max(self._iteration, self.budget.calls) >= _config.MAX_ITERATIONS:
            return self._finish_action(
                success=False,
                summary="Max iterations reached.",
                iterations=self._iteration,
            )

        # Safe boundary: queued steering input joins the next request
        self._drain_steering()
        if self.intent and self.intent.restoration_failed:
            return self._finish_action(success=False, summary="design_restore_failed", iterations=self._iteration)
        if self._scope_invalid:
            return self._finish_action(success=False, summary="local_restate", iterations=self._iteration)
        if self.review:
            if self.review.conflict or self.review.restoration_failed:
                return self._finish_action(success=False, summary="design_conflict")
            if self.review.collecting:
                messages = self.review.extraction_messages()
                prepared = self.budget.prepare(messages, None, protect_from=1, extracting=True)
                if prepared is None:
                    return self._finish_action(success=False, summary="context_limit", iterations=self._iteration)
                messages, used, budget, _ = prepared
                return LoopAction(
                    kind=LoopActionKind.CALL_LLM, extracting=True, messages=messages, tools=None,
                    token_used=used, token_budget=budget, status_state="thinking",
                )

        if self._direct:
            if self._draft_calls >= 3:
                return self._finish_action(success=False, summary="draft_failed", iterations=self._iteration)
            self._draft_calls += 1
        self._iteration += 1
        enabled = self._refresh_system_prompt()
        tools = None if self._mode == "react" else wire_tools(
            enabled, bounded=self._bounded, detailed=self._repair_tool == "apply_features",
            creating=self._creating_graph(), repair=bool(self.drafts.base), repair_op=self.drafts.operation,
            intent=bool(self.intent and not self.intent.brief and not self._direct), scoped=bool(self.drafts.focus),
            direct=self._direct,
            automatic=bool(self.intent and self.intent.automatic),
            anchored=bool(self.intent and self.intent.anchors), concept=bool(self.intent and self.intent.concept),
            ticket_id=self.drafts.base, local_fields=self.drafts.local_fields(),
            brief_only=self.drafts.brief_pending)
        messages = self._controller.session.get_messages()
        boundary = self._turn_start
        compacted = boundary > 1 and boundary < len(messages)
        if compacted:
            current = len(messages) - boundary
            messages = compact_history(messages, boundary)
            boundary = len(messages) - current
        messages = compact_tool_results(messages, self.drafts.base, self._context)
        prepared = self.budget.prepare(messages, tools, protect_from=boundary)
        if prepared is None:
            self._iteration -= 1
            return self._finish_action(success=False, summary="context_limit", iterations=self._iteration)
        messages, used, budget, trimmed = prepared

        log_info(
            f"LLM call iteration {self._iteration}/{_config.MAX_ITERATIONS}, "
            f"mode={self._mode}, {len(messages)} messages"
        )

        return LoopAction(
            kind=LoopActionKind.CALL_LLM,
            messages=messages,
            tools=tools,
            iteration=self._iteration,
            token_used=used,
            token_budget=budget,
            token_trimmed=trimmed,
            history_compacted=compacted,
            status_state="thinking",
        )

    def handle_stream_done(self, data: dict, has_streaming_text: bool) -> LoopAction:
        self.budget.received(data.get("usage"))
        choices = data.get("choices") or []
        # An in-flight completion or tool batch belongs to the pre-steering
        # revision. Drop it before recording prose or dispatching stale code.
        if (self._steering and self._request and not self._stopped
                and not data.get("interrupted") and choices
                and choices[0].get("finish_reason") != "interrupted"
                and not (self.review and self.review.collecting)):
            return self.prepare_llm_call()
        if self.review and self.review.collecting:
            # Extraction is data only. Never dispatch a tool from this response
            # or let a provider's natural-language draft enter session history.
            choice = choices[0] if choices else {}
            if self._stopped or choice.get("finish_reason") == "interrupted" or data.get("interrupted"):
                self._stopped = True
                return self._finish_action(success=False, summary="Stopped by user.")
            msg = choice.get("message") or {}
            text = msg.get("content") if not msg.get("tool_calls") and choice.get("finish_reason") == "stop" else ""
            self.review.accept_proposal(text)
            # Extraction can resolve an initially unknown dimensional request.
            # Choose the tool contract from grounded targets before the first
            # build, not the provisional rows from the start of the turn.
            self._plan_creation()
            return self.prepare_llm_call()
        if not choices:
            # Malformed/empty API response — never index blindly (S2-A10)
            return self._finish_action(
                success=False,
                summary="API returned a malformed or empty response.",
                iterations=self._iteration,
            )
        choice = choices[0]
        assistant_msg = choice.get("message") or {}
        finish_reason = choice.get("finish_reason", "")
        content = assistant_msg.get("content") or ""
        has_tools = bool(assistant_msg.get("tool_calls"))
        log_info(
            f"LLM response: finish_reason={finish_reason}, "
            f"has_tool_calls={has_tools}, content_len={len(content)}"
        )

        if self._stopped or finish_reason == "interrupted" or data.get("interrupted"):
            self._stopped = True
            # An interrupted stream often cuts tool_calls mid-JSON. Keeping
            # them in history poisons every later request: the API demands a
            # tool result for each tool_call, which never arrives, so every
            # following turn fails with HTTP 400 until the session is
            # abandoned (S11-R2). Drop them; the partial prose stays.
            assistant_msg = {"content": content}
        elif finish_reason not in ("stop", "tool_calls") or has_tools != (finish_reason == "tool_calls"):
            # Truncated streams can contain valid-looking prose or complete
            # earlier calls followed by a partial one. Never dispatch a prefix.
            return self._finish_action(success=False, summary="Incomplete model response.",
                                       iterations=self._iteration)
        elif has_tools:
            calls = assistant_msg["tool_calls"]
            try:
                pending = {}
                for call in calls:
                    key, fn = call["id"], call["function"]
                    if (not isinstance(key, str) or not key or key in pending
                            or not isinstance(fn["name"], str) or not fn["name"]
                            or not isinstance(fn["arguments"], str)
                            or not isinstance(json.loads(fn["arguments"]), dict)):
                        raise ValueError
                    pending[key] = fn["name"]
            except (KeyError, TypeError, ValueError, RecursionError):
                return self._finish_action(success=False, summary="Malformed tool batch.",
                                           iterations=self._iteration)
            self._outstanding = pending
        self._controller.session.add_assistant_message(assistant_msg)

        # User pressed stop during this stream: keep the partial answer in
        # history but finish as an interrupted turn — never present the
        # truncated text as a successful final answer (S3-D7).
        if self._stopped:
            return self._finish_action(
                success=False,
                summary="Stopped by user.",
                from_stream=False,
                iterations=self._iteration,
            )

        if self._direct:
            # A direct turn publishes once. Decline mixed or duplicate tool
            # batches before the first call can mutate the document.
            proposed = assistant_msg.get("tool_calls") or parse_react_tool_calls(content)
            if proposed and (len(proposed) != 1 or proposed[0]["function"]["name"] != "execute_code"):
                self._close_outstanding()
                self._controller.session.add_feedback("Send one execute_code call with the complete shape.")
                return self.prepare_llm_call()
            if proposed and not has_tools:
                self._mode = self._controller.session.last_mode = "react"
                return LoopAction(kind=LoopActionKind.EXECUTE_TOOLS, tool_calls=proposed)

        # --- Mode auto-detection (first iteration) ---
        if self._mode == "auto" and finish_reason == "stop" and self._iteration == 1:
            parsed = parse_react_tool_calls(content)
            if parsed:
                self._mode = "react"
                self._controller.session.last_mode = "react"
                self._refresh_system_prompt()
                return LoopAction(
                    kind=LoopActionKind.EXECUTE_TOOLS,
                    tool_calls=parsed,
                    system_message="Model does not support tool calling, switched to ReAct mode.",
                )
            else:
                self._mode = "tool_calling"
                self._controller.session.last_mode = "tool_calling"
                allowed, reason = self._check_quality_gate()
                if not allowed:
                    return self._quality_gate_block(reason)
                return self._finish_action(
                    success=True,
                    summary=content,
                    from_stream=has_streaming_text,
                    iterations=self._iteration,
                )

        # A valid first bind releases the provisional tool filter. Reject a
        # whole mixed batch here, before any subsequent call could see that.
        parsed = parse_react_tool_calls(content) if self._mode == "react" and not has_tools else []
        if self.intent and self.intent.replanning:
            batch = assistant_msg.get("tool_calls") or parsed
            if batch and (len(batch) != 1 or batch[0]["function"]["name"] != "execute_code"):
                return self._finish_action(success=False, summary="preflight_limit", iterations=self._iteration)

        # --- Tool calling mode (native API) ---
        if finish_reason == "tool_calls":
            self._mode = "tool_calling"
            self._controller.session.last_mode = "tool_calling"
            return LoopAction(
                kind=LoopActionKind.EXECUTE_TOOLS,
                tool_calls=assistant_msg.get("tool_calls", []),
            )

        # --- ReAct mode: check for <tool> tags ---
        if self._mode == "react":
            if parsed:
                return LoopAction(
                    kind=LoopActionKind.EXECUTE_TOOLS,
                    tool_calls=parsed,
                )
            allowed, reason = self._check_quality_gate()
            if not allowed:
                return self._quality_gate_block(reason)
            return self._finish_action(
                success=True,
                summary=content,
                iterations=self._iteration,
            )

        # --- finish_reason == "stop" with no tools — agent done ---
        allowed, reason = self._check_quality_gate()
        if not allowed:
            return self._quality_gate_block(reason)
        return self._finish_action(
            success=True,
            summary=content,
            from_stream=has_streaming_text,
            iterations=self._iteration,
        )

    def _close_outstanding(self):
        # Pair every recorded native tool call, including when Stop interrupts
        # the batch. This is a transport acknowledgement, never edit evidence.
        for key in self._outstanding:
            self._controller.session.add_tool_result(key, "ERROR: Tool execution was interrupted. No result available.")
        self._outstanding.clear()

    def abort(self, summary):
        """Close any undelivered native calls after a host-side failure."""
        return self._finish_action(success=False, summary=summary, iterations=self._iteration)

    def handle_tool_results(self, executions: list[ToolExecution]) -> LoopAction:
        native_batch = bool(self._outstanding)
        invalid_batch = False
        for ex in executions:
            if native_batch:
                if self._outstanding.get(ex.tool_id) != ex.tool_name:
                    invalid_batch = True
                    continue
                del self._outstanding[ex.tool_id]
            result_text = str(ex.result)
            if ex.tool_name in GEOMETRY_EDIT_TOOLS:
                self._repair_tool = ex.tool_name if ex.is_error else ""

            # Error dedup: warn if same error keeps recurring. The signature
            # is normalized — raw heads carry line numbers and OCC chatter
            # that differ on every occurrence, so the REPEATED ERROR
            # guidance and REF_REPAIR_LOOP injection almost never fired
            # (S11-R4).
            if ex.is_error:
                err_sig = _error_signature(ex.result)
                is_repeated = err_sig in self._recent_errors
                if is_repeated:
                    result_text += "\n\nWARNING: REPEATED ERROR."
                    if ex.tool_name == "execute_code":
                        result_text += "\n" + self._get_error_repair_hint(ex)
                    result_text += "\nYou MUST change your approach. Do NOT repeat the same call."
                self._recent_errors.append(err_sig)
                if len(self._recent_errors) > 5:
                    self._recent_errors.pop(0)

            # A local action has no assistant tool call to pair with a response.
            if not self.local_edit:
                if self._mode == "react":
                    self._controller.session.add_feedback(
                        f"[Tool Result for {ex.tool_name}]:\n{result_text}", tool=ex.tool_name
                    )
                else:
                    self._controller.session.add_tool_result(ex.tool_id, result_text)

            if ex.is_error:
                self._controller.result.errors.append(
                    f"[Iter {self._iteration}] {ex.tool_name}: {ex.result[:100]}"
                )
            self._controller.result.tool_calls_log.append({
                "iteration": self._iteration,
                "name": ex.tool_name,
                "description": ex.description,
                "result_preview": ex.result[:200],
                "is_error": ex.is_error,
            })

            if ex.tool_name == "set_view":
                self._view_ok = ex.result.startswith("OK:")
            update_outputs(self._completed_outputs, ex.tool_name, result_text, ex.is_error, self._request)
            if ex.tool_name in ("capture_view", "analyze_image") and ex.result.startswith(
                ("ERROR: Vision API HTTP 403", "ERROR: Vision API HTTP 401",
                 "ERROR: Vision model not configured")
            ):
                self._vision_unavailable = True

            # A refused cosmetic operation did not run. Keep the original
            # geometry verdict instead of forcing a needless rebuild.
            if ex.result.startswith(("ERROR: Camera-only request.", "ERROR: Read-only request.")):
                continue
            if (self._last_quality_passed and ex.result.startswith(
                    ("ERROR: Unrequested ", "ERROR: The planned output was published."))):
                continue

            if ex.tool_name == "undo_last" and not ex.is_error:
                self.drafts.clear()
                self._completed_outputs.clear()
                self._verified = None
                self._clean_edit_target = ""
                self._execute_code_called = False
                self._inspection_target = ""
                if self.review:
                    self.review.on_edit("")

            if isinstance(ex.result, GeometryResult):
                result = ex.result
                self._observed_geometry = True
                if self._inspection and ex.tool_name == "verify_geometry":
                    self._inspection_target = result.target if not ex.is_error and not result.failed else ""
                    if self.review and self._inspection_target:
                        self.review.on_edit(self._inspection_target)
                if result.edited:
                    self._published = True
                    self._completed_outputs.clear()
                    self._verified = None
                    if self.review and not result.reviewed:
                        self.review.on_edit(result.target)
                if result.failed:
                    self._verified = None
                    if self._pending_verification is None:
                        self._pending_verification = set()
                    self._pending_verification.update(result.attempted)
                    if result.mismatch is not None and result.mismatch not in self._mismatches:
                        self._mismatches.append(result.mismatch)
                        self._comparison_error = result.splitlines()[0]
                    # A failed comparison is not an instruction to rebuild a valid object.
                    continue
                if result.checked:
                    fields = comparison_fields(result.checked)
                    if ((not self._pending_verification or self._pending_verification <= fields)
                            and all(result.covers(m) for m in self._mismatches)):
                        self._pending_verification = None
                        self._mismatches.clear()
                        self._comparison_error = ""
                        self._verified = {"target": result.target, "fields": ", ".join(sorted(fields))}
                        self._quality_gate_blocks = 0
                # A printout, an observation or a verification cannot turn a failed
                # edit into a successful one, nor count as a requested modification.
                if not ex.is_error and not result.edited:
                    continue

            if ex.tool_name in GEOMETRY_EDIT_TOOLS:
                self._execute_code_called = True
                self._clean_edit_target = ""
                if (isinstance(ex.result, GeometryResult) and ex.result.edited and not ex.result.warnings
                        and not ex.is_error and not ex.result.failed):
                    self._clean_edit_target = ex.result.target
                first_line = ex.result.split("\n", 1)[0]
                # A report's generic FAIL header carries no actionable cause.
                # Preserve its first issue for the repair prompt without
                # copying stack traces or entire documents into the system role.
                self._last_quality_issue = ""
                if ex.result.startswith("FAIL:") and "\nQuality issues:\n" in ex.result:
                    issue = ex.result.split("\nQuality issues:\n", 1)[1].split("\n", 1)[0]
                    self._last_quality_issue = issue.strip()[:240]
                if ex.result.startswith("OK:"):
                    self._last_quality_passed = True
                    # A passing quality check resets the escape-hatch counter:
                    # the hatch fires on 3 CONSECUTIVE blocks, not 3 total
                    # across the whole turn (S2-A11).
                    self._quality_gate_blocks = 0
                elif ex.result.startswith("FAIL:") or ex.result.startswith("ERROR:"):
                    self._last_quality_passed = False
                else:
                    self._last_quality_passed = False
                self._last_quality_summary = first_line
                self._controller.result.last_quality_passed = self._last_quality_passed
                self._controller.result.last_quality_summary = self._last_quality_summary

        if self._stopped:
            return self._finish_action(success=False, summary="Stopped by user.", iterations=self._iteration)
        if invalid_batch or self._outstanding:
            return self._finish_action(success=False, summary="Incomplete tool batch.", iterations=self._iteration)
        if not self._steering:
            conclusion = self._after_batch(executions)
            if conclusion:
                return conclusion
        if self.local_edit:
            summary = ("design_restore_failed" if self.review.restoration_failed else
                       "design_restored" if self.review.rejected else
                       "design_superseded" if self._steering else "design_local_unconfirmed")
            return self._finish_action(success=False, summary=summary)
        return self.prepare_llm_call()

    def _after_batch(self, executions):
        """Decide before the next request consumes a call or iteration budget."""
        self._checks.observe(executions)
        if self.review and self.review.section_stop:
            return self._finish_action(success=False, summary=self.review.section_stop, iterations=self._iteration)
        if self.intent:
            if self.intent.restoration_failed:
                return self._finish_action(success=False, summary="design_restore_failed", iterations=self._iteration)
            if self._direct:
                if self.intent.live:
                    ex = executions[0] if len(executions) == 1 else None
                    if (ex and ex.tool_name == "execute_code" and not ex.is_error
                            and isinstance(ex.result, GeometryResult) and ex.result.edited and not ex.result.failed
                            and ex.result.target == self.intent.live["target"] and self._check_quality_gate()[0]):
                        return self._finish_action(success=True, summary="Draft created.", iterations=self._iteration,
                                                   draft_size=self.intent.live["size"], draft_warning=ex.result.warnings)
                    return self._finish_action(success=False, summary="design_unknown", iterations=self._iteration)
                if self._draft_calls >= 3:
                    return self._finish_action(success=False, summary="draft_failed", iterations=self._iteration)
                return None
            if not self.intent.brief and self.intent.preflight_failures >= 3:
                if self._try_concept_replan(executions):
                    # Even an identical failed graph can be retired. Only the
                    # alternate method is available on the next request.
                    return None
                return self._finish_action(success=False, summary="preflight_limit", iterations=self._iteration)
            if self.intent.failures >= 3 and not self.intent.live:
                return self._finish_action(success=False, summary="intent_limit", iterations=self._iteration)
            if self.intent.brief and self.intent.live and self._checks.repeats < 2:
                # Close only a clean creation. A plan summary is explicitly
                # partial, never the complete-user-requirements shortcut.
                if (self._clean_edit_target == self.intent.live["target"] and not self._missing_outputs()
                        and self._pending_verification is None and not self.intent.needs_reply()
                        and executions and all(not ex.is_error and ex.tool_name in GEOMETRY_EDIT_TOOLS
                                               and getattr(ex.result, "edited", False) for ex in executions)):
                    allowed, _ = self._check_quality_gate()
                    if allowed:
                        count = len(self.intent.readings)
                        return self._finish_action(
                            success=True, iterations=self._iteration, planned_count=count,
                            summary=f"Created. {count} design checks measured. Assumptions need review.")
                return None
        if self.review and self.review.rejected and not self._gaps()["repairable"]:
            return self._finish_action(success=False, summary="design_restored", iterations=self._iteration)
        if (self.review and self.review.report and not self.review.rejected and not self._read_only
                and any(ex.tool_name == "verify_geometry" and isinstance(ex.result, GeometryResult)
                        and ex.result.target == self.review.target and not ex.is_error and not ex.result.failed
                        for ex in executions) and self._gaps()["retryable"]):
            # Re-read the original requirements after a transient read failure.
            # The tool's own expectations cannot substitute for these targets.
            self.review.decision()
        if (self.review and self.review.report and self.review.live
                and any(getattr(ex.result, "edited", False) for ex in executions)):
            # A new transaction may publish exactly the same world geometry.
            # Compare mass, topology, measured targets and remaining work, not
            # the model's script text or a success flag.
            live, gaps = self.review.live, self._gaps()
            previous = self._last_incomplete
            repeated = (previous and live.get("snapshot", {}).get("signature")
                        and live.get("target") == previous[0].get("target") and same_output(previous[0], live)
                        and previous[1:] == (gaps, self.review.report["rows"]))
            self._unchanged_edits = self._unchanged_edits + 1 if repeated else 0
            self._last_incomplete = (live, gaps, self.review.report["rows"]) if gaps["reasons"] else None
        if self._checks.repeats >= 2 or self._unchanged_edits >= 2:
            # Repeating a comparison cannot turn unknowns or failures into
            # verified results. Show the latest live evidence and stop.
            if self.review and not self.review.rejected:
                self.review.decision()
            return self._finish_action(success=False, summary="design_stalled", iterations=self._iteration)
        if (not executions or self._read_only or self._last_quality_passed is not True
                or self._pending_verification is not None or not self.review
                or not self._clean_edit_target or self._clean_edit_target != self.review.target
                or any(ex.is_error or not isinstance(ex.result, GeometryResult)
                       or ex.result.failed or ex.result.warnings or ex.result.target != self.review.target
                       or not (ex.tool_name in GEOMETRY_EDIT_TOOLS and ex.result.edited
                               or ex.tool_name == "verify_geometry" and ex.result.checked) for ex in executions)
                or not completion_coverage(self.review, self._request)["complete"]):
            return None
        # Run the normal completion gate, including a *fresh* read of the
        # document identity and geometry, even on the last allowed iteration.
        allowed, _ = self._check_quality_gate()
        if allowed and completion_coverage(self.review, self._request)["complete"]:
            count = len(self.review.report["rows"])
            return self._finish_action(success=True, verified_count=count, iterations=self._iteration,
                                       summary=f"Verified {count} measured geometric constraints.")
        return None

    def _try_concept_replan(self, executions):
        """Spend one existing call slot on a different construction, never on a fourth graph patch."""
        intent = self.intent
        if (intent.replanning or not self._free_creation()
                or intent.live or intent.brief or intent.failures >= 3
                or self._pending_verification is not None or self._unchanged_edits >= 2
                or self.drafts.focus or self.drafts.passed or self.drafts.protected_cuts
                or self.drafts.brief_pending or self.tool_restriction("execute_code", "{}")
                or not executions or not all(ex.tool_name == "apply_features" and ex.is_error
                                             and getattr(ex.result, "diagnostic", None) for ex in executions)):
            return False
        # No checks have frozen and no edit ran. Drop only the unmeasured ticket.
        # Normal call limits, tool restrictions and transactional validation still apply.
        self.drafts.clear()
        intent.replanning = True
        return True

    def _open_creation(self):
        """An explicit new design may have no numerical targets to extract."""
        return (self.review is None and not self._read_only and not self._bounded
                and requests_edit(self._request) and classify_revision(self._request) == "replace")

    def _supplementary_check(self):
        return bool(self._pending_verification is not None and (self._open_creation() or self.intent and self.intent.live)
                    and self._clean_edit_target and not self._missing_outputs()
                    and self._last_quality_passed is True)

    def _creating_graph(self):
        """Use a creation-only schema until the first published design, including retries."""
        if (self._read_only or self._bounded or self._output_retry or self._direct
                or self.intent and self.intent.replanning
                or self._available_tools is not None and "apply_features" not in self._available_tools):
            return False
        if self.review is None:
            return self._open_creation() and not self._published
        return bool(self.review.changes and not self.review.baseline and not self.review.target
                    and classify_revision(self._request) not in ("edit", "preserve"))

    def _refresh_system_prompt(self) -> tuple[str, ...]:
        """Resolve one capability set for prompt, ReAct examples and native tools."""
        names = (t["function"]["name"] for t in TOOL_DEFINITIONS)
        enabled = tuple(name for name in names if not self.tool_restriction(name, "{}"))
        python_help = bool(self.intent and self.intent.replanning) or self._repair_tool == "execute_code" or bool(
            re.search(r"python|cadquery|cq\.|assemble_links|装配|\bassembly\b", self._request, re.I))
        template = system_prompt(self._mode == "react", enabled, bounded=self._bounded, compact=True,
                                 python_help=python_help, creating=self._creating_graph(),
                                 repair=bool(self.drafts.base), scoped=bool(self.drafts.focus),
                                 brief_only=self.drafts.brief_pending, direct=self._direct)
        self._controller.session.set_system_prompt(
            template.replace("{context}", self._build_context())
        )
        return enabled

    def _missing_outputs(self):
        # Pure view commands already have their own camera-only gate.
        return set() if self._view_only else requested_outputs(self._request) - self._completed_outputs

    def _check_quality_gate(self) -> tuple[bool, str]:
        """Check whether the quality gate allows FINISH with success=True.

        Returns (allowed, reason). allowed=True if gate passes or is not
        applicable (no edit was requested or attempted).

        Escape hatch: after 3 consecutive quality gate blocks, allow FINISH
        with success=False to prevent infinite retry loops.
        """
        if self._direct and not self.intent.live:
            return False, "No published draft. Build the complete shape and display it with cq_show."
        if self._view_only:
            return self._view_ok, "Use set_view to adjust the camera without modifying geometry."
        if self._pending_verification is not None:
            fields = ", ".join(sorted(self._pending_verification)) or "the requested constraints"
            return False, (
                f"Comparison incomplete. Use verify_geometry with {fields} against the current "
                "document. Keep the original requested values. Do not substitute printouts "
                "or change geometry to repair a check. Report unresolved discrepancies."
            )
        if self._read_only:
            if self._inspection:
                if not self._inspection_target:
                    return False, "Use verify_geometry to measure the current object before reporting."
                if self.review:
                    decision = self.review.decision()
                    if decision != "pass":
                        return False, "design_" + decision
            return (False, "missing_output") if self._missing_outputs() else (True, "")
        if self.review and self.review.rejected:
            return False, "design_restored"
        if not self._execute_code_called and requests_edit(self._request):
            return False, "The requested geometry change has not been made."
        if self.review and self._last_quality_passed is not False:
            decision = self.review.decision()
            if decision in ("fail", "unknown"):
                return False, "design_" + decision
        if self._last_quality_passed is None or self._last_quality_passed:
            return (False, "missing_output") if self._missing_outputs() else (True, "")
        return False, self._last_quality_summary

    def _quality_gate_block(self, reason: str) -> LoopAction:
        """Block FINISH, inject quality feedback with targeted fix suggestion.

        Inspired by text-to-cad's classified repair loop: instead of a generic
        "fix geometry" message, extract the specific QualityIssue code from the
        failure reason and inject a targeted repair instruction from
        QUALITY_FIX_MAP.

        Escape hatch: after 3 consecutive blocks, allow FINISH with
        success=False to prevent infinite retry loops where the agent
        cannot fix the quality issue.
        """
        if self.intent and self.intent.replanning:
            self._controller.session.discard_rejected_summary()
            return self._finish_action(success=False, summary="preflight_limit", iterations=self._iteration)
        if reason == "missing_output":
            self._controller.session.discard_rejected_summary()
            missing = sorted(self._missing_outputs())
            if self._output_retry or any(self.tool_restriction(name, "{}") for name in missing):
                return self._finish_action(success=False, summary="design_unknown", iterations=self._iteration)
            self._output_retry = True
            self._controller.session.add_feedback(
                "CAD QUALITY GATE: Missing successful actions on the current result: "
                + ", ".join(missing) + ". Perform only these requested actions. Do not change the geometry."
            )
            return self.prepare_llm_call()
        if self._supplementary_check():
            # A comparison chosen without a design contract remains unresolved.
            # Do not turn it into a mandatory repair or accept a success claim.
            self._controller.session.discard_rejected_summary()
            return self._finish_action(success=False, summary="design_unconfirmed_check",
                                       iterations=self._iteration)
        if reason in ("design_fail", "design_unknown", "design_restored") and self.review:
            self._controller.session.discard_rejected_summary()
            # Ordinary successful tool calls reset _quality_gate_blocks. Limit
            # design-specific retries independently to avoid a rebuild loop.
            if (self._read_only or reason == "design_unknown" or self.review.repairs >= 2
                    or not self._gaps()["repairable"]):
                return self._finish_action(
                    success=False, summary=reason, iterations=self._iteration,
                )
            self.review.repairs += 1
            return self.prepare_llm_call()
        # A confirmed discrepancy is the answer to a read-only inspection.
        # Show the kernel result instead of asking for model changes or
        # silently accepting a different expectation.
        self._controller.session.discard_rejected_summary()
        if self._read_only and self._comparison_error:
            return self._finish_action(
                success=False, summary=self._comparison_error, iterations=self._iteration,
            )
        self._quality_gate_blocks += 1

        # Escape hatch — stop forcing retries after 3 failed quality gates
        if self._quality_gate_blocks >= 3:
            log_info(
                f"Quality gate escape hatch: {self._quality_gate_blocks} blocks, "
                f"allowing FINISH with failure"
            )
            return self._finish_action(
                success=False,
                summary=(
                    f"Agent stopped after quality gate blocked {self._quality_gate_blocks} "
                    f"attempts. Last issue: {reason}"
                ),
                iterations=self._iteration,
            )

        fix_hint = self._get_quality_fix_suggestion()
        if self._read_only or self._pending_verification is not None:
            msg = reason
        else:
            hint = f"\nFix: {fix_hint}" if fix_hint else ""
            tools = [name for name in ("apply_features", "execute_code") if not self.tool_restriction(name, "{}")]
            instruction = "Use " + " or ".join(tools) + ". " if tools else ""
            msg = (f"CAD QUALITY GATE: {reason}{hint}\n\n" + instruction
                   + "Create or fix the requested geometry before claiming completion.")
        self._controller.session.add_feedback(msg)
        log_info(f"Quality gate blocked FINISH: {reason[:100]}")
        return self.prepare_llm_call()

    def _get_quality_fix_suggestion(self) -> str:
        """Extract targeted fix suggestion from the last quality summary.

        Maps known QualityIssue codes (e.g., NO_SOLID, MULTI_SOLID) to
        concrete repair instructions from QUALITY_FIX_MAP.

        Matches both the exact code (NO_SOLID) and natural language variants
        (no solid, separate solids, compound shape, invalid shape, etc.)
        that appear in quality report messages.
        """
        summary = (self._last_quality_summary + " " + self._last_quality_issue).strip()
        if not summary:
            return ""

        # Exact code match first (e.g., "NO_SOLID" in quality JSON)
        for code, hint in QUALITY_FIX_MAP.items():
            if code in summary:
                return hint

        # Natural language fallback — match key phrases from quality messages
        summary_lower = summary.lower()
        nl_map = {
            "no solid": "NO_SOLID",
            "separate solid": "MULTI_SOLID",
            "multiple object": "MULTIPLE_OBJECTS",
            "compound shape": "COMPOUND_SHAPE",
            "invalid shape": "INVALID_SHAPE",
            "negative volume": "NEGATIVE_VOLUME",
            "dimension": "DIMENSION_SUSPICIOUS",
            "no active document": "NO_DOCUMENT",
        }
        for phrase, code in nl_map.items():
            if phrase in summary_lower and code in QUALITY_FIX_MAP:
                return QUALITY_FIX_MAP[code]

        return ""

    def _get_error_repair_hint(self, ex: ToolExecution) -> str:
        """Extract a targeted repair hint for a repeated tool execution error.

        Inspired by text-to-cad's classified repair loop. Uses error_hint()
        from code_fixes.py to classify the error and return a specific fix
        instruction. This runs in-process (no FreeCAD import needed) since
        error_hint() only does regex/string matching on the error text.

        Falls back to generic guidance if error_hint() returns nothing useful.
        """
        try:
            from agent.code_fixes import error_hint

            # Build a lightweight exception object from the error text
            # error_hint() matches on exception type name and message string
            err_text = self._strip_tool_status(ex.result)
            code = self._code_from_tool_args(ex.tool_args) or ex.description or ""
            # Try to extract exception type from common error prefixes
            # e.g., "NameError: name 'x' is not defined"
            exc_type = None
            exc_msg = err_text
            for known_type in ("NameError", "AttributeError", "TypeError",
                               "ValueError", "RuntimeError", "KeyError",
                               "IndexError", "ImportError"):
                if err_text.startswith(known_type):
                    exc_type = known_type
                    # Extract message after "TypeName: "
                    if ":" in err_text:
                        exc_msg = err_text.split(":", 1)[1].strip()
                    break

            if exc_type:
                # Create a minimal exception-like object for error_hint()
                class _FakeExc(Exception):
                    def __init__(self):
                        self.__class__.__name__ = exc_type
                        Exception.__init__(self, exc_msg)

                hint_text, _ = error_hint(_FakeExc(), code)
                if hint_text:
                    return f"Repair hint: {hint_text}"
        except Exception:
            pass  # Non-critical — fall back to generic guidance

        # Generic fallback for repeated errors
        return ("Repair hint: Change ONE thing at a time — overlap distance, "
                "boolean order, or construction method. Retry a rolled-back "
                "step from the last successful state.")

    @staticmethod
    def _strip_tool_status(text: str) -> str:
        """Drop a leading ERROR:/FAIL: so the exception type is visible (S8-R4)."""
        stripped = text.lstrip()
        for prefix in ("ERROR:", "FAIL:"):
            if stripped.startswith(prefix):
                return stripped[len(prefix):].lstrip()
        return stripped

    @staticmethod
    def _code_from_tool_args(tool_args: str) -> str:
        """Pull execute_code source out of the tool-call JSON (S8-R4)."""
        try:
            data = json.loads(tool_args, strict=False) if tool_args else {}
        except json.JSONDecodeError:
            return ""
        if isinstance(data, dict):
            code = data.get("code", "")
            return code if isinstance(code, str) else ""
        return ""

    def handle_error(self, error_msg: str) -> LoopAction:
        return self.abort("Stopped by user." if self._stopped else f"API error: {error_msg}")
