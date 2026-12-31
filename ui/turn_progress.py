"""Plain-language progress for the live turn. No reasoning or tool text is parsed."""
from __future__ import annotations

from html import escape

from agent.build_events import Build
from agent.verification import GeometryResult
from ui.strings import current_lang, t
from ui.tool_feedback import PLAN_REASONS, span_trim, span_warning


def _say(zh, en):
    return zh if current_lang() == "zh" else en


_PHASE = {
    "start": ("正在理解你的要求", "Reading your request"),
    "design": ("正在构思造型", "Planning the shape"),
    "replan": ("正在换一种方法重新设计", "Rethinking the construction"),
    "dimension": ("正在整理尺寸和位置", "Planning dimensions and placement"),
    "adapt": ("正在根据检查结果调整方案", "Revising the design after checks"),
    "review": ("正在处理上一步的结果", "Reviewing the last result"),
    "draft": ("正在拟定建模步骤", "Preparing the build"),
    "plan": ("正在检查建模方案", "Checking the proposed design"),
    "prepare_check": ("正在准备测量", "Preparing to measure"),
    "build": ("正在建模", "Building the shape"),
    "retry": ("正在尝试新方案", "Trying a revised design"),
    "measure": ("正在检查几何", "Checking the geometry"),
    "recheck": ("正在重新测量", "Measuring again"),
    "set_view": ("正在调整视角", "Adjusting the view"),
    "capture_view": ("正在查看模型", "Inspecting the view"),
    "analyze_image": ("正在查看参考图", "Reading the reference image"),
    "undo_last": ("正在撤销修改", "Undoing the last change"),
    "export_step": ("正在导出文件", "Exporting the file"),
    "work": ("正在处理请求", "Working on the request"),
    "stop": ("正在停止", "Stopping"),
}
_ACTIONS = {
    "box": ("建方块", "Form a block"),
    "cylinder": ("建圆柱", "Form a cylinder"),
    "arc_sweep": ("沿圆弧成形", "Sweep along an arc"),
    "add_arch": ("添加弧形连接", "Join with an arch"),
    "extrude": ("拉伸轮廓", "Extrude a profile"),
    "revolve": ("旋转成形", "Revolve a profile"),
    "linear_pattern": ("直线排列", "Repeat in a line"),
    "polar_pattern": ("环形排列", "Repeat in a circle"),
    "translate": ("移动", "Move"),
    "rotate": ("旋转", "Rotate"),
    "attach": ("对齐部件", "Align parts"),
    "cut": ("切削", "Cut material"),
    "union": ("合并", "Join solids"),
    "intersect": ("保留重叠部分", "Keep the overlap"),
}
_ISSUES = {
    **PLAN_REASONS,
    "span_bounds": ("拟定的跨度不符合当前位置的限制", "The planned span does not fit at this location"),
    "no_floor": ("凹腔底部此处余料为 0 mm", "No material below the recess at this point"),
    "no_back": ("凹腔背面此处余料为 0 mm", "No material behind the recess at this point"),
    "bodies": ("实测实体数量与方案不符", "The solid count differed from the plan"),
    "separate": ("两处测点在不同实体上", "The two points belonged to separate solids"),
    "obstructed": ("通道未通过净空检查", "The passage failed a clearance check"),
    "blocked": ("开口方向仍有材料阻挡", "Material still blocked the opening"),
    "uncertain": ("现有测量无法确认这版造型", "Measurements were inconclusive"),
    "section": ("切削后的实际截面与要求不符", "The finished cut missed a section requirement"),
    "mismatch": ("实测结果与方案有偏差", "The measured shape differed from the plan"),
    "blocked_reverse": ("方案保留了背壁，却要求双向贯通", "The plan retains a wall but calls for a through passage"),
    "blocked_exit": ("方案在开口方向留有材料", "The plan leaves material in the opening direction"),
    "backing_removed": ("按原方案切削可能切穿已有壁面", "A planned cut could break through a wall"),
    "disconnected_join": ("待连接的部分没有接上", "The parts did not join"),
    "gap": ("按原方案，待连接的部分之间有空隙", "The planned parts were too far apart to join"),
    "bounds": ("原方案的尺寸或位置不符合要求", "The planned size or placement missed the target"),
    "passage": ("原方案的切削范围不符合孔深或贯穿要求", "The planned cut did not match the required depth or passage"),
    "out_of_reach": ("按原方案，切削够不到材料", "The proposed cut could not reach the stock"),
    "seat": ("原方案的连接点落在实体外", "A planned connection fell outside the material"),
    "empty_cut": ("这次切削没有去掉材料", "The cut did not remove material"),
    "invalid_solid": ("这版造型未形成有效实体", "This attempt did not form a valid solid"),
    "invalid_intent": ("还无法确定可靠的检查位置", "Could not establish the proposed checks"),
    "clearance_refilled": ("后续操作填回了应保留的空间", "A later step refilled a protected space"),
    "protected_change": ("试改影响了要求保留的部分", "The edit also changed a protected part of the model"),
    "restricted": ("此修改不在本轮允许范围内，已跳过", "Skipped a change outside this request"),
    "target_mismatch": ("尺寸或位置与目标不符", "A measurement differed from its target"),
    "placement": ("部件的定位方式有误", "The placement definition was invalid"),
    "proposal": ("这版建模方案无法执行", "Could not build this proposal"),
    "view": ("视图检查没有完成", "The view check did not finish"),
    "check": ("这次测量未能确认结果", "The measurement did not confirm the result"),
    "failed": ("上一步未能完成", "The last step did not finish"),
    "returned": ("上一步已返回，尚未核对几何", "The last step returned without geometry checks"),
    "built": ("已更新模型", "Model updated"),
    "checked": ("已核对指定项目", "Checked the specified measurements"),
    "observed": ("已读取模型尺寸", "Read the model geometry"),
}
_EDITS = ("apply_features", "execute_code")
_CHECKS = {
    "opening": ("开口方向", "opening direction"), "backed": ("开口与背壁", "opening and backing"),
    "sections": ("通道", "passages"), "bounds": ("外形尺寸", "overall size"),
    "filled": ("保留材料", "retained material"), "void": ("留空区域", "empty regions"),
    "sealed_void": ("封闭空腔", "sealed space"), "open_void": ("空腔连通性", "access"),
    "material_path": ("材料连续性", "material continuity"), "clear_path": ("净空", "clearance"),
    "connected": ("连接", "connections"), "separated": ("间距", "separation"),
}


