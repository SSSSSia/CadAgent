"""Tests for quality gate integration in agent/tools.py.

Verifies that quality check exceptions return FAIL (not OK) and that
normal quality reports are correctly forwarded.
"""
from __future__ import annotations

import json
from unittest.mock import MagicMock

from tests.helpers import load_tools_module


# ---------------------------------------------------------------------------
# Mock FreeCAD and Part before loading tools.py
# ---------------------------------------------------------------------------

def _load_tools():
    """Load tools module with mocked FreeCAD/Part in sys.modules."""
    return load_tools_module()


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestQualityCheckCrashReturnsFail:
    """When analyze_document_quality crashes, result must be FAIL."""

    def _run_with_quality_fn(self, tools, mock_fc, quality_fn):
        """Execute _tool_execute_code with a patched quality function."""
        import core.quality as quality_mod
        original_fn = quality_mod.analyze_document_quality
        quality_mod.analyze_document_quality = quality_fn
        try:
            mock_shape = MagicMock()
            mock_shape.isNull.return_value = False
            mock_obj = MagicMock()
            mock_obj.Shape = mock_shape
            mock_doc = MagicMock()
            mock_doc.Objects = [mock_obj]
            mock_fc.ActiveDocument = mock_doc

            args = json.dumps({"code": "x = 1"})
            return tools._tool_execute_code(args)
        finally:
            quality_mod.analyze_document_quality = original_fn

    def test_quality_crash_returns_fail(self):
        tools, mock_fc, _ = _load_tools()
        result = self._run_with_quality_fn(
            tools, mock_fc,
            lambda doc, assembly_mode=False: (_ for _ in ()).throw(
                RuntimeError("quality check exploded")
            ),
        )
        assert result.startswith("FAIL:")
        assert "quality check crashed" in result

    def test_normal_quality_pass_returns_ok(self):
        tools, mock_fc, _ = _load_tools()
        from core.quality import QualityReport
        passing_report = QualityReport(
            passed=True, severity="ok", issues=[],
            summary="Quality check PASSED for 'Test'.",
        )
        result = self._run_with_quality_fn(
            tools, mock_fc,
            lambda doc, assembly_mode=False: passing_report,
        )
        assert result.startswith("OK:")
        assert "PASSED" in result

    def test_normal_quality_fail_returns_fail(self):
        tools, mock_fc, _ = _load_tools()
        from core.quality import QualityReport, QualityIssue
        failing_report = QualityReport(
            passed=False, severity="fail",
            issues=[QualityIssue(
                code="NO_SOLID", severity="fail",
                message="No solid components.",
            )],
            summary="Quality check FAILED: No solid components.",
        )
        result = self._run_with_quality_fn(
            tools, mock_fc,
            lambda doc, assembly_mode=False: failing_report,
        )
        assert result.startswith("FAIL:")
        assert "No solid components" in result


