"""Feature editor tests without a running FreeCAD or Qt instance."""
from __future__ import annotations

from copy import deepcopy
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from agent.feature_model import Rejection
from agent.verification import GeometryResult
from core.feature_plan import FeatureError
from core.session import ChatSession
from tests.helpers import load_module
from ui.panel_params import _PanelParamsMixin


@pytest.fixture
def state():
    plan = {
        "params": {"width": 40, "height": 5, "r": 2},
        "nodes": [
            {"id": "body", "op": "cut", "left": "base", "right": "tool"},
            {"id": "base", "op": "box", "size": ["$width", 20, "$height"],
             "origin": [{"terms": {"width": -0.5, "r": 0}}, -10, 0]},
            {"id": "tool", "op": "cylinder", "radius": "$r", "height": "$height"},
        ],
        "output": "body",
    }
    return {"target": "Doc.Part", "identity": "doc:1", "record": "old", "plan": plan}


@pytest.fixture
def dialog_module(monkeypatch):
    monkeypatch.setenv("CADAGENT_LANG", "en")
    monkeypatch.setitem(sys.modules, "PySide6", SimpleNamespace(
        QtWidgets=SimpleNamespace(QDialog=object), QtCore=None,
    ))
    return load_module("test_params_dialog", "ui", "params_dialog.py")


def test_dependency_order_and_preview_only_the_affected_branch(state, dialog_module):
    plan = state["plan"]
    original = deepcopy(plan)
    assert list(dialog_module._feature_rows(plan)) == [
        ("base", "box", "$height, $width"),
        ("tool", "cylinder", "$height, $r"),
        ("body", "cut", "base, tool"),
    ]
    values = dict(plan["params"])
    preview = dialog_module._feature_changes
    assert preview(plan, values) == ({}, set())
    assert preview(plan, {**values, "width": 50}) == ({"width": 50}, {"base", "body"})
    assert preview(plan, {**values, "height": 6}) == ({"height": 6}, {"base", "tool", "body"})
    with pytest.raises(ValueError):
        preview(plan, {**values, "height": 0})
    assert plan == original


@pytest.mark.parametrize("invalid", ["NaN", "inf", "1e999", "2+2", "", "2 mm"])
def test_only_finite_numbers_are_accepted(dialog_module, invalid):
    with pytest.raises(ValueError, match="width"):
        dialog_module._number("width", invalid)


def _dialog_preview(plan, dialog_module):
    dialog = object.__new__(dialog_module.ParamsDialog)
    dialog._can_rebuild = True
    dialog._plan = plan
    dialog._params = dict(plan["params"])
    dialog._values = Mock(return_value=dict(dialog._params))
    dialog._ok_button, dialog.hint, dialog.accept = Mock(), Mock(), Mock()
    cells = [[Mock() for _ in range(4)] for _ in plan["nodes"]]
    for row, (name, _, _) in enumerate(dialog_module._feature_rows(plan)):
        cells[row][0].text.return_value = name
    dialog.feature_table = SimpleNamespace(rowCount=lambda: len(cells), item=lambda row, col: cells[row][col])
    return dialog, cells


def test_dialog_blocks_no_change_and_only_returns_changed_fields(state, dialog_module):
    dialog, cells = _dialog_preview(state["plan"], dialog_module)
    dialog._on_accept()
    dialog._ok_button.setEnabled.assert_called_with(False)
    dialog.accept.assert_not_called()
    dialog._values.return_value["width"] = 60
    dialog._on_accept()
    assert dialog.result_params() == {"width": 60}
    dialog.accept.assert_called_once()
    cells[0][3].setText.assert_called_with("Rebuild")
    cells[1][3].setText.assert_called_with("Unchanged")
    cells[2][3].setText.assert_called_with("Rebuild")
    dialog._plan = None
    dialog._on_accept()
    assert dialog.result_params() == {"width": 60, "height": 5, "r": 2}


