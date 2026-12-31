"""Safe, per-operation feedback for the workbench and restored history.

Tool text can include generated stdout, Python, document paths and remote
errors. Only the host's in-process GeometryResult can supply comparisons.
The returned strings are plain text. The view owns escaping and styling.
"""
from __future__ import annotations

import re

from agent.verification import GeometryResult, comparison_fields
from ui.strings import current_lang, t

_LABELS = {
    "apply_features": ("应用建模特征", "Apply features"),
    "execute_code": ("执行脚本", "Run script"),
    "verify_geometry": ("核对几何", "Check geometry"),
    "set_view": ("调整视图", "Adjust view"),
    "capture_view": ("截取并分析视图", "Capture and analyze view"),
    "analyze_image": ("分析图片", "Analyze image"),
    "export_step": ("导出文件", "Export file"),
    "rebuild (user)": ("重建模型", "Rebuild model"),
    "undo_last": ("撤销修改", "Undo edit"),
    "undo_last (user)": ("撤销修改", "Undo edit"),
    "native": ("原生特征", "Native features"),
    "assembly": ("链接装配", "Linked assembly"),
}

_FIELDS = {
    "size": ("外包尺寸", "size"),
    "center": ("包围盒中心", "box center"),
    "volume": ("体积", "volume"),
    "solid_count": ("实体数", "solid count"),
    "holes": ("孔数", "hole count"),
    "holes.center": ("孔位", "hole centers"),
    "holes.diameter": ("孔径", "hole diameters"),
    "holes.axis": ("孔轴", "hole axes"),
    "holes.depth": ("孔深", "hole depths"),
    "holes.through": ("是否贯穿", "through status"),
}

# Group only errors sharing the same next action. On replay only recognize
# allowlisted codes in the two rejection envelopes, never arbitrary stdout.
_REJECTED = re.compile(
    r"(?:ERROR: Feature plan rejected before editing\.|FAIL: Protected change rejected\.) "
    r"\[([a-z_]{1,40})\]"
)
_ISSUES = {
    **dict.fromkeys(("missing_node", "duplicate_node", "unused_node", "cycle"), "graph"),
    **dict.fromkeys(("missing_parameter", "unused_parameter"), "parameter"),
    **dict.fromkeys(("lost_binding", "constant_field", "shared_driver", "ambiguous_binding"), "driver"),
    **dict.fromkeys(("invalid_plan", "invalid_request", "unknown_field", "invalid_value",
                     "unsupported_operation"), "argument"),
    **dict.fromkeys(("stale_plan", "ambiguous_target", "missing_plan"), "stale"),
    **dict.fromkeys(("invalid_repair", "stale_repair"), "draft"),
    **dict.fromkeys(("missing_reference", "ambiguous_reference"), "reference"),
    **dict.fromkeys(("invalid_regions", "outside_regions"), "region"),
    **dict.fromkeys(("invalid_solid", "kernel_error"), "solid"),
    **dict.fromkeys(("target_mismatch", "protected_target_mismatch"), "mismatch"),
    **dict.fromkeys(("measurement_unavailable", "comparison_failed"), "measurement"),
    **dict.fromkeys(("protected_change", "preservation_unknown"), "protect"),
    "unresolved_requirement": "requirement",
    "unresolved_dimension": "dimension", "dimension_mismatch": "dimension",
    "opening_conflict": "opening_conflict",
    "invalid_intent": "intent", "frozen_intent": "intent", "spatial_mismatch": "spatial",
    "repair_scope": "scope", "published_design": "permission",
    "limit": "limit",
    "rollback_failed": "rollback",
    "invalid_profile": "profile",
    "empty_cut": "empty_cut",
    "clearance_refilled": "refilled", "unverified_clearance": "uncertain_clearance",
    "disconnected_join": "disconnected_join",
    "backing_removed": "backing_removed",
}