def _describe(ops):
    if not isinstance(ops, (tuple, list)):
        return ""
    labels = []
    for op in ops[:16]:
        if type(op) is not str or op not in _ACTIONS:
            continue
        if labels and op in ("box", "cylinder"):
            continue  # Omit secondary construction stock.
        labels.append(_say(*_ACTIONS[op]))
    return " → ".join(labels[:4])


def _resize(first, last):
    if not first or not last or first.operations != last.operations:
        return None
    before, after = dict(first.cutters), dict(last.cutters)
    if before.keys() != after.keys():
        return None
    diff = [(k[-1], v, after[k]) for k, v in before.items() if v != after[k]]
    return list(diff[0]) if len(diff) == 1 else None


def _change(values, finding=None):
    if not isinstance(values, list) or len(values) != 3:
        return ""
    axis, a, b = values
    if axis not in ("X", "Y", "Z") or not all(type(x) in (float, int) and 0 < x < 1e15 for x in (a, b)):
        return ""
    if f"{a:.6g}" == f"{b:.6g}":
        return ""
    label = (_say(f"刀具 {axis} 向尺寸", f"Cutter size along {axis}") if finding == "section"
             else _say(f"{axis} 向切削长度", f"Cutter size along {axis}"))
    return f"{label} {a:.6g} → {b:.6g} mm"


def _issue(name, result):
    info = getattr(result, "diagnostic", None)
    if isinstance(info, dict):
        if info.get("join_gap"):
            return "gap"
        code = info.get("code")
        if name == "apply_features" and code == "invalid_value" and info.get("conflict") == "span_bounds":
            return "span_bounds"
        if code == "missing_parameter":
            return code
        if info.get("operation") == "attach":
            return "placement"
        if info.get("stage") == "preflight":
            conflict = info.get("conflict")
            if conflict in ("gap", "bounds", "passage", "blocked_reverse", "blocked_exit", "placement"):
                return conflict
            if code == "empty_cut":
                return "out_of_reach"
            if code == "disconnected_join":
                return "seat" if info.get("operation") == "add_arch" else "gap"
        if code in ("disconnected_join", "backing_removed", "empty_cut", "invalid_solid", "invalid_intent",
                    "clearance_refilled", "protected_change", "target_mismatch"):
            return code
        if type(code) is str and code in PLAN_REASONS:
            return code
    return {"apply_features": "proposal", "capture_view": "view", "verify_geometry": "check"}.get(name, "failed")