class TestAutoFixResultPrefix:
    """S1-A1: _attempt_auto_fix result headers must reflect quality outcome."""

    def _run_auto_fix(self, quality_fn, fixed_code="x = 1"):
        """Drive _attempt_auto_fix with snapshot/quality patched.

        Patches: core.snapshot restore/take (no real FreeCAD), sys.modules
        FreeCAD (for _clean_stale_namespace_vars's import), and the quality
        analyzer. Returns (result_string, take_calls).
        """
        import core.snapshot as snapshot_mod
        import core.quality as quality_mod
        from tests.helpers import install_sys_modules, restore_sys_modules

        tools, mock_fc, _ = _load_tools()
        mock_doc = MagicMock()
        mock_doc.Objects = []
        mock_fc.ActiveDocument = mock_doc

        tools.clear_persistent_vars()
        take_calls = []
        orig_restore = snapshot_mod.restore_latest_snapshot
        orig_take = snapshot_mod.take_snapshot
        orig_quality = quality_mod.analyze_document_quality
        snapshot_mod.restore_latest_snapshot = lambda: "SUCCESS: Document restored."
        snapshot_mod.take_snapshot = lambda: take_calls.append(1)
        quality_mod.analyze_document_quality = quality_fn
        saved = install_sys_modules({"FreeCAD": mock_fc})
        try:
            result = tools._attempt_auto_fix(
                original_error=ValueError("original failure"),
                original_code="bad = 1",
                fixed_code=fixed_code,
                hint_text="translate() modifies in-place.",
                auto_created_doc=False,
            )
            return result, take_calls
        finally:
            restore_sys_modules(saved)
            snapshot_mod.restore_latest_snapshot = orig_restore
            snapshot_mod.take_snapshot = orig_take
            quality_mod.analyze_document_quality = orig_quality
            tools.clear_persistent_vars()

    def test_auto_fix_with_passing_quality_returns_ok_header(self):
        from core.quality import QualityReport
        report = QualityReport(
            passed=True, severity="ok", issues=[],
            summary="Quality check PASSED for 'Test'.",
        )
        result, takes = self._run_auto_fix(lambda doc, assembly_mode=False: report)
        assert result.startswith("OK: Auto-fix applied and code executed.")
        assert takes == [1]  # success re-takes a snapshot for undo (S4-C12)
        assert "AUTO-FIX APPLIED:" in result
        assert "PASSED" in result

    def test_auto_fix_with_failing_quality_returns_fail_header(self):
        from core.quality import QualityReport
        report = QualityReport(
            passed=False, severity="fail", issues=[],
            summary="Quality check FAILED for 'Test'.",
        )
        result, _ = self._run_auto_fix(lambda doc, assembly_mode=False: report)
        assert result.startswith("FAIL: Auto-fix applied but CAD quality check failed.")

    def test_auto_fix_quality_crash_returns_fail_header(self):
        def boom(doc, assembly_mode=False):
            raise RuntimeError("quality check exploded")
        result, _ = self._run_auto_fix(boom)
        assert result.startswith("FAIL: Auto-fix applied but CAD quality check crashed.")

    def test_retry_failure_preserves_undo_depth(self):
        """S4-C12: a failed auto-fix retry re-takes a snapshot so the undo
        level consumed by the restore is not silently lost."""
        from core.quality import QualityReport
        report = QualityReport(
            passed=True, severity="ok", issues=[], summary="PASSED",
        )
        result, takes = self._run_auto_fix(
            lambda doc, assembly_mode=False: report,
            fixed_code="1 / 0",  # retry code itself fails
        )
        assert result is None
        assert takes == [1]




class TestExportStlObjExtension:
    """S1-A8: STL/OBJ export validates extension vs format, single write."""

    def _run_export(self, tools, mock_fc, fmt, filename):
        import core.quality as quality_mod
        from core.quality import QualityReport
        orig_quality = quality_mod.analyze_document_quality
        quality_mod.analyze_document_quality = lambda doc, assembly_mode=False: QualityReport(
            passed=True, severity="ok", issues=[], summary="PASSED",
        )
        mock_shape = MagicMock()
        mock_shape.isNull.return_value = False
        mock_shape.tessellate.return_value = ([], [])
        mock_obj = MagicMock()
        mock_obj.Shape = mock_shape
        mock_doc = MagicMock()
        mock_doc.Objects = [mock_obj]
        mock_fc.ActiveDocument = mock_doc
        try:
            return tools._tool_export_step(
                json.dumps({"filename": filename, "format": fmt})
            )
        finally:
            quality_mod.analyze_document_quality = orig_quality

    def _with_mesh_mock(self, fn):
        from tests.helpers import install_sys_modules, restore_sys_modules
        tools, mock_fc, _ = _load_tools()
        mesh_mod = MagicMock()
        saved = install_sys_modules({"Mesh": mesh_mod})
        try:
            return fn(tools, mock_fc, mesh_mod), mesh_mod
        finally:
            restore_sys_modules(saved)

    def test_no_extension_appends_format(self):
        def run(tools, mock_fc, mesh_mod):
            return self._run_export(tools, mock_fc, "stl", "out")
        result, mesh_mod = self._with_mesh_mock(run)
        assert result.startswith("SUCCESS")
        written = mesh_mod.Mesh.return_value.write.call_args[0][0]
        assert written.endswith("out.stl")

    def test_matching_extension_ok(self):
        def run(tools, mock_fc, mesh_mod):
            return self._run_export(tools, mock_fc, "obj", "part.obj")
        result, mesh_mod = self._with_mesh_mock(run)
        assert result.startswith("SUCCESS")
        assert mesh_mod.Mesh.return_value.write.call_count == 1

    def test_mismatched_extension_errors(self):
        def run(tools, mock_fc, mesh_mod):
            return self._run_export(tools, mock_fc, "stl", "part.obj")
        result, mesh_mod = self._with_mesh_mock(run)
        assert result.startswith("ERROR")
        assert "extension" in result
        mesh_mod.Mesh.return_value.write.assert_not_called()


