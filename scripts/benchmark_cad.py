"""Reproducible synthetic text-to-CAD baseline on FreeCAD's Python interpreter.

Offline by default. --online uses the plugin's installed text client, in a
separate process. Results never include messages, generated source, provider
details or raw errors. No user documents, chat sessions or images are used.
Run with bin/python.exe -I -B -X utf8 scripts/benchmark_cad.py [--suite holdout|profile|pattern|fresh|transfer|spatial|relations] [--online].
"""
from __future__ import annotations

import argparse
from collections import Counter
import contextlib
import hashlib
import io
import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
MAX_CALLS = 5
_TRANSIENT = {"ConnectionError", "TimeoutExpired", "TimeoutError", "URLError", "HTTP_502",
              "HTTP_503", "HTTP_504", "invalid_stream", "interrupted_stream", "incomplete_response"}
HEADLESS_TOOLS = frozenset({"execute_code", "apply_features", "verify_geometry"})
_DIAGNOSTIC_CODES = {
    "stale_repair", "invalid_repair", "disconnected_join", "repair_scope", "invalid_intent", "frozen_intent", "spatial_mismatch",
    "invalid_request", "invalid_plan", "unknown_field", "invalid_value", "missing_parameter",
    "missing_node", "duplicate_node", "cycle", "unused_node", "limit", "stale_plan",
    "missing_plan", "empty_cut", "invalid_solid", "kernel_error", "unsupported_operation",
    "ambiguous_target", "target_mismatch", "invalid_profile", "missing_reference",
    "ambiguous_reference", "invalid_regions", "outside_regions", "comparison_failed",
    "protected_target_mismatch", "protected_change", "unresolved_requirement",
    "unresolved_dimension", "dimension_mismatch", "placement_mismatch",
    "clearance_refilled", "unverified_clearance",
    "measurement_unavailable", "preservation_unknown", "rollback_failed", "unused_parameter", "lost_binding",
}
_OPERATIONS = {"box", "cylinder", "arc_sweep", "add_arch", "extrude", "revolve", "translate", "rotate", "cut", "union", "intersect",
               "linear_pattern", "polar_pattern", "attach"}


def _transport_code(error):
    if type(error) is str and (
        error in _TRANSIENT or error in {"empty_response", "RuntimeError",
                  "ConnectionError", "JSONDecodeError", "CalledProcessError", "ValueError"}
        or (len(error) == 8 and error.startswith("HTTP_") and error[5:].isascii() and error[5:].isdigit())
    ):
        return error
    return "transport_error"


def _diagnostic(result):
    """Only fixed category names may cross the reporting boundary."""
    data = getattr(result, "diagnostic", None)
    if type(data) is not dict:
        return None
    code, op = data.get("code"), data.get("operation")
    if type(code) is not str or code not in _DIAGNOSTIC_CODES:
        return None
    return {"code": code, "operation": op if type(op) is str and op in _OPERATIONS else ""}


def _fault_slot(result):
    """Keep schema field names only. Never log parameter names or raw model messages."""
    import re
    keys = {"size", "origin", "offset", "height", "radius", "axis", "direction", "anchor",
            "start", "via", "end", "step", "angle", "count", "profile", "distance", "left", "right",
            "side", "span",
            "input", "terms", "reference", "output", "plan", "params", "repair", "assumptions",
            "solids", "checks", "id", "op", "nodes", "intent", "edits", "base", "plane"}
    info = getattr(result, "diagnostic", {})
    if not isinstance(info, dict) or not isinstance(info.get("path"), str):
        return ""
    path = info["path"]
    node = info.get("node")
    if node and isinstance(node, str) and path.startswith(node + "."):
        path = path[len(node)+1:]
    if path.startswith("intent."):
        path = path[len("intent."):]
    field = re.split(r"[.\[]", path)[0]
    return field if field in keys else ""


def _published_links(doc):
    """Count features on the final saved graph only, independently of proposal counts."""
    from agent.feature_model import editor_state
    from core.feature_plan import compile_plan
    try:
        state = editor_state(doc)
        if not state:
            return {}
        nodes = compile_plan(state["plan"])
        return dict(
            dimension_links=sum(len(n.get("dimensions", {})) for n in nodes),
            align_mate=sum(n.get("align") == "mate" for n in nodes),
            align_coaxial=sum(n.get("align") == "coaxial" for n in nodes),
            paired_selectors=sum("source" in n for n in nodes if n["op"] == "attach"),
            protected_cuts=sum(n.get("keep_clear") is True for n in nodes),
        )
    except Exception:
        return {}  # Unavailable evidence is omitted, never inferred from a request.


