"""Plain-language progress for the live turn. No reasoning or tool text is parsed."""
from __future__ import annotations

from html import escape

from agent.build_events import Build
from agent.verification import GeometryResult
from ui.strings import current_lang, t


def _say(zh, en):
    return zh if current_lang() == "zh" else en


_PHASE = {
    "start": ("正在理解你的要求", "Reading your request"),
    "design": ("正在构思造型", "Planning the shape"),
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
    "no_floor": ("凹腔底部此处余料为 0 mm", "No material below the recess at this point"),
    "no_back": ("凹腔背面此处余料为 0 mm", "No material behind the recess at this point"),
    "bodies": ("实测实体数量与方案不符", "The solid count differed from the plan"),
    "separate": ("两处测点在不同实体上", "The two points belonged to separate solids"),
    "obstructed": ("通道未通过净空检查", "The passage failed a clearance check"),
    "blocked": ("开口方向仍有材料阻挡", "Material still blocked the opening"),
    "uncertain": ("现有测量无法确认这版造型", "Measurements were inconclusive"),
    "section": ("切削后的实际截面与要求不符", "The finished cut missed a section requirement"),
    "mismatch": ("实测结果与方案有偏差", "The measured shape differed from the plan"),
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
    "protected_change": ("修改影响了需要保留的部分", "A change affected a protected area"),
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
        if info.get("operation") == "attach":
            return "placement"
        code = info.get("code")
        if info.get("stage") == "preflight":
            conflict = info.get("conflict")
            if conflict in ("gap", "bounds", "passage"):
                return conflict
            if code == "empty_cut":
                return "out_of_reach"
            if code == "disconnected_join":
                return "seat" if info.get("operation") == "add_arch" else "gap"
        if code in ("disconnected_join", "backing_removed", "empty_cut", "invalid_solid", "invalid_intent",
                    "clearance_refilled", "protected_change", "target_mismatch"):
            return code
    return {"apply_features": "proposal", "capture_view": "view", "verify_geometry": "check"}.get(name, "failed")


class TurnProgress:
    """One previous observation and one causal retry, never a running log of calls."""

    def __init__(self):
        self.phase = "start"
        self.observation = self.finding = ""
        self.measured_miss = False
        self.attempt = self.rejected = self.committed = None
        self.retry = self.rechecked = self.updated = False

    def request(self, *, design=False, dimensions=False):
        self.phase = ("adapt" if self.finding and not self.updated else "review"
                      if self.observation else "design" if design else "dimension" if dimensions else "start")

    def preparing(self, name):
        # The service has started proposing a call. Nothing has run yet.
        if name in _EDITS:
            self.phase = "draft"
        elif name == "verify_geometry":
            self.phase = "prepare_check"

    def start(self, name):
        self.attempt = None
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
        elif stage == "build":
            self.phase = "retry" if self.finding else "build"
        elif stage == "measure":
            self.phase = "recheck" if self.measured_miss else "measure"
            self.rechecked = self.measured_miss
        elif stage == "miss" and detail in _ISSUES:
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
                issue = _issue(name, result)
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
        elif isinstance(result, GeometryResult) and result.edited and name in _EDITS:
            self.committed = self.attempt
            self.updated = True
            self.retry = bool(self.finding)
            self.observation = "built"
        else:
            self.observation = status if status in ("checked", "observed") else "returned"

    def live(self):
        detail = _say(*_ISSUES[self.observation]) if self.observation else ""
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
        reason = _say("试改影响了要求保留的部分", "The edit also changed a protected part of the model")
    elif any(status == "fail" for _, status in issues):
        reason = _say("试改的实测结果与要求不符", "The edited shape missed a requested measurement")
    elif ("preserve", "unknown") in issues:
        reason = _say("无法确认其余部分保持不变", "Could not confirm the rest of the model was unchanged")
    elif issues:
        reason = _say("有些要求还无法核实", "Some requirements could not be verified")
    else:
        return []
    return [(_say("发现", "Found"), reason)]


def recap(data, measurements=(), *, past=False, published=False):
    """Compact public actions and observations. Never promotes a verification state."""
    data = data if isinstance(data, dict) else {}
    actions = _describe(data.get("actions"))
    finding = data.get("finding")
    retried = data.get("retried") is True and data.get("edited") is True and finding
    rows = []
    change = _change(data.get("change"), finding) if retried else ""
    updated = (_changed_section(data.get("section_delta")) if
               published and not past and not finding and measurements and data.get("edited") is True else "")
    if updated:
        rows.append((_say("调整", "Change"), updated))
    elif published and (not retried or change) and actions:
        rows.append((_say("建模", "Build") if not past else _say("上次", "Earlier"), actions))
    if isinstance(finding, str) and finding in _ISSUES:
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


def recap_html(rows, colors):
    """QTextBrowser supports table cells, but not flex, grid or rounded corners."""
    if not rows:
        return ""
    parts = ['<table width="100%" cellpadding="0" cellspacing="0">']
    width = 44 if current_lang() == "zh" else 78
    for label, value in rows:
        parts.append(f'<tr><td valign="top" width="{width}" style="padding:4px 8px 4px 0;color:{colors.status_idle}">'
                     f'<b>{escape(label)}</b></td><td style="padding:4px 0;color:{colors.text}">'
                     f'{escape(value).replace(chr(10), "<br>")}</td></tr>')
    return "".join(parts) + "</table>"
