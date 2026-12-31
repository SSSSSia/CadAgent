"""Per-request tool surface and concise instructions shared by native and ReAct."""
from __future__ import annotations

import re

from agent.local_actions import local_action
from agent.request_scope import requests_edit
from agent.tool_defs import TOOL_DEFINITIONS, parameter_only


# Opt-in capabilities with side effects or an external input. Other restrictions
# (host, guard, vision loss, read-only) are enforced separately by AgentLoop.
_SCREENSHOT = re.compile(
    r"(?:^|[，,。；;！!\s]|请|帮我|给我|并|再|后|然后|需要|提供|生成|发我|保存|输出|来)"
    r"(?:一张|一份|一个|个)?(?:截图|截屏)(?!文件|功能|中|里)|截(?:一张|个)图|"
    r"(?:^|\b(?:take|send|give|provide|save|capture|include|please|and)\s+)"
    r"(?:(?:me|a|the|one)\s+)*screenshots?\b", re.I)
_CAPTURE = re.compile(
    _SCREENSHOT.pattern +
    r"|(?:视觉|目视|外观)(?:检查|核对|校验|分析|确认|验证)|(?:检查|核对|查看)(?:模型的?)?外观"
    r"|\b(?:visual (?:inspection|check|review|analysis)|visually (?:inspect|check|review|verify)"
    r"|(?:inspect|check|review) (?:the |its )?appearance)\b", re.I)
_CAPTURE_DENIED = re.compile(
    r"禁止|不要|不用|无需|不必|不允许|不需要|不做|不再|不准|不进行|不希望|别|取消|"
    r"\b(?:no|not|never|without|skip|don['’]t|avoid)\b", re.I)
_OPT_IN = {
    "capture_view": _CAPTURE,
    "export_step": re.compile(r"导出|另存|保存为|输出(?:为|成|文件|[ ]*(?:step|stp|iges|igs|obj|stl))|"
                              r"\b(?:export|save\s+as)\b", re.I),
    "analyze_image": re.compile(
        r"\[image:|图片|图像|图纸|参考图|附图|照片|草图|看图|\b(?:image|picture|photo|reference drawing|sketch)\b", re.I),
    "undo_last": re.compile(r"撤销|回退|撤回|回滚|还原上|恢复上|\b(?:undo|rollback|revert|roll back)\b", re.I),
}
_NEGATION = re.compile(r"(?:禁止|不要|不用|无需|不必|不允许|别|不|取消|never|without|do not|don't|no)\s*"
                       r"(?:(?:再|自动|额外|进行|automatically)\s*)*$", re.I)
_QUESTION = re.compile(r"^(?:请问|如何|怎么|怎样|为什么|解释|能否说明|what\b|how\b|why\b|explain\b)", re.I)
_OUTPUTS = {
    "export_step": _OPT_IN["export_step"],
    "set_view": re.compile(r"适合视图|切换视角|(?:展示|显示|切换到?|切到|调整为)(?:模型的?)?"
                           r"(?:底|俯|顶|仰|主|前|后|左|右|等轴测)视图|"
                           r"\b(?:show|display|switch to) (?:the )?(?:top|bottom|front|back|left|right|"
                           r"rear|isometric) view\b", re.I),
    "capture_view": _SCREENSHOT,
}


def requested_capability(name, request):
    pattern = _OPT_IN.get(name)
    return not pattern or _requested(pattern, request)


def _requested(pattern, request):
    if pattern in (_SCREENSHOT, _CAPTURE):
        # The tool sends a viewport image to vision. Generic measurements or
        # an attached reference do not authorize that. A visual inspection
        # permits capture but does not promise delivery of a screenshot.
        for clause in reversed(re.split(r"[，,。；;！!？?\n]|\.\s+", request)):
            clause = clause.strip()
            if _CAPTURE_DENIED.search(clause) and re.search(r"截图|截屏|\bscreenshots?\b", clause, re.I):
                return False
            if pattern.search(clause):
                return not (_QUESTION.match(clause) or _CAPTURE_DENIED.search(clause))
        return False
    # A later explicit instruction supersedes an earlier one. Only use verbs
    # for export: "不要导出 STEP" must not be undone by the file extension.
    mentions = list(pattern.finditer(request))
    return bool(mentions and not _NEGATION.search(request[:mentions[-1].start()])
                and not _QUESTION.match(request.strip()))


def requested_outputs(request):
    """Minimum evidence for explicit secondary tasks, never a completeness proof."""
    return {name for name, pattern in _OUTPUTS.items() if _requested(pattern, request)}


def output_only(request):
    """Explicit delivery of an existing result must leave the model intact."""
    return bool(requested_outputs(request) and not requests_edit(request) and re.match(
        r"^(?:请)?(?:帮我)?(?:只|仅)?(?:导出|另存|截图|截屏|展示|显示|切换到?)"
        r"|^(?:please )?(?:export|save as|show|display)\b", request.strip(), re.I))