def _graph_observation(raw, result):
    """Record the envelope and dependency counts, never argument strings, ids or coordinates."""
    from core.feature_request import decode_request
    from core.feature_plan import FeatureError

    try:
        args, form = decode_request(raw)
    except FeatureError as exc:
        return {"form": exc.diagnostic.get("request_form", "invalid")}
    entry = {"form": form}
    if slot := _fault_slot(result):
        entry["fault_slot"] = slot
    if form == "repair":
        patch = args["repair"]
        if isinstance(patch.get("values"), dict):
            entry["numbered"] = len(patch["values"])
        if isinstance(patch.get("edits"), list):
            entry["edits"] = len(patch["edits"])
        if isinstance(patch.get("params"), dict):
            entry["parameters"] = len(patch["params"])
    diagnostic = getattr(result, "diagnostic", None)
    if type(diagnostic) is dict and diagnostic.get("stage") == "preflight":
        entry["preflight_rejection"] = True
    # Counts are sufficient to audit diagnostic batching. Never export
    # proposed coordinates, node names, or individual reference readings.
    if type(diagnostic) is dict:
        issue = diagnostic.get("repair_issue")
        if type(issue) is str and issue in {"format", "fields", "unchanged", "count", "path"}:
            entry["repair_issue"] = issue
        walls = diagnostic.get("wall_failures")
        for wall in walls[:12] if type(walls) is list else ():
            if (type(wall) is dict and type(wall.get("rear")) is bool and type(wall.get("blocked")) is bool
                    and type(wall.get("lateral")) is int and 0 <= wall["lateral"] <= 4):
                entry.setdefault("walls", []).append({k: wall[k] for k in ("rear", "lateral", "blocked")})
        sources = diagnostic.get("wall_sources")
        if type(sources) is list and 0 < len(sources) <= 3 and all(
                type(v) is str and v in ("upstream", "last") for v in sources):
            entry["wall_sources"] = sources
        scope = diagnostic.get("scope_issue")
        if type(scope) is str and scope in {"structure", "keys", "shared", "outside", "dependent", "unchanged"}:
            entry["scope_issue"] = scope
        for key in ("preview_failures", "reference_conflicts", "anchor_conflicts"):
            details = diagnostic.get(key)
            if type(details) is list and 0 < len(details) <= 13:
                entry[key] = len(details)
    issue = diagnostic.get("intent_issue") if type(diagnostic) is dict else None
    if type(issue) is str and issue in {
            "format", "number", "vector", "kind", "fields", "node", "axis", "bounds", "overlap", "outside",
            "count", "gap", "duplicate", "missing_relation", "reference_conflict", "witness", "predicted_open",
            "route_conflict"}:
        entry["intent_issue"] = issue
    if getattr(result, "repair_base", ""):
        entry["repair_available"] = True
    plan = args.get("plan")
    if isinstance(plan, dict):
        nodes, params = plan.get("nodes"), plan.get("params", {})
        if isinstance(nodes, list):
            entry["nodes"] = len(nodes)
            if "walls" in entry:
                entry["operations"] = dict(Counter(n["op"] for n in nodes if type(n) is dict
                                                    and type(n.get("op")) is str and n["op"] in _OPERATIONS))
            from core.feature_plan import compile_plan
            try:
                links = sum(len(n.get("dimensions", {})) for n in compile_plan(plan))
                if links:
                    entry["source_dimensions"] = links
            except (ValueError, TypeError, ArithmeticError, RecursionError):
                pass  # Keep the original rejection. Malformed tokens are not validated links.
        if isinstance(params, dict):
            entry["parameters"] = len(params)
    issues = getattr(result, "reference_issues", [])
    invalid = getattr(result, "invalid_inputs", [])
    categories = {"string", "formula_string", "invalid_terms", "non_numeric", "invalid_dimension"}
    counts = Counter(i["issue"] for i in invalid if type(i) is dict and type(i.get("issue")) is str
                     and i["issue"] in categories)
    if counts:
        entry["invalid_input_counts"] = dict(counts)
    if issues:
        entry["reference_errors"] = dict(Counter(
            issue["code"] for issue in issues if issue.get("code") in _DIAGNOSTIC_CODES))
    return entry


def _rejection(result):
    """Record a bounded diagnosis without persisting source or tool response text."""
    diagnostic = _diagnostic(result)
    if diagnostic:
        return diagnostic["code"]
    for phrase, category in (
        ("FAIL: Protected", "protected_edit"), ("Target or geometry changed", "stale_target"),
        ("differs from the saved plan", "stale_plan"), ("No saved feature plan", "missing_plan"),
        ("removed no material", "empty_cut"), ("produced no valid solid", "invalid_solid"),
        ("Unknown parameter", "parameter_reference"), ("Unknown changed", "parameter_reference"),
        ("unknown node", "node_reference"), ("Dependency cycle", "cycle"),
        ("Feature plan rejected", "invalid_plan"), ("CAD quality check", "quality_gate"),
    ):
        if phrase in result:
            return category
    return "other"


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:16]


def _source_id(root, files):
    version = hashlib.sha256()
    for filename in files:
        version.update(filename.encode())
        version.update((root / filename).read_bytes().replace(b"\r\n", b"\n"))
    return version.hexdigest()[:16]


def select_cases(cases, case_id):
    """Run one declared case with all its dependent turns, never custom model text."""
    if case_id is None:
        return cases
    subset = tuple(c for c in cases if c["id"] == case_id)
    if len(subset) != 1:
        raise ValueError("Select an existing synthetic case in this suite.")
    return subset


def _suite_info(suite, cases):
    """The online benchmark depends on prompts and independent scoring targets."""
    tasks = [{"id": case["id"], "turns": [
        {"prompt": t["prompt"], "expected": t["expected"]} for t in case["turns"]
    ]} for case in cases]
    return {
        "suite": suite, "cases_id": _digest(tasks), "cases_id_version": 2,
        "controls_id": _digest(cases),
        "expected_turns": sum(len(c["turns"]) for c in cases),
        "expected_preserve_edits": sum(len(c["turns"]) - 1 for c in cases),
    }