class TurnProgress:
    """Host actions and observations only. Never record assistant prose or tool output."""

    def __init__(self):
        self.phase = "start"
        self.observation = self.finding = ""
        self.measured_miss = False
        self.attempt = self.rejected = self.committed = None
        self.retry = self.rechecked = self.updated = False
        self.steps = []
        self._barrier = None
        self._planned = False
        self._miss = self._built = self._restricted = False

    def _step(self, kind, **fields):
        # Bound the display history independently of the model context.
        if len(self.steps) < 24:
            self.steps.append(dict(kind=kind, **fields))
        elif len(self.steps) == 24:
            self.steps.append(dict(kind="more"))

    def report_progress(self):
        data = self.snapshot()
        if self.steps:
            data["steps"] = list(self.steps)
        return data

    def request(self, *, design=False, dimensions=False, replan=False):
        if replan:
            self.phase = "replan"
            self._step("replan")
            return
        self.phase = ("adapt" if self.finding and not self.updated else "review"
                      if self.observation else "design" if design else "dimension" if dimensions else "start")

    def preparing(self, name):
        # The service has started proposing a call. Nothing has run yet.
        if name in _EDITS:
            self.phase = "draft"
        elif name == "verify_geometry":
            self.phase = "prepare_check"

    def start(self, name):
        self._miss = self._built = self._restricted = False
        self.attempt = self._barrier = None
        if name in _EDITS:
            self.phase = "plan" if name == "apply_features" else "work"
        elif name == "verify_geometry":
            self.phase = "measure"
        else:
            self.phase = name if name in ("set_view", "capture_view", "analyze_image",
                                          "undo_last", "export_step") else "work"

    def event(self, stage, detail):
        if stage == "proposal" and isinstance(detail, Build):
            self.attempt = detail
            self.phase = "plan"
        elif stage == "restricted":
            self._restricted = True
        elif stage == "criteria" and not self._planned and isinstance(detail, tuple):
            checks = [k for k in detail if type(k) is str and k in _CHECKS][:3]
            if checks:
                self._planned = True
                self._step("plan", checks=checks)
        elif stage == "opening" and detail in ("recess", "through"):
            self._step(detail)
        elif stage == "build":
            self._built, self._miss = True, False
            self.phase = "retry" if self.finding else "build"
            ops = [op for op in self.attempt.operations if op in _ACTIONS] if self.attempt else []
            delta = _resize(self.rejected, self.attempt)
            if delta and _change(delta, self.finding):
                self._step("resize", change=delta, section=self.finding == "section")
            else:
                self._step(self.phase, actions=ops)
        elif stage == "trial_discarded":
            # The rejected draft stays the repair base. The speculative shape
            # did not replace it and is never counted as a document change.
            self._miss = True
            self.attempt = self.rejected
            if self.steps and self.steps[-1]["kind"] in ("resize", "retry"):
                self.steps[-1]["discarded"] = True
            else:
                self._step("discarded")
        elif stage == "measure":
            self.phase = "recheck" if self.measured_miss else "measure"
            self.rechecked = self.measured_miss
        elif stage == "barrier":
            if (isinstance(detail, tuple) and len(detail) == 2 and detail[0] in ("+X", "-X", "+Y", "-Y", "+Z", "-Z")
                    and type(detail[1]) in (int, float) and 0 < detail[1] < 1e12):
                self._barrier = list(detail)
        elif stage == "miss" and detail in _ISSUES:
            self._miss = True
            extra = {"barrier": self._barrier} if self._barrier and detail in ("blocked", "obstructed") else {}
            self._step("recheck" if self.rechecked else "miss", issue=detail, **extra)
            self._barrier = None
            self.finding = self.observation = detail
            self.rejected = self.attempt
            self.measured_miss = True
            self.retry = self.rechecked = self.updated = False
            self.committed = None

    def finish(self, name, result, status):
        if status in ("failed", "unknown"):
            if name in _EDITS:
                # Retain a measurement over its wrapper error. A different
                # specific rejection, however, belongs to the newer attempt.
                issue = "restricted" if self._restricted else _issue(name, result)
                if not self._miss:
                    preflight = name == "apply_features" and not self._built and not self._restricted
                    extra = {}
                    if preflight and issue == "span_bounds" and span_warning(result.diagnostic):
                        extra = {key: result.diagnostic[key] for key in ("axis", "requested", "limit")}
                        if span_trim(result.diagnostic):
                            extra["trim"] = True
                    self._step("preflight" if preflight else "reject", issue=issue, **extra)
                new_rejection = self.attempt is not self.rejected and issue not in ("proposal", "failed")
                if not self.measured_miss or new_rejection or self.updated:
                    self.finding = issue
                    self.rejected = self.attempt
                    self.measured_miss = False
                self.retry = self.updated = self.rechecked = False
                self.committed = None
                self.observation = self.finding
            else:
                self.observation = _issue(name, result)
                if name in ("verify_geometry", "capture_view"):
                    self._step("reject", issue=self.observation)
        elif isinstance(result, GeometryResult) and result.edited and name in _EDITS:
            if not self._built:
                # A script has no compiled operations. Use only information
                # confirmed by the host, coalescing identical adjacent edits.
                from agent.verification import comparison_fields
                fields = sorted(comparison_fields(result.checked)) if status == "checked" else []
                if not self.steps or self.steps[-1] != dict(kind="edit", fields=fields):
                    self._step("edit", fields=fields)
            self.committed = self.attempt
            self.updated = True
            self.retry = bool(self.finding)
            self.observation = "built"
        else:
            self.observation = status if status in ("checked", "observed") else "returned"
            if name == "verify_geometry" and isinstance(result, GeometryResult) and status in ("checked", "observed"):
                self._step("inspect")

    def live(self):
        detail = _say(*_ISSUES[self.observation]) if self.observation else ""
        if self.observation == "span_bounds" and self.steps and self.steps[-1].get("issue") == self.observation:
            detail = span_warning(self.steps[-1]) or detail
        if self.phase == "design" and not detail:
            detail = _say("未指定的尺寸先按草案处理，建好后可以继续改。",
                          "Unspecified dimensions are provisional and can be revised.")
        if self.attempt and self.phase in ("plan", "build", "retry", "measure", "recheck"):
            detail = (_change(_resize(self.rejected, self.attempt), self.finding) if self.finding else "") or (
                _describe(self.attempt.operations) or detail)
        return _say(*_PHASE[self.phase]), detail

    def snapshot(self):
        """Only retain safe codes and a scalar delta. No raw identifiers, payloads or paths."""
        data = {}
        if self.finding:
            data["finding"] = self.finding
        if self.updated:
            data["edited"] = True
            if self.committed:
                data["actions"] = [op for op in self.committed.operations if op in _ACTIONS]
            if self.retry:
                data["retried"] = True
                if delta := _resize(self.rejected, self.committed):
                    data["change"] = delta
                if self.rechecked:
                    data["measured_miss"] = True
        return data