class TestAssemblyModeDowngrade:
    """S2-B11: multi-solid-only failures auto-downgrade to assembly mode."""

    _FAIL_MULTI = None  # built per-test via helper

    def _run_with_analyze(self, analyze_fn):
        import core.quality as quality_mod
        from tests.helpers import install_sys_modules, restore_sys_modules

        tools, mock_fc, _ = _load_tools()
        mock_shape = MagicMock()
        mock_shape.isNull.return_value = False
        mock_obj = MagicMock()
        mock_obj.Shape = mock_shape
        mock_doc = MagicMock()
        mock_doc.Objects = [mock_obj, mock_obj]
        mock_fc.ActiveDocument = mock_doc

        orig = quality_mod.analyze_document_quality
        quality_mod.analyze_document_quality = analyze_fn
        saved = install_sys_modules({"FreeCAD": mock_fc})
        try:
            return tools._tool_execute_code(json.dumps({"code": "x = 1"}))
        finally:
            restore_sys_modules(saved)
            quality_mod.analyze_document_quality = orig

    def test_multi_solid_only_failure_downgrades_to_ok(self):
        from core.quality import QualityReport, QualityIssue
        calls = []

        def analyze(doc, assembly_mode=False):
            calls.append(assembly_mode)
            if assembly_mode:
                return QualityReport(
                    passed=True, severity="warn", issues=[],
                    summary="Quality check passed with warnings (assembly mode).",
                )
            return QualityReport(
                passed=False, severity="fail",
                issues=[QualityIssue(
                    code="MULTI_SOLID", severity="fail",
                    message="2 separate solids.",
                )],
                summary="Quality check FAILED: 2 separate solids.",
            )

        result = self._run_with_analyze(analyze)
        assert calls == [False, True]  # downgrade re-ran in assembly mode
        assert result.startswith("OK:")
        assert "Assembly mode" in result

    def test_other_failures_do_not_downgrade(self):
        from core.quality import QualityReport, QualityIssue

        def analyze(doc, assembly_mode=False):
            return QualityReport(
                passed=False, severity="fail",
                issues=[QualityIssue(
                    code="NO_SOLID", severity="fail",
                    message="No solid components.",
                )],
                summary="Quality check FAILED: No solid components.",
            )

        result = self._run_with_analyze(analyze)
        assert result.startswith("FAIL:")
        assert "Assembly mode" not in result


class TestExecuteCodeMissingCodeKey:
    """S2-A12: missing 'code' key gets actionable guidance, not a raw KeyError."""

    def test_missing_code_key_returns_guided_error(self):
        tools, _, _ = _load_tools()
        result = tools._tool_execute_code(json.dumps({"description": "no code"}))
        assert result.startswith("ERROR")
        assert "'code' key" in result


# ---------------------------------------------------------------------------
# S7-E5: remaining critical-path coverage in agent/tools.py
# ---------------------------------------------------------------------------