# Shared, display-only labels. None of these errors establish that a shape
# was built or measured. Keep identifiers and repair instructions out of Chat.
PLAN_REASONS = {
    "missing_parameter": ("方案引用了未定义的参数", "The plan refers to an undefined parameter"),
    "unused_parameter": ("方案中有未使用的参数", "The plan includes an unused parameter"),
    "missing_node": ("方案引用了不存在的部件", "The plan refers to a missing feature"),
    "duplicate_node": ("方案中有重名的建模步骤", "Two steps share a name"),
    "unused_node": ("部分建模步骤未用于最终造型", "Some steps do not contribute to the output"),
    "cycle": ("建模步骤相互依赖，无法确定先后顺序", "The build steps have a circular dependency"),
    "invalid_request": ("建模指令格式有误", "The modeling request has an invalid format"),
    "invalid_plan": ("建模步骤的编排有误", "The build plan is invalid"),
    "invalid_value": ("建模参数的取值或格式有误", "A modeling parameter is outside its range or malformed"),
    "unknown_field": ("建模步骤中有无法识别的参数", "A step contains an unrecognized field"),
    "invalid_profile": ("轮廓不符合建模要求", "The proposed profile is invalid"),
    "unsupported_operation": ("当前工具不支持该建模操作", "This modeling operation is unsupported"),
    "unresolved_dimension": ("无法从已有步骤确定所需尺寸", "Earlier steps do not establish the required dimension"),
    "invalid_repair": ("无法按这次修改更新方案", "The revision could not be applied"),
    "stale_repair": ("修改所依据的草稿已经失效", "The draft for this revision is no longer current"),
    "repair_scope": ("这次修改超出了允许调整的范围", "The revision exceeds the allowed scope"),
}


def span_trim(data):
    """Only attribute this ceiling to a trim when their planned lengths agree."""
    trims = data.get("trims")
    if not isinstance(trims, list):
        return False
    return any(isinstance(t, dict) and type(t.get("after")) in (int, float)
               and t["after"] == data.get("limit") for t in trims[:3])


def span_warning(data):
    """Accept only a proposed dimension and its strict upper bound, also on replay."""
    axis, requested, limit = (data.get(key) for key in ("axis", "requested", "limit"))
    if (type(axis) is not str or axis not in ("X", "Y", "Z")
            or not all(type(x) in (float, int) and 0 < x < 1e12 for x in (requested, limit))
            or requested < limit):
        return ""
    # Preserve the strict inequality even when the limit is close to a round number.
    a, b = (str(int(x)) if int(x) == x else str(x) for x in (requested, limit))
    if data.get("trim") is True or span_trim(data):
        if current_lang() == "zh":
            return f"求交后 {axis} 向 ≤ {b} mm，跨度 {a} mm 过大"
        return f"Intersection leaves at most {b} mm along {axis}. The {a} mm span cannot fit."
    if current_lang() == "zh":
        return f"拟定 {axis} 向跨度 {a} mm，此处须小于 {b} mm"
    return f"Planned span along {axis} is {a} mm and must be less than {b} mm here"