def section_progress(review):
    """Pair the old measured span with the new live reading of the same member."""
    edit = getattr(review, "section_edit", None)
    if not edit or not isinstance(review.report, dict) or len(edit.changes) != 1:
        return
    layout = edit.layout
    old, _ = edit.changes[0]
    member = layout.regions.index(old)
    selected = layout.members(edit.spec)
    axis = "XYZ"[layout.width]
    for row in review.report.get("rows", []):
        if (row.get("status") != "pass" or row.get("inherited")
                or any(row.get(k) != v for k, v in edit.spec.items())):
            continue
        fresh = row.get("section_reading")
        if not isinstance(fresh, dict) or fresh.get("axis") != axis:
            return
        spans = fresh.get("spans_mm")
        if isinstance(spans, list) and len(spans) == len(selected) and member in selected:
            return [axis, member+1, list(old[layout.width]), spans[selected.index(member)]]


def _changed_section(values):
    if not isinstance(values, list) or len(values) != 4:
        return ""
    axis, member, before, after = values
    if (axis not in ("X", "Y", "Z") or type(member) is not int or not 1 <= member <= 8
            or not all(isinstance(span, list) and len(span) == 2 and all(
                type(v) in (float, int) and abs(v) <= 1e7 for v in span) and span[0] < span[1]
                for span in (before, after))):
        return ""
    a, b = (hi-lo for lo, hi in (before, after))
    if abs(b-a) <= 1e-6:
        a, b = sum(before)/2, sum(after)/2
        label = _say(f"第 {member} 处 {axis} 中心", f"Cut {member} center on {axis}")
    else:
        label = _say(f"第 {member} 处 {axis} 向宽度", f"Cut {member} width along {axis}")
    if f"{a:.8g}" == f"{b:.8g}":
        return ""
    return f"{label} {a:.8g} → {b:.8g} mm"