@pytest.mark.parametrize("lang,sketch,length", [("en", "Invalid sketch", "nonzero"), ("zh", "草图", "非零")])
def test_nested_profile_changes_preview_and_block_invalid_sketch(monkeypatch, dialog_module, lang, sketch, length):
    monkeypatch.setenv("CADAGENT_LANG", lang)
    plan = {
        "params": {"w": 20, "h": 10, "depth": 4, "shift": 2, "unused": 1},
        "nodes": [
            {"id": "rib", "op": "extrude", "plane": "XZ", "origin": [0, "$shift", 0],
             "profile": [[0, 0], ["$w", 0], ["$w", {"terms": {"h": 1, "unused": 0}}], [0, 10], [0, 0]],
             "distance": {"terms": {"depth": -1}}},
            {"id": "part", "op": "translate", "input": "rib", "offset": [0, 2, 3]},
        ],
        "output": "part",
    }
    assert list(dialog_module._feature_rows(plan)) == [
        ("rib", "extrude", "$depth, $h, $shift, $w"), ("part", "translate", "rib"),
    ]
    dialog, _ = _dialog_preview(plan, dialog_module)
    values = dialog._values.return_value
    values["h"] = -6  # last edge crosses the first
    dialog._on_accept()
    message = dialog.hint.setText.call_args.args[0]
    assert sketch in message and "rib.profile" in message
    dialog._ok_button.setEnabled.assert_called_with(False)
    values.update(h=14, depth=0)
    dialog._on_accept()
    assert length in dialog.hint.setText.call_args.args[0]
    dialog.accept.assert_not_called()
    values["depth"] = 4
    assert dialog_module._feature_changes(plan, values) == ({"h": 14}, {"rib", "part"})
    dialog._on_accept()
    assert dialog.result_params() == {"h": 14}
    assert plan["params"]["h"] == 10


@pytest.fixture
def editor(monkeypatch, state):
    monkeypatch.setenv("CADAGENT_LANG", "en")
    tools = Mock()
    tools.get_feature_editor_state.return_value = state
    tools.get_code_history.return_value = [("Doc", "updated feature record")]
    tools.get_param_store.return_value = {"legacy": 2}
    tools.get_persistent_vars.return_value = {"prior": 3}
    tools.format_params_label.side_effect = str
    tools.rebuild_with_params.return_value = "OK: replay"
    dialog = Mock()
    dialog.return_value.exec.return_value = dialog.DialogCode.Accepted
    dialog.return_value.result_params.return_value = {"width": 50}
    document = Mock()
    document.update_panel_features.return_value = GeometryResult("OK: updated", edited=True)
    document.document_context.return_value = "new bounds"
    monkeypatch.setitem(sys.modules, "agent.tools", tools)
    monkeypatch.setitem(sys.modules, "ui.params_dialog", SimpleNamespace(ParamsDialog=dialog))
    monkeypatch.setitem(sys.modules, "ui.panel_document", document)
    panel = _PanelParamsMixin()
    panel._loop = None
    panel._session = ChatSession()
    panel._session.design_reports = [{"after": 3, "revision": 2, "rows": []}]
    panel._session.design_state = {"target": state["target"], "identity": state["identity"]}
    panel._turn_active = False
    panel._live_threads = lambda: []
    for name in ("_store", "_append_system_msg", "_append_tool_msg", "_status_set", "_status_reset",
                 "_update_undo_button_state", "params_label", "_refresh_session_list"):
        setattr(panel, name, Mock())
    return panel, tools, dialog, document


@pytest.mark.parametrize("identity", ["doc:1", "doc:2"])
def test_feature_commit_saves_actual_history_without_chat_and_invalidates_only_matching_revision(
        state, editor, identity):
    panel, tools, dialog, document = editor
    session = panel._session
    session.design_state["identity"] = identity
    panel._on_params_button()
    dialog.assert_called_once_with(panel, state["plan"]["params"], can_rebuild=True, feature_state=state)
    document.update_panel_features.assert_called_once_with(state, {"width": 50})
    tools.rebuild_with_params.assert_not_called()
    assert session.code_history == tools.get_code_history.return_value and not session.messages
    assert session.parameters == {"legacy": 2} and session.persistent_vars == {"prior": 3}
    assert session.document_state == "new bounds"
    assert session.design_reports[0]["revision"] == 2
    assert bool(session.design_state) == (identity != state["identity"])
    panel._store.save.assert_called_once_with(session)
    panel._update_undo_button_state.assert_called_once()
    tools.format_params_label.assert_called_with(state["plan"]["params"])


