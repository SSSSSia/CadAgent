"""Versioned design targets with fresh evidence after every edit."""

from __future__ import annotations

import json
import re

from agent.request_scope import requests_edit, read_only, view_only
from agent.design_state import (
    adding_features, bare, current_shape, merge_targets, previous_constraints, remove_targets,
    same_output, to_state,
)
from core.bore_edit import single_bore_edit
from core.requirement_coverage import explicit_group_edit
from core.design_requirements import (
    EXTRACTION_PROMPT, DesignRequirements, classify_revision, ground_requirements,
    preserved_bore_references, preserves_center,
)

# A dimension-only description is also a common first message. Avoid treating
# numeric references to earlier calls, options or files as geometry.
_DIMENSION = re.compile(
    r"长|宽|高|[厚径]|[孔槽]|尺寸|[xyz]\s*=|[øφ⌀×]|[0-9]\s*(?:mm|cm|毫米|厘米|x\s*\d)", re.I
)
_QUERY = re.compile(
    r"怎么|如何|为什么|检查|确认|查询|核对|验证|测量|报告|截图|导出|[?？]|\b(?:why|how|verify|measure|check|export)\b",
    re.I,
)


def needs_review(text):
    from core.section_requirements import parse
    from core.section_change import relative_edit
    if read_only(text) or view_only(text):
        return False
    if parse(text) or relative_edit(text):
        return True
    if not re.search(r"\d", text):
        return False
    return requests_edit(text) or bool(_DIMENSION.search(text) and not _QUERY.search(text))


def _baseline_bores(text, baseline):
    """An unchanged but already incorrect hole inventory cannot satisfy a count."""
    snapshot = (baseline or {}).get("snapshot", {})
    holes = snapshot.get("holes")
    for _, source, count, passage in preserved_bore_references(text):
        if holes is None or snapshot.get("unsupported") or any(h.get("through") is None for h in holes):
            status, measured = "unknown", "无法确认修改前的孔数或贯穿状态"
        else:
            actual = sum(passage is None or h["through"] is passage for h in holes)
            matches = actual == count if count else actual > 0
            status = "pass" if matches else "fail"
            name = {True: "通孔", False: "盲孔", None: "圆柱孔"}[passage]
            measured = f"修改前有 {actual} 个{name}，要求 {count or '至少 1'} 个"
        yield dict(kind="preserve", source=source, status=status, measured=measured)