class TestUndoLast:
    """_tool_undo_last: snapshot restore + stale-var cleanup messaging."""

    def _run(self, restore_result, prepare=None, doc_name="Doc", label=None):
        import core.snapshot as snapshot_mod
        from tests.helpers import install_sys_modules, restore_sys_modules

        tools, mock_fc, _ = _load_tools()
        mock_doc = MagicMock()
        mock_doc.Name = doc_name
        mock_doc.Document = None  # healthy doc: no foreign Document ref
        body = MagicMock()
        body.Name = "Body"
        body.Shape = MagicMock()
        mock_doc.Objects = [body]
        mock_fc.ActiveDocument = mock_doc

        tools.clear_persistent_vars()
        if prepare:
            prepare(tools)
        orig_restore = snapshot_mod.restore_latest_with_entry
        entry = (
            {"doc_name": doc_name, "original_label": label or doc_name}
            if restore_result.startswith("SUCCESS")
            else None
        )
        snapshot_mod.restore_latest_with_entry = lambda: (restore_result, entry)
        saved = install_sys_modules({"FreeCAD": mock_fc})
        try:
            result = tools._tool_undo_last("{}")
            snapshot = dict(tools._EXEC_NAMESPACE)
            history = tools.get_code_history()
            return result, snapshot, history
        finally:
            restore_sys_modules(saved)
            snapshot_mod.restore_latest_with_entry = orig_restore
            tools.clear_persistent_vars()
            tools.set_code_history([])

    def test_success_without_stale_vars(self):
        result, _ns, _history = self._run("SUCCESS: Document restored.")
        assert result == "SUCCESS: Document restored."
        assert "doc" not in _ns

    def test_success_with_stale_vars_reports_cleanup(self):
        def prepare(tools):
            tools._EXEC_NAMESPACE["H"] = 90  # primitive — must survive
            dead = MagicMock()
            dead.Document = MagicMock(name="other_doc")  # not the active doc
            tools._EXEC_NAMESPACE["old_body"] = dead

        result, ns, _history = self._run("SUCCESS: Document restored.", prepare)
        assert "Cleared stale variables: old_body" in result
        assert "Objects in restored doc: Body" in result
        assert "doc.getObject('Name')" in result  # re-reference guidance
        assert "H" in ns  # primitives kept
        assert "doc" not in ns

    def test_error_result_passed_through(self):
        result, _ns, _history = self._run("ERROR: No snapshot available.")
        assert result == "ERROR: No snapshot available."

    def test_undo_pops_history_only_for_matching_document(self):
        """S8-R2: undo drops the last segment when its document matches."""
        def prepare(tools):
            tools.set_code_history([("Doc", "x = 1"), ("Other", "y = 2")])

        _result, _ns, history = self._run(
            "SUCCESS: Document restored.", prepare, doc_name="Other",
        )
        assert history == [("Doc", "x = 1")]

    def test_undo_pops_history_when_restored_doc_renamed(self):
        """S11-R3: the restored doc's internal Name is the snapshot basename,
        which no history row was recorded under — the restored Label (the
        original doc name) is the reliable match."""
        def prepare(tools):
            tools.set_code_history([("Doc", "x = 1")])

        _result, _ns, history = self._run(
            "SUCCESS: Document restored.", prepare,
            doc_name="Doc_0007_ab12cd_1234", label="Doc",
        )
        assert history == []


class TestEdgeNoteReporting:
    """S11-R3: fillet/chamfer applied/skipped statistics reach the result."""

    def test_note_collected_once(self):
        tools, _fc, _gui = _load_tools()
        tools.clear_persistent_vars()
        try:
            wp = MagicMock()
            wp._edge_note = "fillet applied=4 skipped=3"
            notes = tools._collect_edge_notes({"w": wp})
            assert notes == ["fillet applied=4 skipped=3"]
            # the same object is not re-reported on every later execute_code
            assert tools._collect_edge_notes({"w": wp}) == []
        finally:
            tools.clear_persistent_vars()

    def test_plain_values_are_ignored(self):
        tools, _fc, _gui = _load_tools()
        tools.clear_persistent_vars()
        try:
            assert tools._collect_edge_notes({"x": 1, "s": "text"}) == []
        finally:
            tools.clear_persistent_vars()


