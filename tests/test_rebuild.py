"""Tests for the parametric rebuild engine (P12.2) — apply_param_values +
rebuild_with_params in agent/tools.py, and clear_cq_objects in cad_helpers."""
from __future__ import annotations

from unittest.mock import MagicMock

from tests.helpers import install_sys_modules, load_tools_module, restore_sys_modules

NL = chr(10)

TOOLS, _FC_MOCK, _FCGUI_MOCK = load_tools_module()


# ---------------------------------------------------------------------------
# apply_param_values (pure function)
# ---------------------------------------------------------------------------

class TestApplyParamValues:

    def test_replaces_matched_param_lines(self):
        code = NL.join(["OD = 40", "H = 90", "body = cq.Workplane('XY').box(OD, OD, H)"])
        out = TOOLS.apply_param_values(code, {"OD": 60})
        assert out == NL.join(["OD = 60", "H = 90", "body = cq.Workplane('XY').box(OD, OD, H)"])

    def test_replaces_multiple_params(self):
        code = NL.join(["OD = 40", "H = 90", "x = 1"])
        out = TOOLS.apply_param_values(code, {"OD": 60, "H": 120})
        assert out.split(NL)[:2] == ["OD = 60", "H = 120"]

    def test_keeps_float_form(self):
        out = TOOLS.apply_param_values("TOL = 0.1", {"TOL": 0.5})
        assert out == "TOL = 0.5"

    def test_keeps_int_form(self):
        out = TOOLS.apply_param_values("N = 8", {"N": 12})
        assert out == "N = 12"

    def test_non_param_and_unmatched_lines_untouched(self):
        code = NL.join(["body = box(OD)", "od_lower = 3", "# OD = 99 comment"])
        out = TOOLS.apply_param_values(code, {"OD": 60})
        assert out == code  # lowercase / comment / expression lines untouched

    def test_empty_params_returns_same_code(self):
        code = "OD = 40" + NL + "x = 1"
        assert TOOLS.apply_param_values(code, {}) == code

    def test_trailing_comment_survives_rewrite(self):
        """S11-R3: a commented definition line keeps its comment on rewrite."""
        out = TOOLS.apply_param_values("OD = 80  # outer diameter", {"OD": 60})
        assert out == "OD = 60 # outer diameter"

    def test_scientific_notation_line_rewrites(self):
        out = TOOLS.apply_param_values("GAP = 1e-3", {"GAP": 2e-3})
        assert out == "GAP = 0.002"


# ---------------------------------------------------------------------------
# clear_cq_objects (cad_helpers ownership)
# ---------------------------------------------------------------------------

class TestClearCqObjects:
    """cad_helpers.clear_cq_objects: removes only cq_show-owned objects."""

    def _doc(self):
        doc = MagicMock()
        own = MagicMock()
        own.Name = "cqobj_1"
        own.Label = "Cup"
        user = MagicMock()
        user.Name = "Part"
        user.Label = "Part"
        doc.Objects = [own, user]
        return doc, user

    def _clear(self, doc):
        import sys
        cad = sys.modules.get("agent.cad_helpers")
        if cad is None or not hasattr(cad, "clear_cq_objects"):
            # Load the real module under mocked FreeCAD/Part (full-suite runs
            # may leave no usable cad_helpers in sys.modules).
            saved = install_sys_modules(
                {"FreeCAD": MagicMock(), "Part": MagicMock()})
            try:
                from tests.helpers import load_module
                cad = load_module("cad_helpers_rb", "agent", "cad_helpers.py")
            finally:
                restore_sys_modules(saved)
        return cad.clear_cq_objects(doc)

    def test_removes_only_cq_owned_objects(self):
        doc, _user = self._doc()
        removed = self._clear(doc)
        assert removed == 1
        doc.removeObject.assert_called_once_with("cqobj_1")

    def test_no_owned_objects_is_noop(self):
        doc = MagicMock()
        doc.Objects = [MagicMock(Name="Part")]
        assert self._clear(doc) == 0
        doc.removeObject.assert_not_called()


# ---------------------------------------------------------------------------
# rebuild_with_params (mocked FreeCAD + snapshot + quality)
# ---------------------------------------------------------------------------

