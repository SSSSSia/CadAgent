"""Historical tool verdicts and session transitions using only synthetic turns."""
from __future__ import annotations

from copy import deepcopy
import sys
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

from core.session import ChatSession
from tests.helpers import load_module
from ui.history_events import ToolStep, tool_steps


def batch(*ids):
    return {"role": "assistant", "tool_calls": [
        {"id": key, "function": {"name": "apply_features", "arguments": '{"description":"Edit"}'}}
        for key in ids
    ]}


def reply(key, text):
    return {"role": "tool", "tool_call_id": key, "content": text}


def steps(*messages):
    return [step for group in tool_steps(list(messages)).values() for step in group]


@pytest.mark.parametrize("text, verdict", [
    ("OK: Code executed.", False), ("SUCCESS: Exported.", False), ("OK", False),
    ("FAIL: not committed", True), (" ERROR: bad geometry", True),
    ("ERROR: Tool execution was interrupted. No result available.", None),
    ("", None), (None, None), (["OK"], None), ("looks good", None), ("SUCCESSFUL?", None),
])
def test_saved_execution_has_one_verdict_per_call(text, verdict):
    event, = steps(batch("a"), reply("a", text))
    assert event.is_error is verdict
    assert event.description == "Edit"


def test_consecutive_batches_can_reuse_ids_and_receive_replies_out_of_order():
    messages = [batch("a", "b"), reply("b", "FAIL"), reply("a", "OK"),
                batch("a"), reply("a", "ERROR"), batch("b")]
    before = deepcopy(messages)
    assert steps(*messages) == [
        ToolStep(1, "apply_features", "Edit", "OK", False),
        ToolStep(1, "apply_features", "Edit", "FAIL", True),
        ToolStep(2, "apply_features", "Edit", "ERROR", True),
        ToolStep(3, "apply_features", "Edit", "", None),
    ]
    assert messages == before


def test_reopening_in_memory_text_cannot_reuse_live_evidence():
    class LiveText(str):
        checked = True

    live = LiveText("OK: a previous measurement")
    event, = steps(batch("a"), reply("a", live))
    assert type(event.result) is str and event.result == live
    assert live.checked


@pytest.mark.parametrize("messages,count", [
    ([batch("a"), reply("a", "OK"), reply("a", "FAIL")], 1),
    ([batch("a", "a"), reply("a", "OK")], 2),
    ([batch("a"), {"role": "user", "content": "next"}, reply("a", "OK")], 2),
    ([batch("a"), batch("b"), reply("a", "OK")], 3),
    ([batch("a"), reply("other", "OK")], 2),
    ([batch(None), reply(None, "OK")], 1),
    ([batch([]), reply([], "OK")], 1),
    ([{"role": "assistant", "tool_calls": [None]}], 1),
    ([reply("a", "OK")], 1),
])
def test_ambiguous_and_unpaired_results_cannot_complete_a_step(messages, count):
    events = steps(*messages)
    assert len(events) == count
    assert all(event.is_error is None and not event.result for event in events)


@pytest.fixture
def panel(monkeypatch):
    monkeypatch.setenv("CADAGENT_LANG", "en")
    qt = SimpleNamespace(QMessageBox=SimpleNamespace(Yes=1, No=0, question=Mock(return_value=1)))
    monkeypatch.setitem(sys.modules, "PySide6", SimpleNamespace(QtWidgets=qt))
    stats = SimpleNamespace(token_summary=lambda messages: (100, 500))
    monkeypatch.setitem(sys.modules, "core.token_budget", stats)
    module = load_module("test_history_panel", "ui", "panel_session.py")
    panel = module._PanelSessionMixin()
    panel._session = ChatSession()
    panel._session.add_user_message("Edit solid")
    panel._current_session_id = panel._session.session_id
    panel._turn_active = False
    for name in ("chat_display", "_append_tool_msg", "_append_design_report", "_append_agent_msg",
                 "_append_user_msg", "_reset_inspection", "_finish_history", "_sync_all_state",
                 "_reset_turn_state", "_append_system_msg", "_live_threads", "_update_token_label",
                 "_update_undo_button_state", "_on_new_session", "session_combo", "_store",
                 "_get_colors", "status_label", "token_label", "btn_delete_session", "_status_reset"):
        setattr(panel, name, Mock())
    panel._live_threads.return_value = []
    panel._store.list_sessions.return_value = []
    panel.session_combo.itemData.return_value = "next"
    panel.session_combo.currentIndex.return_value = 1
    return panel