class TestCleanStaleNamespaceVars:

    class _Dead:
        @property
        def Document(self):
            raise RuntimeError("wrapped C++ object deleted")

    def _run(self, populate):
        tools, mock_fc, _ = _load_tools()
        mock_doc = MagicMock()
        mock_doc.Objects = []
        mock_fc.ActiveDocument = mock_doc
        tools.clear_persistent_vars()
        populate(tools)
        from tests.helpers import install_sys_modules, restore_sys_modules
        saved = install_sys_modules({"FreeCAD": mock_fc})
        try:
            removed = tools._clean_stale_namespace_vars()
            return removed, dict(tools._EXEC_NAMESPACE)
        finally:
            restore_sys_modules(saved)
            tools.clear_persistent_vars()

    def test_primitives_survive(self):
        def populate(tools):
            tools._EXEC_NAMESPACE.update({"OD": 200, "TOL": 0.5, "NAME": "x"})
        removed, ns = self._run(populate)
        assert removed == []
        assert set(ns) == {"OD", "TOL", "NAME"}

    def test_foreign_document_reference_removed(self):
        def populate(tools):
            obj = MagicMock()
            obj.Document = MagicMock(name="foreign")
            tools._EXEC_NAMESPACE["body"] = obj
        removed, ns = self._run(populate)
        assert removed == ["body"]
        assert "body" not in ns

    def test_dead_cpp_reference_removed(self):
        def populate(tools):
            tools._EXEC_NAMESPACE["gone"] = self._Dead()
        removed, _ = self._run(populate)
        assert removed == ["gone"]

    def test_workplane_with_dead_shape_removed(self):
        def populate(tools):
            wp = tools._CQWorkplane("XY")
            dead_shape = MagicMock()
            dead_shape.isNull.side_effect = RuntimeError("shape deleted")
            wp._shapes = [dead_shape]
            tools._EXEC_NAMESPACE["wp"] = wp
        removed, _ = self._run(populate)
        assert removed == ["wp"]

    def test_healthy_workplane_survives(self):
        def populate(tools):
            wp = tools._CQWorkplane("XY")
            wp._shapes = []  # no geometry to probe
            tools._EXEC_NAMESPACE["wp"] = wp
        removed, ns = self._run(populate)
        assert removed == []
        assert "wp" in ns


class TestAutoFixSnapshotRestoreFailure:
    """S7-E5: restore failure aborts the auto-fix before any retry work."""

    def test_restore_failure_returns_none_without_take(self):
        import core.snapshot as snapshot_mod
        from tests.helpers import install_sys_modules, restore_sys_modules

        tools, mock_fc, _ = _load_tools()
        mock_fc.ActiveDocument = MagicMock()
        tools.clear_persistent_vars()
        take_calls = []
        orig_restore = snapshot_mod.restore_latest_snapshot
        orig_take = snapshot_mod.take_snapshot
        snapshot_mod.restore_latest_snapshot = lambda: "ERROR: restore failed"
        snapshot_mod.take_snapshot = lambda: take_calls.append(1)
        saved = install_sys_modules({"FreeCAD": mock_fc})
        try:
            result = tools._attempt_auto_fix(
                original_error=ValueError("x"),
                original_code="bad = 1",
                fixed_code="good = 1",
                hint_text="hint",
                auto_created_doc=False,
            )
        finally:
            restore_sys_modules(saved)
            snapshot_mod.restore_latest_snapshot = orig_restore
            snapshot_mod.take_snapshot = orig_take
            tools.clear_persistent_vars()
        assert result is None
        assert take_calls == []