def _outcome(row):
    """Separate absence of a measurement from an evaluated geometric mismatch."""
    if row.get("skipped"):
        return "skipped"
    if row.get("final_match") is True:
        return "matched"
    if row.get("final_match") is False:
        return "mismatch" if row.get("final_scorable", True) else "unmeasurable"
    if row.get("transport_error"):
        return "transport_error"
    for event in reversed(row.get("events", [])):
        if event in ("unsupported", "rejected", "execution_error", "blocked"):
            return event
    return "no_edit"


def _summary(report):
    """Counts keep all denominators visible, including skipped dependent turns."""
    rows = report["rows"]
    started = [r for r in rows if not r.get("skipped")]
    scheduled = report["expected_turns"]
    edits = [r for r in started if r["turn"] > 1]
    failures = Counter(_outcome(r) for r in rows)
    failures.pop("matched", None)
    if scheduled > len(rows):
        failures["not_run"] = scheduled - len(rows)

    def measured(group):
        return {
            "started": len(group),
            "scorable": sum(r.get("final_scorable", r.get("final_match") is not None) for r in group),
            "matched": sum(r.get("final_match") is True for r in group),
        }

    tokens = [r["tokens"] for r in started if r.get("tokens") is not None]
    return {
        "scheduled": scheduled,
        "first_attempt": {
            "attempted": sum(bool(r.get("attempts")) for r in started),
            "scorable": sum(r.get("first_scorable", False) for r in started),
            "matched": sum(r.get("first_match") is True for r in started),
            "outcomes": dict(Counter(r.get("first_outcome", "no_edit") for r in started)),
        },
        "final": measured(started),
        "preserve_edits": {"scheduled": report["expected_preserve_edits"], **measured(edits)},
        "agent_successes": sum(bool(r.get("agent_success")) for r in started),
        "measured_completions": sum("measured_finish" in r["events"] for r in started),
        "assumption_summaries": sum("plan_review_finish" in r["events"] for r in started),
        "local_edits": sum("local_edit" in r["events"] for r in started),
        "local_creations": sum("local_creation" in r["events"] for r in started),
        "additional_attempts": sum(max(0, r.get("attempts", 0) - 1) for r in started),
        "requests_after_last_commit": sum(r.get("requests_after_last_commit") or 0 for r in started),
        "stops": dict(Counter(r.get("stop_reason", "unreported") for r in started)),
        "transport_failures": sum(len(r.get("transport_failures", [])) for r in started),
        "transport_retries": sum(r.get("transport_retries", 0) for r in started),
        "coverage": dict(Counter(
            ("covered" if r["coverage"]["complete"] else "partial") if "coverage" in r else "not_assessed"
            for r in started
        )),
        "stalled_turns": sum("verification_stalled" in r["events"] for r in started),
        "review_failures_on_matches": sum(
            r.get("final_match") is True and "fail" in r.get("statuses", []) for r in started
        ),
        "unconfirmed_matches": sum(
            r.get("final_match") is True and "unknown" in r.get("statuses", []) for r in started
        ),
        "failures": dict(failures),
        "rejections": dict(Counter(k for r in started for k in r.get("rejections", []))),
        "budget": {
            "call_limit": scheduled * report["max_calls_per_turn"],
            "calls": sum(r["calls"] for r in started),
            "exhausted_turns": sum("budget" in r["events"] for r in started),
            "transport_errors": sum("transport_error" in r for r in started),
            "usage_reported_calls": sum(r.get("usage_reported_calls", 0) for r in started),
            "reported_tokens": sum(tokens) if tokens else None,
            "seconds": round(sum(r.get("seconds", 0) for r in started), 2),
        },
    }


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _provider():
    """Use the installed client's existing authentication only at its configured HTTPS service."""
    try:
        payload = json.loads(sys.stdin.buffer.read())
        sys.path.insert(0, str(ROOT))
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            logging.disable(logging.CRITICAL)
            from core.llm_client import call_llm_streaming

            opener = urllib.request.build_opener(_NoRedirect())
            sent = False

            def secure(request, timeout):
                nonlocal sent
                if request.type != "https":
                    raise ValueError("HTTPS required")
                if sent:
                    raise RuntimeError("Request limit reached")
                sent = True
                return opener.open(request, timeout=timeout)

            urllib.request.urlopen = secure
            fragments = []
            calls = {}
            finish = None
            tokens = None
            counts = {}
            for chunk in call_llm_streaming(payload["messages"], tools=payload.get("tools")):
                usage = chunk.get("usage") or {}
                for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
                    if type(usage.get(key)) is int and usage[key] >= 0:
                        counts[key] = usage[key]
                tokens = counts.get("total_tokens")
                if not chunk.get("choices"):
                    continue
                choice = chunk["choices"][0]
                delta = choice.get("delta") or {}
                finish = choice.get("finish_reason") or finish
                fragments.append(delta.get("content") or "")
                for call in delta.get("tool_calls") or []:
                    item = calls.setdefault(call.get("index", 0), {
                        "id": "", "type": "function", "function": {"name": "", "arguments": ""},
                    })
                    item["id"] = call.get("id") or item["id"]
                    for k in ("name", "arguments"):
                        item["function"][k] += (call.get("function") or {}).get(k) or ""
            if not finish or (not calls and not any(fragments)):
                return {"error": "incomplete_response" if not finish else "empty_response",
                        "usage": counts, "tokens": tokens}
            message = {"content": "".join(fragments)}
            if calls:
                message["tool_calls"] = [calls[i] for i in sorted(calls)]
            return {"choices": [{"message": message, "finish_reason": finish}], "tokens": tokens,
                    "usage": counts}
    except urllib.error.HTTPError as exc:
        return {"error": f"HTTP_{exc.code}"}
    except ConnectionError as exc:
        # Distinguish stream parser failures without returning the response.
        label = {"Invalid data in model response stream.": "invalid_stream",
                 "Response stream ended before completion.": "interrupted_stream"}.get(str(exc))
        return {"error": label or "ConnectionError"}
    except Exception as exc:
        return {"error": type(exc).__name__}