def test_replay_marks_history_and_keeps_measurements_at_original_positions(panel):
    session = panel._session
    session.messages.extend([batch("a"), reply("a", "FAIL"), batch("b")])
    session.design_reports.append({"rows": [], "after": 3})
    before = deepcopy(session.to_dict())
    log = Mock()
    log.attach_mock(panel._reset_inspection, "begin")
    log.attach_mock(panel._append_tool_msg, "tool")
    log.attach_mock(panel._append_design_report, "report")
    log.attach_mock(panel._finish_history, "finish")
    panel._restore_chat_display(session)
    assert log.mock_calls == [
        call.begin(historical=True),
        call.tool(1, "apply_features", "Edit", "FAIL", True),
        call.report({"rows": [], "after": 3, "historical": True}),
        call.tool(2, "apply_features", "Edit", "", None),
        call.finish(),
    ]
    assert session.to_dict() == before


def test_deferred_reply_stays_separate_on_restore_with_ordinary_messages_intact(panel):
    panel._defer_reply = Mock()
    panel._session.add_assistant_message({"content": "Incomplete model claim"})
    panel._session.design_reports.append({"rows": [], "after": 2, "defer_reply": True})
    panel._session.add_user_message("How does this work?")
    panel._session.add_assistant_message({"content": "Regular reply"})
    panel._restore_chat_display(ChatSession.from_dict(panel._session.to_dict()))
    panel._defer_reply.assert_called_once_with("Incomplete model claim")
    panel._append_agent_msg.assert_called_once_with("Regular reply")


def test_replay_hides_intermediate_tool_prose_and_renders_host_report_once(panel):
    session = panel._session
    session.messages.extend([dict(batch("a"), content="Transient narration"), reply("a", "OK: committed")])
    session.add_assistant_message({"content": "Old host verdict"})
    report = dict(after=4, rows=[{"status": "fail"}], host_summary=True)
    session.design_reports.append(report)
    session.add_user_message("Please explain")
    session.add_assistant_message({"content": "Explanation"})
    panel._restore_chat_display(ChatSession.from_dict(session.to_dict()))
    panel._append_user_msg.assert_has_calls([call("Edit solid"), call("Please explain")])
    panel._append_tool_msg.assert_called_once_with(1, "apply_features", "Edit", "OK: committed", False)
    panel._append_agent_msg.assert_called_once_with("Explanation")
    panel._append_design_report.assert_called_once_with(dict(report, historical=True))


def test_replay_omits_tool_markup_without_changing_the_stored_reply(panel):
    session = panel._session
    content = 'Explanation\n<TOOL name="execute_code">{"code":"pass"}</TOOL>'
    session.add_assistant_message({"content": content})
    panel._restore_chat_display(session)
    panel._append_agent_msg.assert_called_once_with("Explanation")
    assert session.messages[-1]["content"] == content


def test_react_results_and_retries_stay_out_of_chat_and_user_count(panel):
    session = panel._session
    text = "[Tool Result for execute_code]:\nFAIL: rejected"
    session.add_assistant_message({"content": 'Attempting <tool name="execute_code"/>'})
    session.add_feedback(text, tool="execute_code")
    session.add_feedback("Retry after failure")
    session.add_user_message(text)
    session.design_reports.append({"after": 3, "rows": [{"status": "fail"}]})
    session.set_system_prompt("test")
    restored = ChatSession.from_dict(session.to_dict())
    assert restored.feedback == {4: "execute_code", 5: ""}
    assert restored.user_turn_count() == 2 and restored.design_reports[0]["after"] == 4
    assert restored.get_messages()[3] == restored.get_messages()[5] == {"role": "user", "content": text}
    panel._restore_chat_display(restored)
    assert panel._append_user_msg.call_args_list == [call("Edit solid"), call(text)]
    panel._append_agent_msg.assert_not_called()
    panel._append_tool_msg.assert_called_once_with(1, "execute_code", "", "FAIL: rejected", True)
    restored.clear()
    assert not restored.feedback