class TestExportStepIges:
    """S7-E5: STEP/IGES branch of _tool_export_step."""

    def _run(self, tools, mock_fc, filename, fmt,
             import_raises=None, monkeypatch=None):
        import core.quality as quality_mod
        from core.quality import QualityReport
        from tests.helpers import install_sys_modules, restore_sys_modules

        orig_quality = quality_mod.analyze_document_quality
        quality_mod.analyze_document_quality = lambda doc, assembly_mode=False: \
            QualityReport(passed=True, severity="ok", issues=[], summary="PASSED")

        mock_shape = MagicMock()
        mock_shape.isNull.return_value = False
        mock_obj = MagicMock()
        mock_obj.Shape = mock_shape
        mock_doc = MagicMock()
        mock_doc.Objects = [mock_obj]
        mock_fc.ActiveDocument = mock_doc

        import_mod = MagicMock()
        if import_raises:
            import_mod.export.side_effect = import_raises
        saved = install_sys_modules({"Import": import_mod})
        import unittest.mock as _um
        patches = [
            _um.patch("os.path.getsize", return_value=123),
            _um.patch("os.path.isfile", return_value=True),
        ]
        for _p in patches:
            _p.start()
        try:
            return tools._tool_export_step(
                json.dumps({"filename": filename, "format": fmt})
            ), import_mod
        finally:
            for _p in patches:
                _p.stop()
            restore_sys_modules(saved)
            quality_mod.analyze_document_quality = orig_quality

    def test_no_extension_appends_step(self):
        tools, mock_fc, _ = _load_tools()
        result, import_mod = self._run(tools, mock_fc, "out", "step")
        assert result.startswith("SUCCESS")
        assert import_mod.export.call_args[0][1].endswith("out.step")

    def test_stp_extension_accepted(self):
        tools, mock_fc, _ = _load_tools()
        result, import_mod = self._run(tools, mock_fc, "part.stp", "step")
        assert result.startswith("SUCCESS")
        import_mod.export.assert_called_once()

    def test_iges_extension_mismatch_errors(self):
        tools, mock_fc, _ = _load_tools()
        result, import_mod = self._run(tools, mock_fc, "part.step", "iges")
        assert result.startswith("ERROR")



    def test_import_failure_falls_back_to_part_export(self):
        tools, mock_fc, _ = _load_tools()
        result, import_mod = self._run(
            tools, mock_fc, "part.step", "step",
            import_raises=RuntimeError("Import module missing"),
        )
        assert result.startswith("SUCCESS")
        assert "Part.export fallback" in result

    def test_no_active_document_errors(self):
        tools, mock_fc, _ = _load_tools()
        mock_fc.ActiveDocument = None
        result = tools._tool_export_step(
            json.dumps({"filename": "out.step", "format": "step"})
        )
        assert result.startswith("ERROR")
        assert "No active document" in result


# ---------------------------------------------------------------------------
# P12.2: code-history recording for parametric replay
# ---------------------------------------------------------------------------