def _request(action):
    """Exchange only the synthetic session over anonymous pipes."""
    try:
        response = subprocess.run(
            [sys.executable, "-I", "-B", "-X", "utf8", str(Path(__file__).resolve()), "--provider"],
            input=json.dumps({"messages": action.messages, "tools": action.tools}).encode(),
            # Allow the installed client's default 180 s stream deadline and
            # child startup/teardown. A guard shorter than that cut off live calls.
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=195, check=True,
        )
        return json.loads(response.stdout)
    except Exception as exc:
        return {"error": type(exc).__name__}


def _fixture(action, turn, attempt):
    message = {"content": "Done"}
    reason = "stop"
    if action.extracting:
        message["content"] = json.dumps(turn.get("proposal", []), ensure_ascii=False)
    elif not attempt:
        reason = "tool_calls"
        fixture = turn["fixture"]
        structured = isinstance(fixture, dict)
        message = {"content": "", "tool_calls": [{
            "id": "local", "type": "function", "function": {
                "name": "apply_features" if structured else "execute_code",
                "arguments": json.dumps(fixture if structured else {"code": fixture}),
            },
        }]}
    return {"choices": [{"message": message, "finish_reason": reason}]}


def _response_kind(data, extracting):
    """Coarse event only. Never archive assistant text, arguments or identifiers."""
    if "error" in data:
        return "transport_error"
    choices = data.get("choices") or []
    if not choices:
        return "invalid"
    choice = choices[0]
    if choice.get("finish_reason") not in ("stop", "tool_calls"):
        return "incomplete"
    if extracting:
        return "extraction"
    calls = (choice.get("message") or {}).get("tool_calls") or []
    if not calls:
        return "text"
    names = {(c.get("function") or {}).get("name") for c in calls}
    if names <= {"verify_geometry"}:
        return "verification"
    if names & {"execute_code", "apply_features"}:
        return "modeling"
    return "other_tool"


def _stop_reason(action):
    if action.success:
        if getattr(action, "planned_count", 0):
            return "assumptions_pending"
        return "measured" if action.verified_count else "assistant"
    if action.summary in ("design_unknown", "design_fail", "design_stalled", "design_restored",
                          "design_restore_failed", "design_conflict", "context_limit", "intent_limit", "preflight_limit",
                          "section_scope", "section_anchor", "section_satisfied", "section_driver"):
        return action.summary
    return "incomplete"


def _archive_shape(row, shape, folder, ordinal, stage):
    """Optional private local evidence, separate from all model requests."""
    if folder is None:
        return
    try:
        raw = shape.exportBrepToString().encode("utf8")
        with (folder / f"{ordinal:03d}-{stage}.brep").open("xb") as stream:
            stream.write(raw)
        row.setdefault("geometry_sha256", {})[stage] = hashlib.sha256(raw).hexdigest()
    except Exception:
        row.setdefault("archive_errors", []).append(stage)