# Each pair is the short diagnosis and a suggested action in one language.
_REMEDIES = {
    "backing_removed": (("后续切削可能切穿原有壁面。", "保留壁厚，或明确指定贯通。"),
                        ("A later cut may remove a backing wall.", "Leave stock or specify a through opening.")),
    "opening_conflict": (("开口要求与方案冲突", "确认开口方向和背面是否应当贯通，修正方案后再检查。"),
                         ("Opening conflicts with the plan", "Check the exit direction and whether to retain a back wall.")),
    "intent": (("设计方案不完整或已锁定", "首次建模需给出设计假设和可测条件，重试时保留原方案。"),
               ("Brief missing or locked", "Include assumptions and measurable checks before building. Keep them on retry.")),
    "spatial": (("空间关系未通过核对", "按实测位置核对材料分布、开口方向与实体连接。"),
                ("Spatial check unresolved", "Check material, opening direction and connectivity at the measured positions.")),
    "scope": (("超出局部修复范围", "只调整失败特征的独立数值输入，保留其他分支和参数联动。"),
              ("Outside repair scope", "Change independent inputs of the affected feature and preserve other branches.")),
    "graph": (("特征依赖有误", "核对节点名、上游引用和最后的输出，排除重复、孤立或循环依赖。"),
              ("Invalid dependencies", "Check node names, upstream inputs and output. Remove duplicates, orphans and cycles.")),
    "dimension": (("上游尺寸无法确认", "检查上游特征的实际边界，使用可确定的坐标或独立参数。"),
                  ("Unconfirmed dimension", "Check upstream bounds. Use a proven coordinate or a named parameter.")),
    "parameter": (("参数与特征未对应", "核对参数名，确保参数已声明且有特征使用。"),
                  ("Parameter binding missing", "Declare each referenced parameter and check that it drives an input.")),
    "driver": (("参数驱动关系受限", "在参数窗口检查驱动和联动范围，保留已有公式。"),
               ("Driver conflict", "Inspect linked inputs in Parameters and preserve existing formulas.")),
    "argument": (("特征输入有误", "核对操作类型、必填字段、单位和取值范围。"),
                 ("Invalid feature input", "Check the operation, required fields, units and allowed ranges.")),
    "stale": (("无法确认当前目标", "激活目标文档，确认当前对象后重新打开参数窗口。"),
              ("Target not confirmed", "Activate the intended document, check the object and reopen Parameters.")),
    "draft": (("无法应用草稿修正", "只修正本轮最新草稿中的现有字段。草稿已失效时重新生成方案。"),
              ("Draft repair unavailable", "Edit existing inputs on the latest draft. Generate a new plan if the draft expired.")),
    "reference": (("无法唯一定位面或边", "检查上游特征，补充引用的方向、位置或相邻关系。"),
                  ("Reference not unique", "Check the source feature and refine direction, position or adjacency.")),
    "region": (("修改区域检查未通过", "核对允许区域的世界坐标范围，检查范围外的材料变化。"),
               ("Edit region check failed", "Check the world bounds of allowed regions and inspect material changes outside them.")),
    "solid": (("实体生成或质量检查失败", "检查轮廓、接触位置和布尔运算，排除零厚度或分离的结果。"),
              ("Solid or quality check failed", "Check profiles, contact and booleans for zero thickness or disconnected results.")),
    "mismatch": (("几何与目标不符", "对照目标和测量结果，检查尺寸、世界坐标与建模方向。"),
                 ("Geometry differs from target", "Compare target and measurements. Check size, world coordinates and direction.")),
    "measurement": (("无法确认几何", "核对目标对象，重新计算后复测，保留未确认项。"),
                    ("Geometry unconfirmed", "Check the object and recompute before measuring again. Keep unresolved items open.")),
    "protect": (("未通过保护检查", "检查尺寸联动和材料差异，仅修改允许的输入。"),
                ("Protection check failed", "Inspect linked dimensions and material differences. Change only permitted inputs.")),
    "requirement": (("要求尚未明确", "补充缺失的尺寸、位置或需要保持不变的范围。"),
                    ("Requirement unresolved", "Specify missing dimensions, positions or what must remain unchanged.")),
    "limit": (("超出建模限制", "减少单次操作的特征或实例数量。"),
              ("Modeling limit exceeded", "Reduce the number of features or instances per operation.")),
    "rollback": (("无法确认是否已恢复", "暂停修改，检查所有受影响文档与上次有效版本。"),
                 ("Recovery unconfirmed", "Pause edits and compare each affected document with its last valid version.")),
    "profile": (("轮廓无效", "检查顶点顺序、自交、重复点和轮廓所在平面。"),
                ("Invalid profile", "Check point order, self-intersections, duplicate points and the profile plane.")),
    "disconnected_join": (("合并后仍有分离实体", "后续操作掩盖了间隙。检查切削方向和基准位置，有连接件时先合并连接件。"),
                          ("Disconnected join", "Check cuts and anchors. Join a connecting feature first.")),
    "refilled": (("切除空间被回填", "检查后续合并或阵列的位置，避开需要保留的空区。"),
                 ("Cut volume refilled", "Move later joins or instances outside the protected region.")),
    "uncertain_clearance": (("切除空间无法核实", "检查切除结果到输出的路径及布尔运算。"),
                             ("Clearance unconfirmed", "Check the material path and Boolean operations.")),
    "empty_cut": (("切除未去除材料", "检查工具体和目标体是否相交，核对起点、切削方向和深度。"),
                  ("Cut removed no material", "Check stock and cutter overlap, start, direction and depth.")),
    "permission": (("操作超出当前要求", "核对最新指令，只执行明确要求的操作。"),
                   ("Outside requested scope", "Check the latest request and perform only the requested actions.")),
    "managed": (("当前文档受保护", "使用原生特征或装配工具编辑，保留已有链接。"),
                ("Managed document", "Use native feature or assembly tools to preserve existing links.")),
    "transaction": (("已有编辑尚未结束", "请先在 FreeCAD 中完成当前编辑。"),
                    ("Edit in progress", "Finish the active FreeCAD edit first.")),
    "view": (("视图不可用", "激活包含模型的三维视图后重试。"),
             ("View unavailable", "Activate a 3D view containing the model and retry.")),
    "capture": (("截图成功，视觉分析不可用", "可在本地测量几何，单独检查视觉服务。"),
                ("View captured, analysis unavailable", "Use local measurements and check the vision service separately.")),
    "vision": (("图像分析不可用", "检查图像和视觉服务。几何尺寸可用本地测量核对。"),
               ("Image analysis unavailable", "Check the image and vision service. Use local measurements for dimensions.")),
    "undo": (("撤销未成功", "检查剩余快照和活动文档，原生特征或装配请使用 FreeCAD 撤销。"),
             ("Undo failed", "Check snapshots and active document. Use FreeCAD undo for native features or assemblies.")),
    "export": (("导出失败", "核对活动文档的实体、输出目录和文件格式。"),
               ("Export failed", "Check the active solid, destination folder and format.")),
    "cq": (("当前环境不支持该接口", "使用内置 cq 支持的操作或 FreeCAD Part 接口。"),
           ("Unsupported interface", "Use a supported built-in cq operation or the FreeCAD Part API.")),
    "script": (("脚本未能执行完成", "检查语法、可用接口和输入对象，复核当前文档后再试。"),
               ("Script did not finish", "Check syntax, supported operations and input objects. Inspect the document before retrying.")),
    "unknown": (("没有可确认的工具结果", "重新检查当前文档，避免重复提交。"),
                ("No confirmed tool result", "Inspect the current document before repeating the operation.")),
    "other": (("操作未成功", "检查当前文档和操作输入，再决定是否重试。"),
              ("Operation failed", "Inspect the current document and inputs before deciding whether to retry.")),
}