def _section_lines(report):
    """One live observation for the latest change, without implying overall success."""
    from ui.report_state import report_rows
    for row, status in report_rows(report):
        if status != "pass" or row.get("kind") != "cut_section" or row.get("inherited") or "station" in row:
            continue
        data = row.get("section_reading")
        if not isinstance(data, dict) or data.get("axis") not in ("X", "Y", "Z"):
            continue
        spans = data.get("spans_mm")
        if (not isinstance(spans, list) or not 1 <= len(spans) <= 6 or not all(
                isinstance(s, list) and len(s) == 2 and all(type(v) in (float, int) and abs(v) <= 1e7 for v in s)
                and s[0] < s[1] for s in spans)):
            continue
        axis = data["axis"]
        widths = "、".join(f"{b-a:.8g}" for a, b in spans)
        if "positions" in row:
            values = "、".join(f"{a:.8g}–{b:.8g}" for a, b in spans)
            lines = [_say(f"{axis} 范围 {values} mm", f"{axis} intervals {values} mm")]
            if "width" in row or row.get("equal"):
                lines.append(_say(f"有效宽度 {widths} mm", f"Effective widths {widths} mm"))
            return lines
        return [_say(f"{axis} 向有效宽度 {widths} mm", f"Effective widths along {axis} {widths} mm")]
    return []


def document_lines(live, report):
    """Read a verified target's live shape snapshot, never its requested values."""
    from ui.report_state import summarize_report
    if (not isinstance(live, dict) or not live.get("identity") or not live.get("target")
            or not isinstance(report, dict) or live["target"] != report.get("target")):
        return []
    state = summarize_report(report)["state"]
    if state != "verified":
        return _section_lines(report) if state == "partial" else []
    snapshot = live.get("snapshot")
    if not isinstance(snapshot, dict):
        return []
    bounds = snapshot.get("bounds")
    lines = []
    if isinstance(bounds, dict) and all(
            isinstance(bounds.get(k), (list, tuple)) and len(bounds[k]) == 2 and
            all(type(x) in (int, float) and abs(x) < 1e15 for x in bounds[k]) and bounds[k][0] < bounds[k][1]
            for k in "XYZ"):
        size = " × ".join(f"{bounds[k][1]-bounds[k][0]:.6g}" for k in "XYZ")
        lines.append(t("intent_observed_size", size=size))
    holes = snapshot.get("holes")
    if (snapshot.get("unsupported") == [] and isinstance(holes, list) and holes
            and len(holes) == snapshot.get("hole_count") and all(isinstance(h, dict) for h in holes)
            and any(r.get("kind") == "bore_group" for r in report["rows"])):
        through = sum(h.get("through") is True for h in holes)
        if through == len(holes):
            lines.append(_say(f"检测到 {through} 个通孔", f"Through holes detected  {through}"))
    return lines + _section_lines(report)


def rollback_reason(report):
    """Explain the rejected candidate without describing it as the restored part."""
    from ui.report_state import report_rows, summarize_report
    if summarize_report(report)["state"] != "restored":
        return []
    issues = [(row.get("kind"), status) for row, status in report_rows(report) if status != "pass"]
    if ("preserve", "fail") in issues:
        reason = _say(*_ISSUES["protected_change"])
    elif any(status == "fail" for _, status in issues):
        reason = _say("试改的实测结果与要求不符", "The edited shape missed a requested measurement")
    elif ("preserve", "unknown") in issues:
        reason = _say("无法确认其余部分保持不变", "Could not confirm the rest of the model was unchanged")
    elif issues:
        reason = _say("有些要求还无法核实", "Some requirements could not be verified")
    else:
        return []
    return [(_say("发现", "Found"), reason)]