def _run_turn(turn, session, variables, doc, online, geometry_dir=None, ordinal=1, interrupted=None,
              *, score=None):
    from agent import tools
    from agent.controller import AgentController
    from agent.document_edit import reviewing
    from agent.loop import AgentLoop, LoopActionKind, ToolExecution
    from agent.verification import _output
    from core.doc_analyzer import analyze_document
    from benchmark_subset import replay, Unsupported
    from cad_benchmark_cases import assess

    def measure(stage):
        try:
            _, shape = _output(doc, "")
            _archive_shape(row, shape, geometry_dir, ordinal, stage)
            return (score or assess)(shape, turn["expected"])
        except Exception:
            return ["no_unique_valid_shape"]

    row = {"calls": 0, "requests": [], "attempts": 0, "commits": 0, "first_match": None,
           "first_scorable": False, "final_scorable": False, "usage_reported_calls": 0,
           "final_match": None, "agent_success": False, "tokens": None, "events": []}
    started = time.monotonic()
    elapsed = 0
    retry = False
    if interrupted:
        # Resume only an unanswered opening request. No old model messages,
        # tool results, documents or paths enter the live session.
        row.update(calls=1, requests=interrupted["requests"].copy(),
                   transport_failures=[interrupted["transport_error"]],
                   usage_reported_calls=interrupted["usage_reported_calls"], tokens=interrupted["tokens"])
        elapsed = interrupted["seconds"]
        retry = True
    last_commit = None
    loop = AgentLoop(AgentController(session), analyze_document(doc), session.last_mode,
                     available_tools=HEADLESS_TOOLS)
    action = loop.start(turn["prompt"])
    if loop.local_creation:
        row["events"].append("local_creation")
    elif loop.local_edit:
        row["events"].append("local_edit")
    while True:
        if action.kind == LoopActionKind.FINISH:
            row["agent_success"] = bool(action.success)
            row["stop_reason"] = _stop_reason(action)
            if action.success and getattr(action, "planned_count", 0):
                row["events"].append("plan_review_finish")
                session.add_assistant_message({"content": action.summary})
            elif action.success and action.verified_count:
                row["events"].append("measured_finish")
                session.add_assistant_message({"content": action.summary})
            elif not action.success and action.summary == "design_stalled":
                row["events"].append("verification_stalled")
            break
        if action.kind == LoopActionKind.CALL_LLM:
            if row["calls"] >= MAX_CALLS:
                row["events"].append("budget")
                row["stop_reason"] = "budget"
                # Record the last review's gaps even though the evaluator
                # stopped the turn. This must never mark a completion or
                # consume another request.
                loop.abort("budget")
                break
            row["calls"] += 1
            if retry:
                row["transport_retries"] = row.get("transport_retries", 0) + 1
            sent_at = time.monotonic()
            data = _request(action) if online else _fixture(action, turn, row["attempts"])
            row["requests"].append({
                "seconds": round(time.monotonic() - sent_at, 3),
                "response": _response_kind(data, action.extracting),
                "retry": retry,
                "stage": "extraction" if action.extracting else "agent",
                "input_estimate": action.token_used, "trimmed": action.token_trimmed,
                "layers": loop.budget.last_layers,
                "tool_count": len(action.tools or ()), "history_compacted": action.history_compacted,
                **{key: value for key, value in (data.get("usage") or {}).items()
                   if key in ("prompt_tokens", "completion_tokens", "total_tokens")
                   and type(value) is int and value >= 0},
            })
            if type(data.get("tokens")) is int and data["tokens"] >= 0:
                row["usage_reported_calls"] += 1
                row["tokens"] = (row["tokens"] or 0) + data["tokens"]
            if "error" in data:
                error = _transport_code(data["error"])
                row.setdefault("transport_failures", []).append(error)
                if online and not retry and error in _TRANSIENT and row["calls"] < MAX_CALLS:
                    retry = True
                    continue
                row["transport_error"] = error
                row["stop_reason"] = "transport_error"
                loop.abort("transport_error")
                break
            retry = False
            if action.extracting:
                row["events"].append("extract")
            action = loop.handle_stream_done(data, False)
            continue
        executions = []
        for call in action.tool_calls[:8]:
            fn = call["function"]
            name, args = fn["name"], fn["arguments"]
            result = loop.tool_restriction(name, args)
            event = "blocked"
            if name not in HEADLESS_TOOLS:
                event = "unavailable"
            if not result and name == "verify_geometry":
                result = tools.dispatch_tool(name, args)
                event = "verification"
            elif not result and name in ("execute_code", "apply_features"):
                row["attempts"] += 1
                row.setdefault("first_tool", name)
                try:
                    if name == "execute_code":
                        # Never exec provider source. Interpret a finite subset, then publish
                        # via the real transaction, quality gate, and live review binding.
                        from core.feature_request import load_unique
                        envelope = load_unique(args)
                        shape, updated = replay(envelope["code"], variables)
                        if shape is None:
                            raise Unsupported("no publishable shape")
                        tools._EXEC_NAMESPACE["_benchmark_output"] = shape
                        trusted = {"code": "cq_show(_benchmark_output, 'Benchmark')"}
                        if "intent" in envelope:
                            trusted["intent"] = envelope["intent"]
                        payload = json.dumps(trusted)
                    else:
                        envelope = json.loads(args)
                        row["events"].append("changes" if "changes" in envelope else
                                             "repair" if "repair" in envelope else "plan")
                        updated = {}
                        payload = args
                    with reviewing(loop.review, loop.drafts, loop.intent):
                        result = tools.dispatch_tool(name, payload)
                    if name == "apply_features":
                        row.setdefault("graph_requests", []).append(_graph_observation(args, result))
                    event = "rejected"
                    if getattr(result, "edited", False):
                        row["commits"] += 1
                        last_commit = row["calls"]
                        variables.clear()
                        variables.update(updated)
                        event = "committed"
                        if score is not None:
                            issues = measure("published-" + str(row["commits"]))
                            row.setdefault("commit_differences", []).append(issues)
                        if row["attempts"] == 1:
                            first_issues = measure("first")
                            row["first_differences"] = first_issues
                            row["first_match"] = not first_issues
                            row["first_scorable"] = first_issues != ["no_unique_valid_shape"]
                    elif row["attempts"] == 1:
                        row["first_match"] = False
                    if event == "rejected":
                        row.setdefault("rejections", []).append(_rejection(result))
                        diagnostic = _diagnostic(result)
                        if diagnostic:
                            row.setdefault("diagnostics", []).append(diagnostic)
                except Unsupported:
                    event = "unsupported"
                    result = "ERROR: Restricted evaluator. Use direct cq.Workplane calls and cq_show."
                except Exception as exc:
                    event = "execution_error"
                    if row["attempts"] == 1:
                        row["first_match"] = False
                    result = f"ERROR: {type(exc).__name__} in restricted geometry evaluation."
                finally:
                    tools._EXEC_NAMESPACE.pop("_benchmark_output", None)
                if row["attempts"] == 1:
                    row["first_outcome"] = event
                    if event == "committed":
                        row["first_outcome"] = "matched" if row["first_match"] else "mismatch"
                        if not row["first_scorable"]:
                            row["first_outcome"] = "unmeasurable"
            elif not result:
                event = "unavailable"
                result = "ERROR: This headless benchmark offers modeling and verify_geometry only."
            row["events"].append(event)
            executions.append(ToolExecution(name, args, call.get("id", ""), "", result,
                                            result.startswith(("ERROR", "FAIL"))))
        loop.update_document_context(analyze_document(doc))
        action = loop.handle_tool_results(executions)
    row["additional_attempts"] = max(0, row["attempts"] - 1)
    row["requests_after_last_commit"] = row["calls"] - last_commit if last_commit is not None else None
    if row["commits"]:
        issues = measure("final")
        row["final_match"] = not issues
        row["differences"] = issues
        row["final_scorable"] = issues != ["no_unique_valid_shape"]
        if row["final_scorable"]:
            _, final = _output(doc, "")
            bounds = final.optimalBoundingBox(False, False)
            row["bounds_mm"] = [round(getattr(bounds, k), 6)
                                for k in ("XMin", "YMin", "ZMin", "XMax", "YMax", "ZMax")]
            row["volume_mm3"] = round(final.Volume, 6)
            if links := _published_links(doc):
                row["published_links"] = links
    report = loop.design_report
    if report:
        gaps = report.get("gaps")
        if gaps:
            row["gaps"] = {k: gaps[k] for k in ("reasons", "retryable", "repairable")}
        coverage = report.get("coverage")
        if coverage:
            row["coverage"] = {"complete": coverage["complete"], "reasons": coverage["reasons"],
                               "uncovered_count": len(coverage.get("uncovered", [])),
                               "unconfirmed_count": len(coverage.get("unconfirmed", []))}
        row["statuses"] = [s["status"] if s["status"] in ("pass", "fail", "unknown") else "unknown"
                           for s in report["rows"]]
        known = {"extent", "min", "max", "center", "volume", "solid_count", "outer_diameter",
                 "bore_group", "end_centers", "face_span", "material", "preserve", "relation", "cut_section"}
        row["review_issues"] = dict(Counter(
            status + ":" + (s["kind"] if s.get("kind") in known else "unknown")
            for status, s in zip(row["statuses"], report["rows"]) if status != "pass"
        ))
    if loop.intent:
        intent = loop.intent
        row["spatial"] = {
            "stage": intent.stage, "frozen": bool(intent.brief), "rejected": intent.failures,
            "preflight_rejected": intent.preflight_failures,
            "reference_points": intent.using_reference,
            "assumptions": len(intent.brief.data["assumptions"]) if intent.brief else 0,
            "automatic_points": len(intent.brief.witnesses) if intent.brief else 0,
            "corrections": len(intent.adjustments),
            "backed": sum(r["spec"].get("backed") is True for r in intent.readings),
            "protected_instances": len(intent.clearances),
            "readings": [{"kind": r["spec"]["kind"], "status": r["status"]} for r in intent.readings],
            "failure_modes": dict(Counter(why for why in intent.reasons)),
        }
    if score is not None and loop.review:
        row["section_trial"] = bool(getattr(loop.review, "section_trial_used", False))
    row["outcome"] = _outcome(row)
    row["seconds"] = round(time.monotonic() - started + elapsed, 2)
    return row