@pytest.mark.parametrize("reason", ["busy", "ambiguous", "cancelled", "unchanged", "stale", "invalid"])
def test_no_change_on_error_or_cancel_and_no_fallback_to_python(editor, reason):
    panel, tools, dialog, document = editor
    before = deepcopy(panel._session.to_dict())
    if reason == "busy":
        panel._turn_active = True
    elif reason == "ambiguous":
        tools.get_feature_editor_state.side_effect = ValueError("ambiguous")
    elif reason == "cancelled":
        dialog.return_value.exec.return_value = dialog.DialogCode.Rejected
    elif reason == "unchanged":
        dialog.return_value.result_params.return_value = {}
    elif reason == "stale":
        document.update_panel_features.side_effect = ValueError("stale")
    else:
        document.update_panel_features.return_value = "FAIL: invalid"
    panel._on_params_button()
    tools.rebuild_with_params.assert_not_called()
    panel._store.save.assert_not_called()
    assert panel._session.to_dict() == before
    if reason in ("stale", "invalid"):
        panel._status_reset.assert_called_once()
        assert reason in panel._append_system_msg.call_args.args[0]
    else:
        document.update_panel_features.assert_not_called()


def test_legacy_model_still_replays_the_session_parameter_store(editor):
    panel, tools, dialog, document = editor
    tools.get_feature_editor_state.return_value = None
    dialog.return_value.result_params.return_value = {"legacy": 4}
    panel._on_params_button()
    dialog.assert_called_once_with(panel, {"legacy": 2}, can_rebuild=True)
    tools.rebuild_with_params.assert_called_once_with({"legacy": 4})
    document.update_panel_features.assert_not_called()
    assert panel._session.design_state


@pytest.mark.parametrize("saved", [True, False])
def test_malformed_profile_reports_node_and_path_without_replaying_python(editor, saved):
    panel, tools, _, document = editor
    error = FeatureError("invalid_profile", "Coincident vertices.", "rib.profile[2]",
                         node="rib", operation="extrude")
    if saved:
        tools.get_feature_editor_state.side_effect = error
    else:
        document.update_panel_features.return_value = Rejection(error)
    panel._on_params_button()
    message = panel._append_system_msg.call_args.args[0]
    assert "Invalid sketch" in message and "rib.profile[2]" in message and "Coincident vertices." in message
    tools.rebuild_with_params.assert_not_called()
    panel._store.save.assert_not_called()


@pytest.mark.parametrize("before,after", [(True, False), (True, True), (False, False)])
def test_manual_undo_saves_popped_history_and_only_clears_the_replaced_document(
        editor, monkeypatch, before, after):
    panel, tools, _, document = editor
    snapshots = SimpleNamespace(has_snapshot=lambda: True, snapshot_count=lambda: 1)
    monkeypatch.setitem(sys.modules, "core.snapshot", snapshots)
    document.design_target_is_open.side_effect = [before, after]
    tools.dispatch_tool.return_value = "SUCCESS: restored"
    panel._session.code_history = [("Doc", "previous"), ("Doc", "resized")]
    tools.get_code_history.return_value = [("Doc", "previous")]
    panel._on_undo()
    tools.dispatch_tool.assert_called_once_with("undo_last", "{}")
    assert panel._session.code_history == [("Doc", "previous")]
    assert bool(panel._session.design_state) == (not before or after)
    assert panel._session.design_reports[0]["revision"] == 2
    assert panel._session.document_state == "new bounds"
    panel._store.save.assert_called_once_with(panel._session)
    panel.params_label.setText.assert_called_once()
    panel._update_undo_button_state.assert_called_once()


@pytest.mark.parametrize("reason", ["busy", "missing", "failed"])
def test_undo_cannot_discard_session_history_on_failure(editor, monkeypatch, reason):
    panel, tools, _, _ = editor
    snapshots = SimpleNamespace(has_snapshot=lambda: reason != "missing", snapshot_count=lambda: 0)
    monkeypatch.setitem(sys.modules, "core.snapshot", snapshots)
    panel._turn_active = reason == "busy"
    tools.dispatch_tool.return_value = "ERROR: unavailable"
    before = deepcopy(panel._session.to_dict())
    panel._on_undo()
    assert panel._session.to_dict() == before
    assert tools.dispatch_tool.called == (reason == "failed")
    panel._store.save.assert_not_called()