def update_outputs(completed, name, result, failed, request):
    """Record only a successful host action on the latest geometry."""
    if name not in _OUTPUTS:
        return
    completed.discard(name)
    if failed or not result.strip() or result.startswith(("FAIL", "ERROR")):
        return
    if name == "export_step" and not result.startswith("SUCCESS: Exported "):
        return
    if name == "set_view":
        if not result.startswith("OK: View orientation="):
            return
        orientation = None
        for mention in _OUTPUTS[name].finditer(request):
            camera = local_action(mention.group())
            if camera and camera.args.get("orientation") != "current":
                orientation = camera.args["orientation"]
        if orientation and not result.startswith(f"OK: View orientation={orientation},"):
            return
        if "适合视图" in request and "fit=true" not in result:
            return
    completed.add(name)


def _brief_feature_schema(tool):
    """Factor fields shared by graph alternatives for the wire only.

    Providers need not support $ref. Op-specific fields are explained once
    in the instructions. The compiler always enforces the full grammar.
    """
    fn = tool["function"]
    params = fn["parameters"]
    props = params["properties"]
    plan = props["plan"]
    fields = plan["properties"]
    nodes = fields["nodes"]
    variants = nodes["items"]["anyOf"]
    choices = {}
    ops = []
    for variant in variants:
        for key, value in variant["properties"].items():
            if key == "op":
                ops.extend(op for op in value["enum"] if op not in ops)
                continue
            schema = {k: v for k, v in value.items() if k not in ("description", "default")}
            if schema not in choices.setdefault(key, []):
                choices[key].append(schema)
    shared = {"op": {"type": "string", "enum": ops}}
    for key, options in choices.items():
        shared[key] = options[0] if len(options) == 1 else {"anyOf": options}
    items = {"type": "object", "properties": shared, "required": ["id", "op"],
             "additionalProperties": False}
    brief = {k: v for k, v in plan.items() if k != "description"}
    brief["properties"] = {**fields, "nodes": {**nodes, "items": items}}
    return {**tool, "function": {**fn, "parameters": {
        **params, "properties": {**props, "plan": brief}}}}


def _compact_inputs(schema):
    """Keep op variants and arities. The compiler owns the shared scalar grammar."""
    if isinstance(schema, list):
        return [_compact_inputs(s) for s in schema]
    if isinstance(schema, dict):
        options = schema.get("anyOf", [])
        if len(options) == 3 and options[0].get("type") in ("number", "integer") and (
                options[1].get("pattern") in (r"^\$.+$", r"^[$@].+$") and options[2].get("required") == ["terms"]):
            return {**options[0], "type": [options[0]["type"], "string", "object"]}
        return {k: _compact_inputs(v) for k, v in schema.items() if k not in ("default", "description")}
    return schema


def _creation_schema(tool, detailed, repair_op=""):
    """Require the plan envelope. Keep each operation's own keys and mandatory inputs."""
    fn = tool["function"]
    params = fn["parameters"]
    fields = {k: v for k, v in params["properties"].items() if k != "changes"}

    if not detailed or repair_op:
        fields["plan"] = _compact_inputs(fields["plan"])
        if detailed and repair_op:
            original = params["properties"]["plan"]["properties"]["nodes"]["items"]["anyOf"]
            current = fields["plan"]["properties"]["nodes"]["items"]["anyOf"]
            for i, variant in enumerate(original):
                if repair_op in variant["properties"]["op"]["enum"]:
                    current[i] = variant
    return {**tool, "function": {
        **fn, "description": "Create the whole design in one plan. Put params, nodes and output inside plan. "
                              "Give each editable dimension one numeric parameter and link every use to it.",
        "parameters": {**params, "properties": fields, "required": ["plan"]},
    }}


def _repair_schema(tool, creating):
    """Only advertise a repair when the host holds a valid, uncommitted graph."""
    fn = tool["function"]
    params = fn["parameters"]
    fields = dict(params["properties"])
    fields["repair"] = {
        "type": "object", "required": ["base"], "additionalProperties": False,
        "properties": {
            "base": {"type": "string", "description": "Latest rejected draft id."},
            "params": {"type": "object", "description": "Changed names to numbers or null to remove."},
            "output": {"type": "string"},
            "edits": {"type": "array", "maxItems": 32, "items": {
                "type": "object", "required": ["node", "path", "value"], "additionalProperties": False,
                "properties": {"node": {"type": "string"}, "path": {"type": "string"},
                               "value": {"description": "New input, or null to remove a property."}},
            }},
        },
    }
    modes = "repair or plan" if creating else "repair, plan or changes"
    return {**tool, "function": {**fn, "description": f"Supply exactly one of {modes}. Prefer a small repair.",
                                  "parameters": {**params, "properties": fields, "required": []}}}