def _resume(previous, report, cases, folder):
    """Keep finished cases intact. Never replay prior edits to reconstruct a live document."""
    fields = ("report_version", "suite", "cases_id", "controls_id", "freecad", "backend_id",
              "instructions_id", "max_calls_per_turn", "expected_turns")
    order = [(case["id"], i+1) for case in cases for i in range(len(case["turns"]))]
    rows = previous["rows"]
    if (report["mode"] != "online" or previous["mode"] != "online"
            or any(previous.get(k) != report[k] for k in fields)
            or not rows or [(r["id"], r["turn"]) for r in rows] != order[:len(rows)]):
        raise ValueError("Incompatible online run")
    last = rows[-1]
    if (last["turn"] != 1 or last["calls"] != 1 or last["attempts"] or last["commits"]
            or last.get("transport_error") not in _TRANSIENT or len(last["requests"]) != 1
            or last["requests"][0].get("response") != "transport_error"
            or any("transport_error" in r for r in rows[:-1])):
        raise ValueError("Resume requires an interrupted first request on a new document")
    if folder:
        for ordinal, row in enumerate(rows[:-1], 1):
            for stage in ("first", "final"):
                digest = row.get("geometry_sha256", {}).get(stage)
                if digest and hashlib.sha256((folder / f"{ordinal:03d}-{stage}.brep").read_bytes()).hexdigest() != digest:
                    raise ValueError("Mismatched geometry archive")
    report["rows"].extend(rows[:-1])
    if previous.get("execution_id"):
        report["execution_id"] = previous["execution_id"]
    report["resumed_calls"] = sum(r.get("calls", 0) for r in rows)
    report["resumed_evaluator_id"] = previous["evaluator_id"]
    return last