# Graph *addresses* are useful. Reject arbitrary keys, filesystem paths,
# URLs, control characters and free text even in a structured diagnostic.
_ADDRESS = re.compile(r"[^\W\d]\w*(?:\.[^\W\d]\w*|\[[0-9]{1,3}\]){0,6}")
_PATH_FIELDS = frozenset("""
    plan nodes id op input output params changes repair base edits document regions min max
    intent assumptions solids checks at to gap
    origin anchor size axis start end height radius angle count step profile plane distance span
    offset left right reference direction position adjacent kind terms
""".split())


def _address(info):
    node, path = info.get("node"), info.get("path")
    if not (type(node) is str and len(node) <= 40 and node.isidentifier()):
        node = ""
    if type(path) is str and len(path) <= 96 and _ADDRESS.fullmatch(path):
        first, *rest = re.findall(r"(?:^|\.)(\w+)", path)
        if (first == node or first in _PATH_FIELDS) and _PATH_FIELDS.issuperset(rest):
            if not node or first == node:
                return path
            return f"{node} · {path}"
    return node


def _failure_kind(name, text):
    """Recognize fixed tool failure categories without displaying their payload."""
    if text.startswith(("ERROR: Camera-only", "ERROR: Read-only", "ERROR: Unrequested ",
                        "ERROR: Tool not requested", "ERROR: Only the outstanding output",
                        "ERROR: Request revised", "ERROR: Protected revision")):
        return "permission"
    if text.startswith(("ERROR: Finish the current FreeCAD edit", "ERROR: Finish the active FreeCAD edit",
                        "ERROR: RuntimeError: Finish the current FreeCAD edit")):
        return "transaction"
    if text.startswith(("ERROR: This document is a managed", "ERROR: Replaying would replace a native")):
        return "managed"
    if text.startswith(("ERROR: Active feature model changed", "ERROR: Bounded edit target",
                        "ERROR: Target or geometry changed", "ERROR: Document '")):
        return "stale"
    if text.startswith(("ERROR: Unsupported CadQuery", "ERROR: Unsupported submodule 'cadquery",
                        "ERROR: Unsupported import from 'cadquery", "ERROR: ImportError: Dynamic import of 'cadquery",
                        "ERROR: ModuleNotFoundError: No module named 'cadquery'",
                        "ERROR: .loft()", "ERROR: .faces()", "ERROR: .sweep()")):
        return "cq"
    if text.startswith(("FAIL: Code executed but CAD quality check", "FAIL: Feature plan evaluated but CAD",
                        "FAIL: Rebuild completed but CAD", "FAIL: Auto-fix applied but CAD")):
        return "solid"
    if name == "capture_view":
        if "\nViewport capture succeeded. Visual analysis unavailable." in text:
            return "capture"
        if text.startswith(("ERROR: No active 3D view", "ERROR: Cannot capture")):
            return "view"
    return {"execute_code": "script", "verify_geometry": "measurement",
            "undo_last": "undo", "undo_last (user)": "undo", "export_step": "export",
            "set_view": "view", "capture_view": "vision", "analyze_image": "vision"}.get(name, "other")