def step_rows(steps):
    """Project a bounded local transcript. Decode known fields again on history restore."""
    rows = []
    for step in steps[:25] if isinstance(steps, list) else ():
        if not isinstance(step, dict):
            continue
        kind = step.get("kind")
        if kind == "plan":
            checks = step.get("checks")
            if not isinstance(checks, list):
                continue
            names = [_say(*_CHECKS[k]) for k in checks[:3] if type(k) is str and k in _CHECKS]
            if not names:
                continue
            label = _say("计划", "Plan")
            text = _say("试建后检查", "Build, then check ") + _say("、", ", ").join(names)
        elif kind == "replan":
            label = _say("换方案", "Replan")
            text = _say("原方案无法执行，换一种方法重新设计", "The plan could not run. Trying another construction.")
        elif kind in ("build", "retry"):
            label = _say("建模", "Build") if kind == "build" else _say("再试", "Retry")
            text = _describe(step.get("actions")) or _say("试建几何形体", "Try building the shape")
        elif kind in ("miss", "recheck", "preflight", "reject"):
            issue = step.get("issue")
            if not isinstance(issue, str) or issue not in _ISSUES or issue in ("checked", "observed", "built"):
                continue
            label = (_say("预检", "Preflight") if kind == "preflight" else _say("复测", "Recheck")
                     if kind == "recheck" else _say("发现", "Found"))
            text = _say(*_ISSUES[issue])
            if kind == "preflight" and issue == "span_bounds":
                text = span_warning(step) or text
            span = step.get("barrier")
            if (kind in ("miss", "recheck") and issue in ("blocked", "obstructed")
                    and isinstance(span, list) and len(span) == 2
                    and span[0] in ("+X", "-X", "+Y", "-Y", "+Z", "-Z")
                    and type(span[1]) in (int, float) and 0 < span[1] < 1e12):
                text = _say(f"{span[0]} 方向有 {span[1]:.6g} mm 材料阻挡",
                            f"{span[1]:.6g} mm of material blocks {span[0]}")
        elif kind == "resize":
            label = _say("调整", "Change")
            text = _change(step.get("change"), "section" if step.get("section") is True else "")
        elif kind in ("recess", "through"):
            label = _say("调整", "Change")
            text = (_say("沿用原造型，改按有背壁的凹腔检查", "Keep the shape and check for a backed recess")
                    if kind == "recess" else
                    _say("沿用原造型，重新指定贯通方向", "Keep the shape and revise the passage direction"))
        elif kind == "discarded":
            label, text = _say("试改", "Trial"), _say("本地试改未通过检查，未采用", "Local trial not accepted")
        elif kind == "edit":
            fields = step.get("fields")
            label, text = _say("建模", "Build"), _say("已更新文档中的几何形体", "Edited the document geometry")
            if isinstance(fields, list) and "holes" in fields:
                label, text = _say("核对", "Check"), _say("本步已对照孔参数", "Compared the specified bore parameters")
            elif isinstance(fields, list) and "size" in fields:
                label, text = _say("核对", "Check"), _say("本步已对照外形尺寸", "Compared the specified dimensions")
        elif kind == "inspect":
            label, text = _say("检查", "Inspect"), _say("读取当前实体的测量结果", "Read measurements from the model")
        elif kind == "more":
            label, text = _say("后续", "More"), _say("更多操作可在执行记录中查看", "See Activity for further steps")
        else:
            continue
        if kind in ("resize", "retry") and step.get("discarded") is True:
            label = _say("试改", "Trial")
            text += _say("，未采用", " (discarded)")
        if text:
            rows.append((label, text))
    return rows