def _local_repair_schema(ticket, fields):
    """Offer edits to literal inputs or named local drivers, never to their formulas."""
    props = {"base": {"type": "string", "enum": [ticket]}}
    if not fields or not ticket:
        return None
    if all("slot" in field for field in fields):
        numbers = {field["slot"]: {"type": "number"} for field in fields}
        props["values"] = dict(type="object", minProperties=1, properties=numbers, additionalProperties=False)
        return dict(type="object", properties=props, required=["base", "values"], additionalProperties=False)
    drivers = {}
    literals = {}
    for field in fields:
        if field["driver"]:
            drivers[field["driver"]] = {"type": "number"}
        else:
            literals.setdefault(field["node"], []).append(field["path"])
    if drivers:
        props["params"] = {"type": "object", "minProperties": 1, "additionalProperties": False,
                           "properties": drivers}
    if literals:
        entries = [{"type": "object", "required": ["node", "path", "value"], "additionalProperties": False,
                    "properties": {"node": {"type": "string", "enum": [name]},
                                   "path": {"type": "string", "enum": paths},
                                   "value": {"type": "number"}}}
                   for name, paths in literals.items()]
        props["edits"] = {"type": "array", "minItems": 1, "maxItems": sum(map(len, literals.values())),
                          "items": entries[0] if len(entries) == 1 else {"anyOf": entries}}
    return {"type": "object", "properties": props, "required": ["base"], "minProperties": 2,
            "additionalProperties": False}


def wire_tools(names, *, bounded=False, detailed=False, creating=False, repair=False, repair_op="",
               intent=False, scoped=False, brief_only=False, automatic=False, anchored=False, concept=False,
               ticket_id="", local_fields=(), direct=False):
    """Build the native tool list in stable order, without mutating the catalog."""
    result = []
    for tool in TOOL_DEFINITIONS:
        name = tool["function"]["name"]
        if name not in names:
            continue
        if name == "apply_features":
            if bounded:
                tool = parameter_only(tool)
            elif creating:
                tool = _creation_schema(tool, detailed and (not repair or bool(repair_op)), repair_op)
            elif not detailed or repair:
                tool = _brief_feature_schema(tool)
                plan = tool["function"]["parameters"]["properties"]["plan"]
                plan["properties"]["nodes"]["items"] = _compact_inputs(plan["properties"]["nodes"]["items"])
            if repair and not bounded:
                tool = _repair_schema(tool, creating)
        if name == "execute_code":
            fn = tool["function"]
            params = fn["parameters"]
            fields = {k: {"type": v["type"]} for k, v in params["properties"].items()}
            if direct:
                fields.pop("document", None)
                params = {**params, "required": ["code"]}
            tool = {**tool, "function": {**fn, "parameters": {**params, "properties": fields},
                                        "description": "Python extension. The active document is the default."}}
        if brief_only and name == "apply_features":
            fn = tool["function"]
            ticket = {"type": "object", "properties": {"base": {"type": "string"}},
                      "additionalProperties": False, "required": ["base"]}
            tool = {**tool, "function": {
                **fn, "description": "Resend the corrected intent and repair.base to reuse the unevaluated graph.",
                "parameters": {"type": "object", "required": ["repair"], "additionalProperties": False,
                               "properties": {"repair": ticket}}}}
        elif scoped and name == "apply_features":
            fn = tool["function"]
            repair_input = _local_repair_schema(ticket_id, local_fields)
            if repair_input is None:
                repair_input = fn["parameters"]["properties"]["repair"]
            tool = {**tool, "function": {**fn, "description": "Repair only the indicated draft inputs.",
                                        "parameters": {"type": "object", "properties": {"repair": repair_input},
                                                       "required": ["repair"], "additionalProperties": False}}}
        if intent and name in ("apply_features", "execute_code"):
            from core.design_intent import intent_schema
            fn = tool["function"]
            params = fn["parameters"]
            brief = intent_schema(features=name == "apply_features", automatic=automatic)
            if (anchored or concept) and name == "apply_features":
                brief["required"].remove("checks")
                del brief["properties"]["checks"]
                if concept:
                    from core.concept_checks import opening_schema
                    brief["properties"]["openings"] = opening_schema()
            fields = {"intent": brief, **params["properties"]}
            tool = {**tool, "function": {**fn, "parameters": {
                **params, "properties": fields, "required": ["intent", *params.get("required", [])]}}}
        result.append(tool)
    return result


_DRAFT_HINT = re.compile(
    r"\nDraft ([0-9a-f]{12}) rejected(?:, not committed\. Prefer|\. Use) apply_features [^\n]+")


def compact_tool_results(messages, active_base, context):
    """Expire obsolete draft ids and deduplicate identical host document summaries.

    Only project native tool messages. Never rewrite user text or remove a
    request, call id, diagnostic, measurement, or the current repair hint.
    """
    output = []
    for msg in messages:
        value = msg.get("content")
        if msg.get("role") == "tool" and isinstance(value, str):
            if value.startswith("ERROR: Feature plan rejected before editing."):
                value = _DRAFT_HINT.sub(lambda m: m[0] if m[1] == active_base else "\nDraft expired.", value)
            elif value.startswith("OK: Feature plan evaluated.") and context:
                suffix = "\nDocument state:\n" + context
                if value.endswith(suffix):
                    value = value[:-len(suffix)]
            if value != msg["content"]:
                msg = {**msg, "content": value}
        output.append(msg)
    return output