class TestCodeHistoryRecording:

    def _run(self, code, doc_name="TestDoc"):
        import core.quality as quality_mod
        from core.quality import QualityReport
        from tests.helpers import install_sys_modules, restore_sys_modules

        tools, mock_fc, _ = _load_tools()
        mock_doc = MagicMock()
        mock_doc.Name = doc_name
        mock_doc.Objects = []
        mock_fc.ActiveDocument = mock_doc
        orig = quality_mod.analyze_document_quality
        quality_mod.analyze_document_quality = lambda doc, assembly_mode=False:             QualityReport(passed=True, severity="ok", issues=[], summary="PASSED")
        tools.clear_persistent_vars()
        tools.set_code_history([])
        saved = install_sys_modules({"FreeCAD": mock_fc})
        try:
            result = tools._tool_execute_code(json.dumps({"code": code}))
            return result, tools, tools.get_code_history()
        finally:
            restore_sys_modules(saved)
            quality_mod.analyze_document_quality = orig
            tools.clear_persistent_vars()
            tools.set_code_history([])

    def test_success_records_segment_with_doc_name(self):
        code = "OD = 200" + chr(10) + "x = OD * 2"
        result, _, history = self._run(code)
        assert result.startswith("OK:")
        assert history == [("TestDoc", code)]

    def test_failed_exec_records_nothing(self):
        result, _, history = self._run("1 / 0")
        assert result.startswith("ERROR")
        assert history == []

    def test_successive_segments_append_in_order(self):
        self._run("A = 1")
        import core.quality as quality_mod
        from core.quality import QualityReport
        from tests.helpers import install_sys_modules, restore_sys_modules
        tools, mock_fc, _ = _load_tools()
        mock_doc = MagicMock()
        mock_doc.Name = "D"
        mock_doc.Objects = []
        mock_fc.ActiveDocument = mock_doc
        orig = quality_mod.analyze_document_quality
        quality_mod.analyze_document_quality = lambda doc, assembly_mode=False:             QualityReport(passed=True, severity="ok", issues=[], summary="PASSED")
        tools.clear_persistent_vars()
        tools.set_code_history([])
        saved = install_sys_modules({"FreeCAD": mock_fc})
        try:
            tools._tool_execute_code(json.dumps({"code": "A = 1"}))
            tools._tool_execute_code(json.dumps({"code": "B = A + 1"}))
            history = tools.get_code_history()
        finally:
            restore_sys_modules(saved)
            quality_mod.analyze_document_quality = orig
            tools.clear_persistent_vars()
            tools.set_code_history([])
        assert history == [("D", "A = 1"), ("D", "B = A + 1")]

    def test_auto_fix_success_records_fixed_code(self):
        import core.snapshot as snapshot_mod
        import core.quality as quality_mod
        from core.quality import QualityReport
        from tests.helpers import install_sys_modules, restore_sys_modules

        tools, mock_fc, _ = _load_tools()
        mock_doc = MagicMock()
        mock_doc.Name = "Fixed"
        mock_doc.Objects = []
        mock_fc.ActiveDocument = mock_doc
        tools.clear_persistent_vars()
        tools.set_code_history([])
        orig_restore = snapshot_mod.restore_latest_snapshot
        orig_take = snapshot_mod.take_snapshot
        orig_quality = quality_mod.analyze_document_quality
        snapshot_mod.restore_latest_snapshot = lambda: "SUCCESS: Document restored."
        snapshot_mod.take_snapshot = lambda: None
        quality_mod.analyze_document_quality = lambda doc, assembly_mode=False:             QualityReport(passed=True, severity="ok", issues=[], summary="PASSED")
        saved = install_sys_modules({"FreeCAD": mock_fc})
        try:
            result = tools._attempt_auto_fix(
                original_error=ValueError("x"),
                original_code="bad = 1",
                fixed_code="good = 1",
                hint_text="hint",
                auto_created_doc=False,
            )
            history = tools.get_code_history()
        finally:
            restore_sys_modules(saved)
            snapshot_mod.restore_latest_snapshot = orig_restore
            snapshot_mod.take_snapshot = orig_take
            quality_mod.analyze_document_quality = orig_quality
            tools.clear_persistent_vars()
            tools.set_code_history([])
        assert result is not None and result.startswith("OK:")
        assert history == [("Fixed", "good = 1")]

    def test_quality_fail_records_nothing(self):
        """S8-R2: a FAIL quality report must not enter replay history."""
        import core.quality as quality_mod
        from core.quality import QualityIssue, QualityReport
        from tests.helpers import install_sys_modules, restore_sys_modules

        tools, mock_fc, _ = _load_tools()
        mock_doc = MagicMock()
        mock_doc.Name = "TestDoc"
        mock_doc.Objects = []
        mock_fc.ActiveDocument = mock_doc
        bad = QualityReport(
            passed=False, severity="fail",
            issues=[QualityIssue(code="NO_SOLID", severity="fail", message="no solid")],
            summary="FAILED",
        )
        orig = quality_mod.analyze_document_quality
        quality_mod.analyze_document_quality = lambda doc, assembly_mode=False: bad
        tools.clear_persistent_vars()
        tools.set_code_history([])
        saved = install_sys_modules({"FreeCAD": mock_fc})
        try:
            result = tools._tool_execute_code(json.dumps({"code": "x = 1"}))
            history = tools.get_code_history()
        finally:
            restore_sys_modules(saved)
            quality_mod.analyze_document_quality = orig
            tools.clear_persistent_vars()
            tools.set_code_history([])
        assert result.startswith("FAIL:")
        assert history == []

    def test_quality_fail_undo_keeps_earlier_success(self):
        """S8-R2: undoing a failed attempt must not drop the previous success."""
        import core.quality as quality_mod
        import core.snapshot as snapshot_mod
        from core.quality import QualityIssue, QualityReport
        from tests.helpers import install_sys_modules, restore_sys_modules

        tools, mock_fc, _ = _load_tools()
        mock_doc = MagicMock()
        mock_doc.Name = "TestDoc"
        mock_doc.Objects = []
        mock_fc.ActiveDocument = mock_doc
        reports = [
            QualityReport(passed=True, severity="ok", issues=[], summary="PASSED"),
            QualityReport(
                passed=False, severity="fail",
                issues=[QualityIssue(code="NO_SOLID", severity="fail", message="no solid")],
                summary="FAILED",
            ),
        ]

        def _analyze(doc, assembly_mode=False):
            return reports.pop(0)

        orig_q = quality_mod.analyze_document_quality
        orig_restore = snapshot_mod.restore_latest_snapshot
        quality_mod.analyze_document_quality = _analyze
        snapshot_mod.restore_latest_snapshot = lambda: "SUCCESS: Document restored."
        tools.clear_persistent_vars()
        tools.set_code_history([])
        saved = install_sys_modules({"FreeCAD": mock_fc})
        try:
            ok = tools._tool_execute_code(json.dumps({"code": "a = 1"}))
            bad = tools._tool_execute_code(json.dumps({"code": "b = 2"}))
            tools._tool_undo_last("{}")
            history = tools.get_code_history()
        finally:
            restore_sys_modules(saved)
            quality_mod.analyze_document_quality = orig_q
            snapshot_mod.restore_latest_snapshot = orig_restore
            tools.clear_persistent_vars()
            tools.set_code_history([])
        assert ok.startswith("OK:")
        assert bad.startswith("FAIL:")
        assert history == [("TestDoc", "a = 1")]


