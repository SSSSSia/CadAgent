"""Only a separately persisted committed revision can resume a design."""
from __future__ import annotations

import json
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from core.session import ChatSession
from tests.helpers import load_module


def _state():
    return {
        "revision": 2, "target": "Model.Part", "identity": "saved-shape",
        "constraints": [{"kind": "extent", "axis": "X", "value": 100}],
        "snapshot": {"size": [100, 80, 20]},
    }


def test_revision_round_trip_is_separate_from_history_and_messages():
    session = ChatSession()
    assert session.design_state == {}
    session.add_user_message("Keep the width")
    session.design_state = _state()
    session.design_reports.append({
        "after": 1, "target": "Model.Part", "revision": 3, "restored": True,
        "rows": [{"status": "fail", "measured": "80 mm", "inherited": True}],
    })
    data = json.loads(json.dumps(session.to_dict()))
    loaded = ChatSession.from_dict(data)
    assert loaded.design_reports == session.design_reports
    assert loaded.design_state == session.design_state
    assert loaded.get_messages() == [{"role": "user", "content": "Keep the width"}]
    data["design_state"]["snapshot"]["size"][0] = 1
    loaded.to_dict()["design_state"]["constraints"].clear()
    assert loaded.design_state == _state()
    loaded.clear()
    assert loaded.design_state == {} and loaded.design_reports == []


def test_session_store_reopens_only_the_committed_revision(tmp_path, monkeypatch):
    from core.session_store import SessionStore
    monkeypatch.setenv("CADAGENT_DATA_DIR", str(tmp_path))
    store = SessionStore()
    session = ChatSession()
    session.add_user_message("保留上一版尺寸")
    session.design_state = _state()
    session.design_reports = [{"after": 1, "revision": 3, "restored": True,
                               "rows": [{"kind": "preserve", "status": "fail"}]}]
    assert store.save_if_not_empty(session)
    restored = store.load(session.session_id)
    assert restored.design_state == _state()
    assert restored.design_reports == session.design_reports


@pytest.mark.parametrize("bad", [
    None, [], "old", 2, {},
    {"revision": True}, {"revision": 0}, {"revision": 1.5}, {"revision": "3"},
    {"target": 2}, {"target": ".Part"}, {"target": "Doc."}, {"target": "Doc"},
    {"identity": " "}, {"identity": []}, {"constraints": ["invalid"]}, {"constraints": {}},
    {"snapshot": None},
])
def test_invalid_revision_does_not_fall_back_to_report(bad):
    state = {**_state(), **bad} if isinstance(bad, dict) and bad else bad
    history = [{"after": 1, "revision": 9, "target": "History.Part", "rows": [{"status": "pass"}]}]
    session = ChatSession.from_dict({"design_state": state, "design_reports": history})
    assert session.design_state == {} and session.design_reports == history


def test_corrupt_report_containers_do_not_discard_the_saved_revision():
    for bad in (True, None, {}, [None, {"after": True, "rows": []}, {"after": 1, "rows": 5}]):
        loaded = ChatSession.from_dict({"design_state": _state(), "design_reports": bad})
        assert loaded.design_reports == []
        assert loaded.design_state == _state()


def test_restore_shows_each_saved_report_as_history_only(monkeypatch):
    monkeypatch.setitem(sys.modules, "PySide6", SimpleNamespace(QtWidgets=None))
    monkeypatch.setitem(sys.modules, "core.token_budget", SimpleNamespace(token_summary=None))
    mod = load_module("test_design_history", "ui", "panel_session.py")
    session = ChatSession()
    session.add_user_message("Show the part")
    session.design_reports = [
        {"after": 1, "revision": i, "rows": [{"status": "fail"}]} for i in (1, 2)
    ]
    panel = Mock()
    mod._PanelSessionMixin._restore_chat_display(panel, session)
    shown = [call.args[0] for call in panel._append_design_report.call_args_list]
    assert shown == [{**r, "historical": True} for r in session.design_reports]
    assert "historical" not in session.design_reports[0]
    assert not session.design_state