class DesignReview:
    def __init__(self, text, measure, *, capture=None, previous=None, inspection=False):
        self.text = text
        self.measure = measure
        self.capture = capture
        self.inspection = inspection
        self.target = None
        self.report = None
        self.repairs = 0
        self.revision = (previous or {}).get("revision", 0) + int(not inspection)
        self.conflict = False
        self.baseline = None
        self.live = None
        self.inherited = []
        self.preserve = False
        self.rejected = None
        self.restoration_failed = False
        self.edit_regions = None
        self.edit_record = None
        self.local_changes = None
        self.creation_record = None
        self.creation_uid = None
        self.section_trial_used = False
        self._spatial_points = ()
        self._original = None
        mode = classify_revision(text) if not inspection else "other"
        if mode in ("edit", "preserve") and (previous or mode == "preserve"):
            self.preserve = mode == "preserve"
            try:
                # Resolve the active document by its own identity even if a
                # saved file opened under a new document name.
                name = previous["target"].partition(".")[2] if previous else ""
                self.live = self.baseline = capture("." + name if name else "")
                if previous:
                    self.conflict = not same_output(previous, self.live)
                    self.inherited = previous_constraints(previous)
            except Exception:
                self.conflict = True
        elif mode == "edit" and capture:
            # A reopened model can be the first request of a new chat. Bind
            # a unique live output, never infer prior constraints from a name.
            try:
                self.live = self.baseline = capture("")
            except Exception:
                # No unique active output. Never adopt a different document.
                self.conflict = True
        initial = ground_requirements(text)
        self.collecting = initial.incomplete
        self._set_targets(initial)

    def bind_regions(self, regions):
        """Freeze a user boundary and the active output before any network call."""
        from agent.feature_model import editor_state
        try:
            if self.conflict:
                return False
            current = self.live or self.capture("")
            doc, label, _ = current_shape(current["target"])
            state = editor_state(doc)
            if not state or state["target"] != label or state["identity"] != current["identity"]:
                return False
            self.baseline = self.live = current
            self.edit_regions = regions
            self.edit_record = state["record"]
            return True
        except Exception:
            return False

    def _set_targets(self, proposed):
        from core.projection_edit import projection_change
        self.projection = None
        self.section_edit = self.section_stop = None
        self.bore_resize = None
        revision = projection_change(self.text) if self.preserve and self.baseline and not self.conflict else None
        if revision:
            from agent.projection_edit import reference, updated_material
            try:
                original = current_shape(self.baseline["target"])[2]
                self.projection = reference(original, revision)
                self.inherited = updated_material(self.inherited, original, self.projection, self.text)
                target = self.projection.target()
            except Exception:
                # Never reinterpret a failed local reference as a request
                # to resize the whole stock or to move its origin.
                target = dict(kind="unknown")
            proposed = DesignRequirements(json.dumps([dict(target, source=self.text)], ensure_ascii=False))
            self.collecting = False
        if self.preserve and self.baseline:
            group = explicit_group_edit(self.text, self.baseline["snapshot"])
            if group:
                proposed = DesignRequirements(json.dumps([group], ensure_ascii=False))
                self.collecting = False
        edit = single_bore_edit(self.text)
        if edit and self.baseline:
            snapshot = self.baseline["snapshot"]
            holes = snapshot.get("holes", [])
            matches = [i for i, h in enumerate(holes)
                       if "through" not in edit or h.get("through") is edit["through"]]
            if snapshot.get("unsupported") or len(matches) != 1:
                # Never infer which original bore the user meant from the edited result.
                proposed = DesignRequirements(json.dumps([dict(kind="unknown", source=self.text)]))
            else:
                self.bore_resize = (matches[0], "depth" if "depth" in edit else "diameter")
        from core.section_change import Authority, authority, relative_edit
        relative = relative_edit(self.text) if not self.inspection else None
        if relative:
            from core.section_checks import select_along
            self.collecting = False
            try:
                if self.conflict or not self.baseline:
                    raise ValueError
                original = current_shape(self.baseline["target"])[2]
                target = relative.target(select_along(original, relative.axis))
                proposed = DesignRequirements(json.dumps([dict(target, source=self.text)], ensure_ascii=False))
            except Exception:
                self.section_stop = "section_scope"
                proposed = DesignRequirements(json.dumps([dict(kind="unknown", source=self.text)]))
        self.changes = [bare(row) for row in proposed.rows]
        if (self.baseline and not self.conflict and len(self.changes) == 1
                and self.changes[0]["kind"] == "cut_section" and not adding_features(self.text)):
            from agent.section_edit import Stop, reference, updated_material
            spec = self.changes[0]
            permission = Authority(explicit_anchor=True) if relative else authority(self.text, spec)
            if self.preserve or permission:
                self.preserve = True
                try:
                    original = current_shape(self.baseline["target"])[2]
                    revision = reference(original, spec, permission)
                    self.inherited = updated_material(self.inherited, revision, self.text)
                    self.section_edit = revision
                except Stop as exc:
                    self.section_stop = str(exc)
                except Exception:
                    self.section_stop = "section_scope"
        self.requirements = merge_targets(self.inherited, proposed.rows, self.text)
        self.operation = "insert" if adding_features(self.text) else "modify"
        removed = remove_targets(self.text, self.inherited) if self.baseline else None
        if removed:
            retained, selector = removed
            self.operation = "remove"
            self.changes = [selector]
            self.requirements = DesignRequirements(json.dumps(retained, ensure_ascii=False))
            self.collecting = False
            self.preserve = True
        elif not proposed.rows and self.baseline:
            # The prior dimensions alone cannot establish that an unnamed
            # feature was added, removed or modified.
            self.requirements = DesignRequirements(json.dumps(
                [*self.inherited, {"kind": "unknown", "source": self.text}], ensure_ascii=False))
        self._original = None
        if self.preserve and self.baseline and self.changes and all(
                s["kind"] == "bore_group" for s in self.changes):
            try:
                self._original = current_shape(self.baseline["target"])[2].copy()
            except Exception:
                # An unavailable reference is reported as unknown, never
                # silently substituted with the post-edit document.
                self._original = False

    def assign_spatial_points(self, request) -> bool:
        """Avoid extracting already required spatial coordinates as unrelated lengths."""
        if (not self.collecting or self._spatial_points or self.text != request or self.inspection
                or self.baseline or self.live or self.inherited or self.preserve or self.conflict):
            return False
        from core.design_intent import spatial_point_spans

        self._spatial_points = spatial_point_spans(request)
        if self._spatial_points:
            proposed = ground_requirements(request, spatial_points=self._spatial_points)
            self.collecting = proposed.incomplete
            self._set_targets(proposed)
        return bool(self._spatial_points)

    def extraction_messages(self):
        return [
            {"role": "system", "content": EXTRACTION_PROMPT},
            {"role": "user", "content": self.text},
        ]

    def accept_proposal(self, reply):
        if not self.collecting:
            return
        self._set_targets(ground_requirements(self.text, reply, spatial_points=self._spatial_points))
        self.collecting = False

    def steer(self, text):
        """Local corrections from the user may supersede a single named dimension."""
        self.revision += 1
        self.report = self.rejected = None
        if classify_revision(text) == "replace":
            self.inherited = []
            self.preserve = False
            self.baseline = self.live = self.target = self.report = None
        else:
            self.inherited = [dict(s, inherited=True) for s in self.requirements.rows]
            if self.live:
                self.baseline = self.live
                self.preserve = classify_revision(text) == "preserve"
        self.text = text
        self._spatial_points = ()
        proposed = ground_requirements(text)
        self.collecting = proposed.incomplete
        self._set_targets(proposed)
        self.repairs = 0
        self.refresh()

    def on_edit(self, target):
        self.rejected = None
        self.target = target
        self.live = self._snapshot(target)
        self.refresh()

    def _snapshot(self, target):
        if self.capture and target:
            try:
                return self.capture(target)
            except Exception:
                pass
        return None

    def _compare(self, target, latest=None, *, preview=None):
        targets = self.requirements.rows
        specs = [bare(s) for s in targets if s["kind"] != "unknown"]
        label = target
        why = "未能定位当前输出对象"
        measured = []
        if preview is not None:
            from core.design_checks import measure_requirements
            measured = measure_requirements(preview, specs)
        elif specs and self.measure and target:
            try:
                label, measured = self.measure(target, specs)
                if len(measured) != len(specs):
                    raise ValueError("Missing measurements")
            except Exception as exc:
                why = f"无法读取可验证的实体（{type(exc).__name__}）"
                measured = []
        results = iter(measured)
        rows = []
        for spec in targets:
            if spec["kind"] == "unknown":
                item = {"status": "unknown", "measured": "原文未能对应到明确的几何约束"}
            else:
                item = next(results, {"status": "unknown", "measured": why, "evidence_error": "unavailable"})
            rows.append({**spec, **item})
        # A correction arriving before the first successful edit has no
        # snapshot yet. Its explicit references must still remain unverified.
        if self.preserve or classify_revision(self.text) == "preserve":
            rows.extend(_baseline_bores(self.text, self.baseline))
        if self.section_edit or self.projection:
            try:
                actual = preview if preview is not None else current_shape(target)[2]
            except Exception:
                actual = None
            rows.append((self.section_edit or self.projection).evidence(actual))
        elif self.preserve and self.baseline:
            from core.design_preservation import compare_bore_material, compare_preserved
            if latest:
                rows.extend(compare_preserved(self.baseline["snapshot"], latest["snapshot"],
                                              self.changes, operation=self.operation,
                                              bore_resize=self.bore_resize,
                                              lock_center=preserves_center(self.text)))
                if self._original is not None and all(r["status"] == "pass" for r in rows):
                    try:
                        shape = preview if preview is not None else current_shape(target)[2]
                        rows.append(compare_bore_material(self._original, shape, self.baseline["snapshot"],
                                                          latest["snapshot"]))
                    except Exception:
                        rows.append(dict(kind="preserve", source="材料差集", status="unknown", measured=why,
                                         evidence_error="unavailable"))
            else:
                rows.append(dict(kind="preserve", source="保持原有特征", status="unknown", measured=why))
        return {"target": label, "revision": self.revision, "rows": rows}

    def preview_matches(self, shape):
        """Check a local proposal before opening a transaction. Never store it as live evidence."""
        from core.design_preservation import snapshot_shape
        from core.requirement_coverage import stock_kind

        snapshot = snapshot_shape(shape)
        change = self.changes[0]
        if change["kind"] == "extent" and stock_kind(snapshot) != stock_kind(self.baseline["snapshot"]):
            return False
        rows = self._compare(self.baseline["target"], {"snapshot": snapshot}, preview=shape)["rows"]
        return bool(rows) and all(r.get("measured") and r["status"] == "pass" for r in rows)

    def refresh(self):
        if self.target is not None:
            self.report = self._compare(self.target, self.live)

    @property
    def requires_sections(self):
        return any(r["kind"] == "cut_section" for r in self.requirements.rows)

    @property
    def guarded(self):
        return not self.inspection and bool(self.baseline or self.repairs and self.live)

    def can_edit(self, doc_name):
        if self.conflict or self.restoration_failed:
            return False
        if self.live:
            target = self.live["target"]
            if target.partition(".")[0] != doc_name or not same_output(self.live, self._snapshot(target)):
                self.conflict = True
                return False
        return True

    def candidate(self, target, *, lost_binding=False):
        """Evaluate before FreeCAD commits, without publishing a tentative shape."""
        latest = self._snapshot(target)
        report = self._compare(target, latest)
        if not latest:
            report["rows"].append(dict(kind="preserve", source="目标对象版本", status="unknown",
                                       measured="无法确认候选对象身份"))
        elif self.baseline and (not latest.get("identity")
                                or latest["identity"] != self.baseline.get("identity")):
            report["rows"].append(dict(kind="preserve", source="目标对象版本", status="fail",
                                       measured="候选对象与修改前的文档或对象身份不一致"))
        elif lost_binding:
            report["rows"].append(dict(kind="preserve", source="保留可编辑的参数关系", status="fail",
                                       measured="脚本覆盖了特征图或使实体与原图不一致。请使用 apply_features。"))
        if not report["rows"] or any(r["status"] != "pass" for r in report["rows"]):
            return report
        return None

    def rolled_back(self, report, error):
        restored = not error and self.live and same_output(self.live, self._snapshot(self.live["target"]))
        self.restoration_failed = not restored
        self.report = self.rejected = dict(report, restored=bool(restored), restore_failed=not restored)

    def accepted_state(self):
        if not self.inspection and self.target and self.live:
            return to_state(self.revision, self.requirements.rows, self.live)
        return {}

    def context(self):
        rows = self.report["rows"] if self.report else self.requirements.rows
        # Raw quotes are already in the user message. Keep only trusted fields
        # in system context, never arbitrary model text from extraction.
        evidence = [{k: v for k, v in r.items() if k not in ("source", "section_reading")} for r in rows]
        repair = ""
        if self.edit_regions:
            repair = ("Only one successful apply_features changes patch on the active model is allowed. "
                      "The host checks both material differences within these world mm bounds: "
                      + json.dumps(self.edit_regions) + " ")
        if self.inspection:
            return ("\nREAD ONLY. Use verify_geometry on the requested document. Compare all "
                    "original targets. Do not edit the document.\n" + json.dumps(evidence, ensure_ascii=False))
        if self.guarded:
            repair += ("A protected edit must satisfy the targets in one transaction. "
                      "Use the previous geometry and preserve unrelated features. ")
            if self.operation == "remove":
                repair += "Remove this previous feature only: " + json.dumps(self.changes)
        if self.rejected:
            repair += "Measurements below describe a rejected candidate. Read the restored document. "
        elif self.report and rows and all(r.get("status") == "pass" for r in rows):
            repair += ("The host already measured all listed targets on the current result. "
                       "If no other work was requested, finish now without repeating verification. ")
        if self.repairs and any(r.get("status") == "fail" for r in rows):
            repair += (
                "The last completion was rejected. Use apply_features or execute_code to correct the failed "
                "requirements using the previous geometry. Preserve all passed features. "
            )
        return (
            "\nUSER DESIGN TARGETS (mm, mm3). Derived before modeling. Keep these targets fixed. "
            "Each measured status is for the current output only. Intermediate steps may be incomplete. "
            "Fix discrepancies locally and preserve satisfied requirements. "
            "Unknown means unverified. Never claim verification of unmeasured features.\n"
            + repair
            + json.dumps(evidence, ensure_ascii=False, separators=(",", ":"))
        )

    def decision(self):
        """Compare the live document again just before accepting a final answer."""
        # A dimension-only request may have no explicit edit verb. If the
        # agent merely replies, never substitute an existing active object.
        if self.target is None:
            self.target = ""
        latest = self._snapshot(self.target)
        self.report = self._compare(self.target, latest)
        if self.target and (self.report["target"] != self.target or
                            self.capture and not same_output(self.live, latest)):
            self.report["rows"].append(dict(kind="preserve", source="目标对象版本", status="unknown",
                                            measured="测量后对象或几何已变化", evidence_error="stale"))
        if any(r["status"] == "fail" for r in self.report["rows"]):
            return "fail"
        if not self.report["rows"] or any(r["status"] != "pass" for r in self.report["rows"]):
            return "unknown"
        return "pass"