def _scope(fields, lang):
    return (", " if lang else "、").join(
        label[lang] for key, label in _FIELDS.items() if key in fields
    )


def tool_feedback(name, result, is_error, desc="") -> dict[str, str]:
    """Report one tool outcome. No inferred whole-turn success or rollback.

    is_error=None means no paired result. desc is accepted for compatibility
    but may be generated untrusted prose and is deliberately not displayed.
    """
    lang = 0 if current_lang() == "zh" else 1
    name = name if type(name) is str else ""
    label = _LABELS.get(name, ("工具调用", "Tool call"))[lang]
    text = result if isinstance(result, str) else ""
    info = getattr(result, "diagnostic", None)
    info = info if type(info) is dict else {}
    live = isinstance(result, GeometryResult)
    advice, detail = "", ""
    if (is_error is None or text.startswith("ERROR: Tool execution was interrupted.")
            or not text.strip() and not info and is_error is not True):
        status = "unknown"
        detail, advice = _REMEDIES["unknown"][lang]
    elif is_error or info or text.startswith(("ERROR", "FAIL")) or live and result.failed:
        status = "failed"
        code = info.get("code")
        if not info and (match := _REJECTED.match(text)):
            code = match[1]
        if not info and "\nRollback failed:" in text:
            # A failed comparison can coincide with a failed recovery.
            code = "rollback_failed"
        issue = _ISSUES.get(code) if type(code) is str else None
        if issue:
            detail, advice = _REMEDIES[issue][lang]
            if code in PLAN_REASONS:
                detail = PLAN_REASONS[code][lang]
            stage = ("预检", "Preflight")[lang] if info.get("stage") == "preflight" else ""
            if (name == "apply_features" and code == "invalid_value" and info.get("conflict") == "span_bounds"
                    and (warning := span_warning(info))):
                stage, detail = ("预检", "Preflight")[lang], warning
                advice = (("这是方案估算，尚未测量实体。先检查求交是否误删了所需材料，再重试。",
                           "Plan only. Check if the intersection would remove required material before retrying.")
                          if span_trim(info) else
                          ("此处依据方案计算，尚未测量实体。可调整跨度、方向或连接位置后重试。",
                           "Plan only. No solid measured. Revise the span, axis or mounting position and retry."))[lang]
            detail = " · ".join(filter(None, (stage, detail, code, _address(info))))
        elif live and result.mismatch:
            detail, advice = _REMEDIES["mismatch"][lang]
            if isinstance(result.mismatch, tuple) and len(result.mismatch) == 3:
                field = _scope([result.mismatch[1]], lang)
                if field:
                    detail += " · " + field
        else:
            detail, advice = _REMEDIES[_failure_kind(name, text)][lang]
            if live and result.failed and result.attempted:
                scope = _scope(result.attempted, lang)
                if scope:
                    detail += (" · 尝试核对 ", " · Attempted ")[lang] + scope
    elif live:
        if any(not isinstance(spec, dict) for spec in result.checked):
            status = "unknown"
            detail, advice = _REMEDIES["unknown"][lang]
        elif fields := _scope(comparison_fields(result.checked), lang):
            status, detail = "checked", t("tool_checked", fields=fields)
        elif not result.edited:
            status, detail = "observed", t("tool_observed")
        else:
            status, detail = "ok", ("已执行修改，核对结果另列。", "Edit executed. See checks separately.")[lang]
        if result.warnings:
            advice = ("执行时有警告，请复查相关特征。", "Warnings reported. Inspect affected features.")[lang]
    else:
        status = "ok"
        if name in ("execute_code", "apply_features", "verify_geometry"):
            detail = ("调用已返回，未附带可用于核对的测量元数据。",
                      "Call returned without live comparison metadata.")[lang]
    return dict(label=label, status=status, detail=detail[:240], advice=advice[:100])