class TestRebuildWithParams:

    def _setup_env(self, docs=("Model",), quality_report=None):
        """Build a mocked environment: docs by name, snapshot and quality patched."""
        import core.snapshot as snapshot_mod
        import core.quality as quality_mod
        from core.quality import QualityReport

        tools, mock_fc, _ = load_tools_module()
        doc_map = {}
        for name in docs:
            d = MagicMock()
            d.Name = name
            d.Objects = []
            doc_map[name] = d
        mock_fc.ActiveDocument = doc_map[docs[0]]
        mock_fc.getDocument = lambda n: doc_map.get(n)
        mock_fc.listDocuments = lambda: dict(doc_map)
        mock_fc.newDocument = lambda n: doc_map.setdefault(n, MagicMock(Name=n, Objects=[]))

        if quality_report is None:
            quality_report = QualityReport(
                passed=True, severity="ok", issues=[], summary="PASSED")

        discarded = []
        take_calls = []
        orig = (snapshot_mod.discard_snapshot, snapshot_mod.take_snapshot_for_doc,
                quality_mod.analyze_document_quality)
        snapshot_mod.discard_snapshot = lambda path: discarded.append(path) or True
        snapshot_mod.take_snapshot_for_doc = lambda doc: take_calls.append(doc) or f"{doc.Name}.FCStd"
        quality_mod.analyze_document_quality = (
            lambda doc, assembly_mode=False: quality_report)
        saved = install_sys_modules({"FreeCAD": mock_fc})
        tools.clear_persistent_vars()
        tools.set_code_history([])

        def restore_all():
            (snapshot_mod.discard_snapshot, snapshot_mod.take_snapshot_for_doc,
             quality_mod.analyze_document_quality) = orig
            restore_sys_modules(saved)
            tools.clear_persistent_vars()
            tools.set_code_history([])

        return tools, doc_map, take_calls, discarded, restore_all

    def test_no_history_returns_error(self):
        tools, doc_map, _t, _r, restore_all = self._setup_env()
        try:
            result = tools.rebuild_with_params({"OD": 60})
            assert result.startswith("ERROR")
            assert "No rebuildable code history" in result
        finally:
            restore_all()

    def test_missing_document_returns_error(self):
        tools, doc_map, _t, _r, restore_all = self._setup_env(docs=("A",))
        tools.set_code_history([("Gone", "x = 1")])
        try:
            result = tools.rebuild_with_params({})
            assert result.startswith("ERROR")
            assert "Gone" in result
        finally:
            restore_all()

    def test_replay_resolves_all_documents_before_auto_creation(self):
        tools, docs, taken, discarded, restore_all = self._setup_env()
        tools.set_code_history([("CadAgentModel", "A = 9"), ("Closed", "B = A")])
        try:
            result = tools.rebuild_with_params({})
            assert result.startswith("ERROR:") and "Closed" in result
            assert set(docs) == {"Model"} and not taken and not discarded
        finally:
            restore_all()

    def test_replay_rejects_ambiguous_legacy_labels(self):
        tools, docs, taken, discarded, restore_all = self._setup_env(docs=("A", "B"))
        tools.set_code_history([("OriginalLabel", "A = 4")])
        docs["A"].Label = docs["B"].Label = "OriginalLabel"
        try:
            result = tools.rebuild_with_params({})
            assert result.startswith("ERROR:") and "Ambiguous" in result
            assert not taken and not discarded
        finally:
            restore_all()

    def test_preexisting_transaction_remains_open(self):
        import sys
        tools, docs, taken, discarded, restore_all = self._setup_env()
        app = sys.modules["FreeCAD"]
        app.getActiveTransaction.return_value = ("interactive edit", 134)
        tools.set_code_history([("Model", "A = 4")])
        try:
            assert tools.rebuild_with_params({}).startswith("ERROR:")
            assert not taken and not discarded
            app.closeActiveTransaction.assert_not_called()
            docs["Model"].openTransaction.assert_not_called()
        finally:
            restore_all()

    def test_missing_second_snapshot_cannot_roll_back_an_earlier_user_undo(self):
        import core.snapshot as snap
        tools, docs, taken, discarded, restore_all = self._setup_env(docs=("A", "B"))
        tools.set_code_history([("A", "x = 2"), ("B", "y = 1")])
        original = snap.take_snapshot_for_doc
        snap.take_snapshot_for_doc = lambda doc: original(doc) if doc is docs["A"] else None
        try:
            result = tools.rebuild_with_params({})
            assert result.startswith("FAIL:") and "No undo snapshot" in result
            assert taken == [docs["A"]] and discarded == ["A.FCStd"]
            docs["A"].openTransaction.assert_not_called()
            for doc in docs.values():
                doc.removeObject.assert_not_called()
        finally:
            restore_all()

    def test_successful_rebuild_replays_and_updates_params(self):
        tools, doc_map, takes, _r, restore_all = self._setup_env()
        code1 = "A = 5"
        code2 = "B = A * 2"
        tools.set_code_history([("Model", code1), ("Model", code2)])
        try:
            result = tools.rebuild_with_params({"A": 10})
            assert result.startswith("OK:")
            assert "2 step(s)" in result
            assert takes == [doc_map["Model"]]  # one snapshot for one doc
            # Cross-segment variable continuity: B derived from replayed A
            assert tools.get_persistent_vars().get("B") == 20
            # Parameter store updated to the new values
            assert tools.get_param_store() == {"A": 10}
        finally:
            restore_all()

    def test_failed_step_rolls_back_all_snapshots(self):
        tools, doc_map, takes, discarded, restore_all = self._setup_env(
            docs=("A", "B"))
        tools.set_code_history([
            ("A", "x = 1"),
            ("B", "1 / 0"),      # step 2 explodes
        ])
        try:
            result = tools.rebuild_with_params({})
            assert result.startswith("FAIL:")
            assert "step 2" in result
            assert "ZeroDivisionError" in result
            assert len(takes) == 2              # snapshots for A and B
            import sys
            sys.modules["FreeCAD"].closeActiveTransaction.assert_called_once_with(True)
            assert discarded == ["B.FCStd", "A.FCStd"]
            # Namespace cleaned after failure
            assert tools.get_persistent_vars() == {}
        finally:
            restore_all()

    def test_failed_step_restores_previous_param_store(self):
        """S8-R3: a failed replay must not leave the new parameter table behind."""
        tools, _docs, _takes, _restores, restore_all = self._setup_env(docs=("A", "B"))
        tools.set_param_store({"KEEP": 3})
        tools.set_code_history([
            ("A", "x = 1"),
            ("B", "1 / 0"),
        ])
        try:
            result = tools.rebuild_with_params({"KEEP": 9, "NEW": 1})
            assert result.startswith("FAIL:")
            assert tools.get_param_store() == {"KEEP": 3}
        finally:
            tools.set_param_store({})
            restore_all()

    def test_failed_step_restores_previous_namespace(self):
        """S11-R3: a failed rebuild restores the pre-rebuild session variables
        instead of leaving the replay's partial namespace behind."""
        tools, _docs, _takes, _restores, restore_all = self._setup_env(docs=("A", "B"))
        tools._EXEC_NAMESPACE["KEEP"] = 123
        tools.set_code_history([
            ("A", "x = 1"),
            ("B", "1 / 0"),
        ])
        try:
            result = tools.rebuild_with_params({})
            assert result.startswith("FAIL:")
            assert tools.get_persistent_vars().get("KEEP") == 123
        finally:
            restore_all()

    def test_unmatched_param_is_reported(self):
        """S11-R3: a parameter no replayed line defines would silently keep
        the old value — the rebuild message must say so."""
        tools, doc_map, _t, _r, restore_all = self._setup_env()
        tools.set_code_history([("Model", "A = 5")])
        try:
            result = tools.rebuild_with_params({"OD": 60})
            assert result.startswith("OK:")
            assert "OD" in result and "no replayed code line" in result
        finally:
            restore_all()

    def test_document_resolved_by_label_after_undo_rename(self):
        """S11-R3: a restored snapshot renames the document to the snapshot
        basename; the original name survives as the Label, and the rebuild
        must find the document through it."""
        tools, doc_map, _t, _r, restore_all = self._setup_env()
        import sys
        mock_fc = sys.modules["FreeCAD"]
        renamed = MagicMock(Name="Model_0007_ab12cd_1234", Objects=[], Label="Model")
        mock_fc.getDocument = (
            lambda n: renamed if n == "Model_0007_ab12cd_1234" else None
        )
        mock_fc.listDocuments = lambda: {"Model_0007_ab12cd_1234": renamed}
        tools.set_code_history([("Model", "A = 5")])
        try:
            result = tools.rebuild_with_params({"A": 10})
            assert result.startswith("OK:")
            assert tools.get_persistent_vars().get("A") == 10
        finally:
            restore_all()

    def test_quality_failure_flips_header_to_fail(self):
        from core.quality import QualityIssue, QualityReport
        bad = QualityReport(
            passed=False, severity="fail",
            issues=[QualityIssue(code="NO_SOLID", severity="fail", message="no solids")],
            summary="FAILED")
        tools, doc_map, _t, _r, restore_all = self._setup_env(quality_report=bad)
        tools.set_code_history([("Model", "x = 1")])
        try:
            result = tools.rebuild_with_params({"X": 1})
            assert result.startswith("FAIL: Rebuild completed but CAD quality check failed.")
        finally:
            restore_all()

    def test_active_document_segments_routed_to_active(self):
        tools, doc_map, takes, _r, restore_all = self._setup_env(docs=("Here",))
        tools.set_code_history([("", "x = 1")])   # recorded with no doc name
        try:
            result = tools.rebuild_with_params({})
            assert result.startswith("OK:")
            assert takes == [doc_map["Here"]]
        finally:
            restore_all()

    def test_mid_segment_param_is_replayed(self):
        """S8-B: a column-0 assignment in the middle of a segment is substituted."""
        tools, _docs, _takes, _r, restore_all = self._setup_env()
        code = NL.join(["body = 1", "OD = 40", "span = OD"])
        tools.set_code_history([("Model", code)])
        try:
            result = tools.rebuild_with_params({"OD": 60})
            assert result.startswith("OK:")
            assert tools.get_persistent_vars().get("span") == 60
        finally:
            restore_all()

    def test_history_fifo_note_on_success_and_quality_fail(self):
        """S8-C: keep the newest segments and say so, including a quality fail."""
        import core.config as cfg
        from core.quality import QualityIssue, QualityReport

        tools, _docs, _takes, _r, restore_all = self._setup_env()
        old_limit = cfg.MAX_CODE_HISTORY
        cfg.MAX_CODE_HISTORY = 2
        try:
            tools.set_code_history([
                ("Model", "a = 1"),
                ("Model", "b = 2"),
                ("Model", "c = 3"),
                ("Model", "d = 4"),
            ])
            assert [code for _name, code in tools.get_code_history()] == ["c = 3", "d = 4"]
            assert tools._CODE_HISTORY_DROPPED == 2
            assert tools._UNDO_FRAMES.count(True) == 2
            ok = tools.rebuild_with_params({})
            assert "NOTE: Replaying the most recent 2 segment(s) of 4 total." in ok

            bad = QualityReport(
                passed=False, severity="fail",
                issues=[QualityIssue(code="NO_SOLID", severity="fail", message="no solids")],
                summary="FAILED")
            import core.quality as quality_mod
            quality_mod.analyze_document_quality = (
                lambda doc, assembly_mode=False: bad)
            failed = tools.rebuild_with_params({})
            assert failed.startswith("FAIL:")
            assert "NOTE: Replaying the most recent 2 segment(s) of 4 total." in failed
        finally:
            cfg.MAX_CODE_HISTORY = old_limit
            restore_all()

    def test_fifo_does_not_drop_a_leading_failure_frame(self):
        import core.config as cfg

        tools, _docs, _takes, _r, restore_all = self._setup_env()
        old_limit = cfg.MAX_CODE_HISTORY
        cfg.MAX_CODE_HISTORY = 2
        try:
            tools.set_code_history([])
            tools._note_undo_frame(False)
            doc = MagicMock()
            doc.Name = "Model"
            for code in ("a = 1", "b = 2", "c = 3"):
                tools._record_code_history(doc, code)
                tools._note_undo_frame(True)
            assert [code for _name, code in tools.get_code_history()] == ["b = 2", "c = 3"]
            assert tools._UNDO_FRAMES[0] is False
            assert tools._CODE_HISTORY_DROPPED == 1
        finally:
            cfg.MAX_CODE_HISTORY = old_limit
            restore_all()