def _skip_dependent(rows, case_id, turn):
    """An unavailable base also invalidates every later dependent edit."""
    if turn == 1 or rows[-1].get("final_match") is True:
        return False
    rows.append({"id": case_id, "turn": turn, "skipped": "no_valid_base", "outcome": "skipped"})
    return True


def run(temp, online, suite="baseline", geometry_dir=None, previous=None, case_id=None):
    for key in ("FREECAD_USER_HOME", "FREECAD_USER_DATA", "FREECAD_USER_TEMP", "CADAGENT_DATA_DIR"):
        os.environ[key] = str(temp)
    for name in ("agent", "core"):
        package = temp / "src" / name
        package.mkdir(parents=True)
        for src in (ROOT / name).glob("*.py"):
            shutil.copyfile(src, package / src.name)
    # FreeCAD prepends installed Mod paths. Pin both package roots first.
    sys.path.insert(0, str(temp / "src"))
    import agent
    from core import coordinates
    if not all(Path(m.__file__).resolve().is_relative_to(temp.resolve()) for m in (agent, coordinates)):
        raise RuntimeError("Unexpected source package")
    import FreeCAD
    sys.path.insert(0, str(ROOT / "scripts"))
    from core.session import ChatSession
    from core import logger
    from cad_benchmark_cases import (
        CASES, HOLDOUT_CASES, PROFILE_CASES, PATTERN_CASES, FRESH_CASES, TRANSFER_CASES, SPATIAL_CASES, RELATION_CASES,
    )
    from core.design_intent import CHECK_GUIDE, CONCEPT_GUIDE, GUIDE, POINT_GUIDE, RELATION_GUIDE
    logger.log_info = logger.log_error = logger.log_warning = logger.log_quiet = lambda *_a, **_kw: None
    from agent import tools
    from agent.prompts import system_prompt
    from agent.request_context import wire_tools
    if FreeCAD.GuiUp or FreeCAD.listDocuments():
        raise RuntimeError("Use a fresh interpreter")
    if not Path(tools.__file__).resolve().is_relative_to(temp.resolve()):
        raise RuntimeError("Unexpected tools package")
    if not Path(logger.__file__).resolve().is_relative_to(temp.resolve()):
        raise RuntimeError("Unexpected logger package")
    # Fingerprint only static instructions and synthetic inputs.
    modes = [dict(creating=new, repair=repair) for new in (False, True) for repair in (False, True)]
    modes.append(dict(bounded=True))
    modes.extend((dict(creating=True, repair=True, scoped=True), dict(creating=True, repair=True, intent=True, brief_only=True)))
    source = json.dumps({
        "intent": [GUIDE, CHECK_GUIDE, POINT_GUIDE, RELATION_GUIDE, CONCEPT_GUIDE,
                   wire_tools(HEADLESS_TOOLS, creating=True, intent=True, automatic=True, anchored=True),
                   wire_tools(HEADLESS_TOOLS, creating=True, intent=True, anchored=True),
                   wire_tools(HEADLESS_TOOLS, creating=True, intent=True, automatic=True),
                   wire_tools(HEADLESS_TOOLS, creating=True, intent=True),
                   wire_tools({"apply_features"}, creating=True, repair=True, scoped=True),
                   wire_tools({"apply_features"}, creating=True, repair=True, intent=True, brief_only=True)],
        "messages": [system_prompt(react, HEADLESS_TOOLS, compact=True, python_help=help_needed,
                                   **{k: v for k, v in mode.items() if k != "intent"})
                     for react in (False, True) for help_needed in (False, True) for mode in modes],
        "schemas": [wire_tools(HEADLESS_TOOLS, detailed=detail, repair_op=op, **mode)
                    for detail in (False, True) for mode in modes
                    for op in (["", *sorted(_OPERATIONS)] if mode.get("repair") and detail else [""])],
    }, sort_keys=True)
    cases = {"baseline": CASES, "holdout": HOLDOUT_CASES, "profile": PROFILE_CASES,
             "pattern": PATTERN_CASES, "fresh": FRESH_CASES, "transfer": TRANSFER_CASES,
             "spatial": SPATIAL_CASES, "relations": RELATION_CASES}[suite]
    cases = select_cases(cases, case_id)
    evaluator = _source_id(ROOT / "scripts", (
        "benchmark_cad.py", "benchmark_subset.py", "cad_benchmark_cases.py",
    ))
    backend = _source_id(temp / "src", (
        "agent/loop.py", "agent/completion.py", "agent/tools.py", "agent/cq.py", "agent/feature_model.py",
        "agent/semantic_edit.py", "agent/bore_drivers.py", "core/feature_bindings.py",
        "agent/projection_edit.py", "core/projection_edit.py",
        "agent/contract_plan.py", "core/operation_contract.py", "agent/termination.py", "core/termination.py",
        "agent/wall_trace.py",
        "core/feature_request.py", "core/plan_diagnostics.py", "core/plan_preflight.py",
        "core/feature_repair.py", "agent/feature_drafts.py", "agent/document_edit.py",
        "core/assembly_plan.py", "agent/assembly.py", "agent/assembly_constraints.py",
        "core/native_plan.py", "agent/native_features.py", "core/snapshot.py",
        "agent/request_context.py", "agent/request_scope.py", "agent/references.py", "agent/local_actions.py",
        "core/requirement_coverage.py", "core/context_history.py",
        "agent/design_review.py", "agent/design_state.py", "agent/verification.py",
        "agent/intent_review.py", "agent/spatial_repair.py", "agent/cut_review.py", "core/design_intent.py",
        "core/spatial_checks.py", "core/spatial_relations.py", "core/spatial_repair.py", "core/witness_regions.py",
        "core/feature_dimensions.py", "core/reference_points.py",
        "core/coordinates.py", "core/arc_sweep.py", "core/arch_feature.py", "core/feature_plan.py",
        "core/design_requirements.py",
        "core/design_action.py", "core/concept_checks.py",
        "core/planar_profile.py", "core/bore_edit.py", "core/face_span.py",
        "core/region_dimensions.py", "core/profile_dimensions.py", "core/pattern_dimensions.py",
        "core/material_requirements.py", "core/material_checks.py",
        "core/explicit_dimensions.py", "core/design_checks.py", "core/design_preservation.py",
        "core/geometry_checks.py", "core/geometry_analyzer.py", "core/token_budget.py",
        "core/local_changes.py", "agent/feature_references.py", "agent/placement.py", "core/edit_scope.py",
    ))
    report = {"mode": "online" if online else "scripted", "freecad": FreeCAD.Version()[:3],
              "report_version": 3, "evaluator_id": evaluator, "backend_id": backend,
              "execution_id": uuid.uuid4().hex,
              "python": list(sys.version_info[:3]), **_suite_info(suite, cases),
              "instructions_id": hashlib.sha256(source.encode()).hexdigest()[:16],
              "max_calls_per_turn": MAX_CALLS,
              "rows": []}
    if case_id is not None:
        report["selected_case"] = case_id
    interrupted = _resume(previous, report, cases, geometry_dir) if previous is not None else None
    for case in cases:
        if interrupted and case["id"] != interrupted["id"]:
            continue
        tools.clear_persistent_vars()
        tools.set_param_store({})
        tools.set_code_history([])
        session, variables = ChatSession(), {}
        doc = FreeCAD.newDocument("Synthetic")
        try:
            for index, turn in enumerate(case["turns"]):
                if _skip_dependent(report["rows"], case["id"], index + 1):
                    continue
                row = _run_turn(turn, session, variables, doc, online, geometry_dir, len(report["rows"]) + 1,
                                interrupted)
                interrupted = None
                row.update(id=case["id"], turn=index + 1)
                report["rows"].append(row)
                print(json.dumps(row, ensure_ascii=False), flush=True)
                if row.get("transport_error"):
                    report["summary"] = _summary(report)
                    return report
        finally:
            FreeCAD.closeDocument(doc.Name)
    report["summary"] = _summary(report)
    return report