class TestExecNamespaceDocBinding:
    """S8-R1: a stashed doc must not override the document resolved for this call."""

    def test_persisted_doc_does_not_override_target(self):
        tools, _fc, _ = _load_tools()
        tools.clear_persistent_vars()
        try:
            stale = MagicMock(name="stale_doc")
            target = MagicMock(name="target_doc")
            tools._EXEC_NAMESPACE["doc"] = stale
            namespace = tools._build_exec_namespace(target)
            assert namespace["doc"] is target
            assert "doc" not in tools._EXEC_NAMESPACE
        finally:
            tools.clear_persistent_vars()

    def test_set_and_get_history_round_trip(self):
        tools, _, _ = _load_tools()
        tools.set_code_history([("A", "x=1"), ("B", "y=2")])
        assert tools.get_code_history() == [("A", "x=1"), ("B", "y=2")]
        # returned copy is decoupled from the store
        h = tools.get_code_history()
        h.append(("C", "z=3"))
        assert tools.get_code_history() == [("A", "x=1"), ("B", "y=2")]
        tools.set_code_history([])


class TestDocumentTargeting:
    """Multi-document branches of execute_code / export_step (S11-R5):
    unknown-document errors and the auto-create path had no tests."""

    def _tools(self):
        tools, mock_fc, _gui = _load_tools()
        tools.clear_persistent_vars()
        return tools, mock_fc

    def test_execute_code_unknown_document(self):
        tools, mock_fc = self._tools()
        mock_fc.getDocument = MagicMock(
            side_effect=RuntimeError("No document named 'Gone'"))
        try:
            result = tools._tool_execute_code(
                json.dumps({"code": "x = 1", "document": "Gone"}))
            assert result.startswith("ERROR: Document 'Gone' not found")
        finally:
            tools.clear_persistent_vars()
            tools.set_code_history([])

    def test_export_step_unknown_document(self):
        tools, mock_fc = self._tools()
        mock_fc.getDocument = MagicMock(
            side_effect=RuntimeError("No document named 'Gone'"))
        result = tools._tool_export_step(
            json.dumps({"filename": "part.step", "document": "Gone"}))
        assert result.startswith("ERROR: Document 'Gone' not found")

    def test_auto_creates_document_when_none_active(self):
        tools, mock_fc = self._tools()
        mock_fc.ActiveDocument = None
        new_doc = MagicMock(Name="CadAgentModel")
        mock_fc.newDocument = MagicMock(return_value=new_doc)
        try:
            result = tools._tool_execute_code(
                json.dumps({"code": "doc.addObject('Part::Feature', 'B')"}))
            assert "Auto-created document" in result
        finally:
            tools.clear_persistent_vars()
            tools.set_code_history([])