def recap(data, measurements=(), *, past=False, published=False, steps_shown=False):
    """Compact public actions and observations. Never promotes a verification state."""
    data = data if isinstance(data, dict) else {}
    actions = _describe(data.get("actions"))
    finding = data.get("finding")
    retried = data.get("retried") is True and data.get("edited") is True and finding
    rows = []
    change = _change(data.get("change"), finding) if retried else ""
    updated = (_changed_section(data.get("section_delta")) if
               published and not past and not finding and measurements and data.get("edited") is True else "")
    trail = step_rows(data.get("steps"))
    if trail and not steps_shown:
        rows.extend(trail)
    if updated:
        rows.append((_say("调整", "Change"), updated))
    elif not trail and published and (not retried or change) and actions:
        rows.append((_say("建模", "Build") if not past else _say("上次", "Earlier"), actions))
    if not trail and isinstance(finding, str) and finding in _ISSUES:
        rows.append((_say("发现", "Found"), _say(*_ISSUES[finding])))
        if retried and published:
            if change:
                rows.append((_say("调整", "Change"), change))
            else:
                label = "重建" if data.get("measured_miss") is True else "再试"
                rows.append((_say(label, "Retry"), actions or _say("已更新模型", "Updated the model")))
    if measurements and published and not past:
        again = updated or retried and data.get("measured_miss") is True
        rows.append((_say("复测", "Recheck") if again else _say("实测", "Measured"), "\n".join(measurements)))
    return rows


def _row_color(label, colors):
    if label in ("发现", "预检", "试改", "Found", "Trial", "Preflight"):
        return colors.token_warn
    if label in ("实测", "复测", "Measured", "Recheck"):
        return colors.button_primary
    return colors.status_idle


def _value_html(value):
    return escape(value).replace("\n", "<br>")


def group_preflights(rows):
    """Group identical adjacent observations on display, retaining every event in history."""
    from itertools import groupby

    result = []
    for row, group in groupby(rows):
        same = list(group)
        if row[0] == _say("预检", "Preflight") and len(same) > 1:
            count = _say(f"（{len(same)} 次）", f" ({len(same)} times)")
            result.append((row[0], row[1] + count))
        else:
            result.extend(same)
    return result


def trail_html(rows, colors, index, collapsed):
    """Only host events appear in this disclosure. The outcome stays outside."""
    label = escape(t("chat_trail"))
    action = escape(t("chat_unfold" if collapsed else "chat_fold"))
    target = f'href="trail:{index}"'
    color = colors.status_idle
    width = 44 if current_lang() == "zh" else 78
    count = _say(f"{len(rows)} 步", f"{len(rows)} step" if len(rows) == 1 else f"{len(rows)} steps")
    parts = ['<table width="100%" cellpadding="0" cellspacing="0"><tr>',
             '<td colspan="3" style="padding:13px 0 7px 0;font-size:13px">',
             f'<a {target} style="color:{colors.text};text-decoration:none">{"&nbsp;" * 6}<b>{label}</b></a>',
             f'<a {target} style="color:{color};text-decoration:none">&nbsp; · &nbsp;{count}'
             f'&nbsp;&nbsp;&nbsp;{action}</a></td></tr>']
    if not collapsed:
        rows = group_preflights(rows)
        for i, (label, text) in enumerate(rows):
            accent = _row_color(label, colors)
            bottom = 10 if i == len(rows)-1 else 5
            parts.append(f'<tr><td width="22"></td><td width="{width}" valign="top" '
                         f'style="padding:5px 4px {bottom}px 0;color:{accent};font-size:13px">'
                         f'<b>{escape(label)}</b></td><td valign="top" '
                         f'style="padding:5px 2px {bottom}px 0;color:{colors.tool_text};font-size:13px">'
                         f'{_value_html(text)}</td></tr>')
    return "".join(parts) + "</table>"


def recap_html(rows, colors):
    """The measured outcome has its own surface, independent of the disclosure."""
    if not rows:
        return ""
    parts = ['<table width="100%" cellpadding="0" cellspacing="0">']
    width = 60 if current_lang() == "zh" else 100
    lines = [(label if i == 0 else "", line) for label, value in rows for i, line in enumerate(value.split("\n"))]
    for i, (label, value) in enumerate(lines):
        accent = _row_color(label, colors)
        top = 14 if i == 0 else 2
        bottom = 14 if i == len(lines)-1 else 2
        parts.append(f'<tr><td width="{width}" valign="top" '
                     f'style="padding:{top}px 6px {bottom}px 12px;color:{accent}">'
                     f'<b>{escape(label)}</b></td>'
                     f'<td style="padding:{top}px 10px {bottom}px 0;color:{colors.text}">'
                     f'{_value_html(value)}</td></tr>')
    return "".join(parts) + "</table>"