def test_invalid_feedback_indices_do_not_hide_messages(panel):
    session = panel._session
    session.add_assistant_message({"content": "Ordinary reply"})
    data = dict(session.to_dict(), feedback=[None, [1], [0, ""], [True, ""], [2, ""], [1, {}], [3, ""]])
    restored = ChatSession.from_dict(data)
    assert not restored.feedback and restored.user_turn_count() == 1
    panel._restore_chat_display(restored)
    panel._append_user_msg.assert_called_once_with("Edit solid")
    panel._append_agent_msg.assert_called_once_with("Ordinary reply")


def test_ordinary_user_text_never_supplies_a_tool_verdict(panel):
    text = "[Tool Result for execute_code]:\nOK: not an actual tool message"
    panel._session.messages.extend([batch("a"), {"role": "user", "content": text}])
    panel._restore_chat_display(panel._session)
    panel._append_user_msg.assert_called_with(text)
    panel._append_tool_msg.assert_called_once_with(1, "apply_features", "Edit", "", None)


def test_exception_does_not_leave_live_tools_in_history_mode(panel):
    panel._append_user_msg.side_effect = RuntimeError("interrupted")
    with pytest.raises(RuntimeError):
        panel._restore_chat_display(panel._session)
    panel._finish_history.assert_called_once()


@pytest.mark.parametrize("reason", ["save", "missing", "wrong_id", "malformed"])
def test_switch_failure_preserves_history_and_snapshots(panel, reason):
    original = panel._session
    if reason == "save":
        panel._store.save_if_not_empty.return_value = ""
    elif reason == "missing":
        panel._store.load.return_value = None
    else:
        loaded = ChatSession()
        if reason == "malformed":
            loaded.session_id = "next"
            loaded.messages = [None]
        panel._store.load.return_value = loaded
    panel._on_session_selected(1)
    assert panel._session is original
    panel._append_system_msg.assert_called_once()
    panel._sync_all_state.assert_not_called()
    panel._reset_inspection.assert_not_called()
    panel._reset_turn_state.assert_not_called()


def test_unsaved_local_edit_before_first_prompt_blocks_switch(panel):
    panel._session.clear()
    panel._session.parameters = {"width": 24}
    panel._store.save.return_value = ""
    panel._on_session_selected(1)
    panel._store.save.assert_called_once_with(panel._session)
    panel._store.load.assert_not_called()
    panel._sync_all_state.assert_not_called()


def test_block_session_mutations_between_tool_calls_without_live_thread(panel):
    panel._turn_active = True
    panel._on_session_selected(0)
    panel._on_session_selected(1)
    panel._on_delete_session()
    panel._on_new_session.assert_not_called()
    panel._store.load.assert_not_called()
    panel._store.delete.assert_not_called()
    panel.btn_delete_session.setEnabled.assert_called_with(False)


def test_load_rebinds_snapshots_and_clears_old_usage(panel, monkeypatch):
    tools = SimpleNamespace(set_param_store=Mock(), set_code_history=Mock())
    monkeypatch.setitem(sys.modules, "agent.tools", tools)
    loaded = ChatSession()
    loaded.session_id = "next"
    panel._store.load.return_value = loaded
    panel._on_session_selected(1)
    assert panel._session is loaded
    panel._sync_all_state.assert_called_once_with(new_session_id="next")
    panel._reset_inspection.assert_called_once_with(historical=True)
    panel._update_undo_button_state.assert_called_once()
    panel._update_token_label.assert_called_once_with(100, 500)
    panel.token_label.setToolTip.assert_called_with("")


def test_delete_active_session_resets_evidence_undo_and_usage(panel, monkeypatch):
    snapshots = SimpleNamespace(cleanup_session_snapshots=Mock())
    monkeypatch.setitem(sys.modules, "core.snapshot", snapshots)
    original = panel._session
    panel.session_combo.itemData.return_value = panel._current_session_id
    panel._on_delete_session()
    assert panel._session is not original
    panel._reset_inspection.assert_called_once_with()
    panel._update_undo_button_state.assert_called_once()
    panel._update_token_label.assert_called_once_with(0, 0)
    panel.token_label.setToolTip.assert_called_with("")