def main():
    if not sys.flags.isolated:
        raise SystemExit("Run with FreeCAD's python.exe -I -B -X utf8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--online", action="store_true")
    parser.add_argument("--case", dest="case_id", help="Run just one case id within the selected suite.")
    parser.add_argument("--suite", choices=("baseline", "holdout", "profile", "pattern", "fresh", "transfer", "spatial", "relations"),
                        default="baseline",
                        help="Select one independent suite. Defaults to the original four tasks.")
    parser.add_argument("--provider", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--geometry-dir", type=Path, help="New folder for synthetic first/final BREP evidence.")
    parser.add_argument("--resume-from", type=Path, help="Resume an interrupted opening call, counting its budget.")
    args = parser.parse_args()
    if args.provider:
        print(json.dumps(_provider()))
        return
    if args.output and (args.output.exists() or not args.output.parent.is_dir()):
        parser.error("Choose a new output file in an existing directory.")
    if "FreeCAD" in sys.modules:
        raise SystemExit("Use a fresh interpreter")
    previous = None
    if args.resume_from:
        if not args.online or not args.output or not args.geometry_dir or not args.geometry_dir.is_dir():
            parser.error("Use --online, the original --geometry-dir and a new --output.")
        previous = json.loads(args.resume_from.read_text(encoding="utf8"))
    elif args.geometry_dir:
        if not args.output or args.geometry_dir.exists() or not args.geometry_dir.parent.is_dir():
            parser.error("Use --output and a new geometry directory in an existing folder.")
        args.geometry_dir.mkdir()
    with tempfile.TemporaryDirectory(prefix="cadagent_benchmark_", ignore_cleanup_errors=True) as folder:
        report = run(Path(folder), args.online, args.suite, args.geometry_dir, previous, args.case_id)
        logging.shutdown()
    print(json.dumps({"suite": args.suite, "summary": report["summary"]}, ensure_ascii=False))
    if args.output:
        with args.output.open("x", encoding="utf8") as f:
            json.dump(report, f, indent=2, ensure_ascii=False)
            f.write("\n")
    if any("transport_error" in r for r in report["rows"]):
        raise SystemExit(2)
    if not args.online and any(r.get("final_match") is not True for r in report["rows"]):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
