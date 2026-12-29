"""
Session manager — manages conversation history for multi-turn agent interactions.

Three-layer memory:
  - Short-term: messages[] during a single agent run
  - Mid-term: ChatSession persists across multiple user inputs within one FreeCAD session
  - Long-term: session_store.py saves to disk for cross-session persistence (Phase 2)
"""
from __future__ import annotations

import threading
import uuid
from copy import deepcopy
from datetime import datetime

from core.turn_stats import clean_history


def _load_design_state(value) -> dict:
    """Load a committed revision only when its complete envelope is usable.

    The design review still checks the constraints and live document before
    reuse. History entries are never used to fill in missing state.
    """
    if not isinstance(value, dict):
        return {}
    revision = value.get("revision")
    target = value.get("target")
    identity = value.get("identity")
    constraints = value.get("constraints")
    if type(revision) is not int or revision < 1:
        return {}
    if not isinstance(target, str) or target.count(".") != 1:
        return {}
    if any(not name or name.strip() != name for name in target.split(".")):
        return {}
    if not isinstance(identity, str) or not identity.strip():
        return {}
    if not isinstance(constraints, list) or not all(isinstance(c, dict) for c in constraints):
        return {}
    if not isinstance(value.get("snapshot"), dict):
        return {}
    return deepcopy(value)


class ChatSession:
    """一次完整的设计会话，包含多轮 Agent 交互。"""

    def __init__(self):
        self.session_id = uuid.uuid4().hex[:12]
        self.created_at = datetime.now().isoformat()
        self.messages: list[dict] = []
        # Host feedback travels under the API's user role. Track its source
        # separately so provider messages stay unchanged, including on reload.
        self.feedback: dict[int, str] = {}
        # Display-only text from completions the host refused. Keep it off
        # the provider wire and out of accepted assistant messages.
        self.rejected_replies: list[tuple[int, str]] = []
        self.summary: str = ""
        self.document_state: str = ""
        self.last_mode: str = "auto"
        self.parameters: dict = {}
        # Successful execute_code segments as (doc_name, code) tuples —
        # replayed by rebuild_with_params for parametric regeneration (P12.2).
        # Replaces the never-populated parametric_code placeholder.
        self.code_history: list = []
        self.persistent_vars: dict = {}
        # Historical evidence is displayed locally. Do not send it back as
        # fresh measurements or reuse old constraints in a later design turn.
        self.design_reports: list[dict] = []
        self.turn_stats: list[dict] = []
        self.design_state: dict = {}
        self._system_prompt: str = ""
        # Message list is read by the LLM worker thread while the main
        # thread may append — cheap explicit safety (S2-B17, done in S3)
        self._lock = threading.Lock()

    @staticmethod
    def find_tool_name(messages: list[dict], tool_call_id: str) -> str:
        """Find the tool name for a tool result by its call id.

        Scans backwards and only stops when the id actually matches — a
        newer assistant message with unrelated tool_calls must not end the
        search (S3-D12; panel_session previously broke on the first
        tool_calls-bearing message regardless of match).
        """
        for prev in reversed(messages):
            if prev.get("role") == "assistant" and prev.get("tool_calls"):
                for tc in prev["tool_calls"]:
                    if tc.get("id") == tool_call_id:
                        return tc["function"].get("name", "tool_result")
        return "tool_result"

    def set_system_prompt(self, prompt: str):
        """设置 system prompt（只在第一次或新建会话时调用）。"""
        with self._lock:
            self._system_prompt = prompt
            # 如果 messages 中已有 system 消息则替换，否则插入
            if self.messages and self.messages[0].get("role") == "system":
                self.messages[0] = {"role": "system", "content": prompt}
            else:
                self.messages.insert(0, {"role": "system", "content": prompt})
                self.feedback = {pos + 1: tool for pos, tool in self.feedback.items()}
                self.rejected_replies = [(pos + 1, text) for pos, text in self.rejected_replies]
                for report in self.design_reports:
                    report["after"] += 1

    def add_user_message(self, text: str):
        """添加用户消息。"""
        with self._lock:
            self.messages.append({"role": "user", "content": text})

    def add_feedback(self, text: str, *, tool: str = ""):
        """Record a retry instruction or a ReAct result, using one-based message positions."""
        with self._lock:
            self.messages.append({"role": "user", "content": text})
            self.feedback[len(self.messages)] = tool

    def add_assistant_message(self, msg: dict):
        """添加 assistant 消息（可能含 tool_calls）。"""
        # Ensure role is set
        entry = dict(msg)
        entry["role"] = "assistant"
        with self._lock:
            self.messages.append(entry)

    def add_tool_result(self, tool_call_id: str, result: str):
        """添加工具执行结果。"""
        with self._lock:
            self.messages.append({
                "role": "tool",
                "tool_call_id": tool_call_id,
                "content": result,
            })

    def get_messages(self) -> list[dict]:
        """获取完整对话历史。"""
        with self._lock:
            return list(self.messages)

    def discard_rejected_summary(self):
        """Remove an untrusted claim from context, retaining a local audit note."""
        with self._lock:
            if self.messages and self.messages[-1].get("role") == "assistant" and not self.messages[-1].get("tool_calls"):
                text = self.messages.pop().get("content")
                if self.messages and isinstance(text, str) and text.strip():
                    self.rejected_replies.append((len(self.messages), text))

    def get_last_assistant_text(self) -> str:
        """获取最后一条 assistant 纯文本消息（用于 UI 显示）。"""
        for msg in reversed(self.messages):
            if msg.get("role") == "assistant" and msg.get("content"):
                return msg["content"]
        return ""

    def update_summary(self, text: str):
        """更新会话摘要（每次 Agent 完成时调用）。"""
        self.summary = text

    def update_document_state(self, state: str):
        """更新文档状态快照。"""
        self.document_state = state

    def message_count(self) -> int:
        """返回消息总数。"""
        return len(self.messages)

    def user_turn_count(self) -> int:
        """返回用户发送的消息数。"""
        return sum(1 for pos, m in enumerate(self.messages, 1)
                   if m.get("role") == "user" and pos not in self.feedback)

    def clear(self):
        """清空会话（保留 system prompt）。"""
        with self._lock:
            system = self._system_prompt
            self.messages.clear()
            self.feedback.clear()
            self.rejected_replies.clear()
            self.summary = ""
            self.document_state = ""
            self.parameters = {}
            self.code_history = []
            self.persistent_vars = {}
            self.design_reports = []
            self.turn_stats = []
            self.design_state = {}
            if system:
                self.messages.append({"role": "system", "content": system})

    def to_dict(self) -> dict:
        """序列化为字典（用于持久化）。

        Schema: keys are consumed best-effort by from_dict — unknown keys in
        older files (e.g. the removed "version" field) are simply ignored.
        """
        return {
            "session_id": self.session_id,
            "created_at": self.created_at,
            "summary": self.summary,
            "document_state": self.document_state,
            "last_mode": self.last_mode,
            "messages": self.messages,
            "feedback": [[pos, tool] for pos, tool in self.feedback.items()],
            "rejected_replies": [list(entry) for entry in self.rejected_replies],
            "parameters": self.parameters,
            "code_history": [list(entry) for entry in self.code_history],
            "persistent_vars": self.persistent_vars,
            "design_reports": self.design_reports,
            "turn_stats": clean_history(self.turn_stats),
            "design_state": deepcopy(self.design_state),
        }

    @classmethod
    def from_dict(cls, data: dict) -> ChatSession:
        """从字典反序列化。"""
        session = cls.__new__(cls)
        session._lock = threading.Lock()
        session.session_id = data.get("session_id", uuid.uuid4().hex[:12])
        session.created_at = data.get("created_at", datetime.now().isoformat())
        session.messages = data.get("messages", [])
        session.feedback = {}
        feedback = data.get("feedback")
        if isinstance(feedback, list) and isinstance(session.messages, list):
            for entry in feedback:
                if not isinstance(entry, (list, tuple)) or len(entry) != 2:
                    continue
                pos, tool = entry
                if (type(pos) is int and 0 < pos <= len(session.messages)
                        and isinstance(tool, str) and isinstance(session.messages[pos - 1], dict)
                        and session.messages[pos - 1].get("role") == "user"):
                    session.feedback[pos] = tool
        replies = data.get("rejected_replies")
        session.rejected_replies = [
            (entry[0], entry[1]) for entry in replies
            if isinstance(entry, (list, tuple)) and len(entry) == 2
            and type(entry[0]) is int and 0 < entry[0] <= len(session.messages)
            and isinstance(entry[1], str) and entry[1].strip()
        ] if isinstance(replies, list) and isinstance(session.messages, list) else []
        session.summary = data.get("summary", "")
        session.document_state = data.get("document_state", "")
        session.last_mode = data.get("last_mode", "auto")
        session.parameters = data.get("parameters", {})
        session.code_history = [
            tuple(entry) for entry in data.get("code_history", [])
            if isinstance(entry, (list, tuple)) and len(entry) == 2
        ]
        session.persistent_vars = data.get("persistent_vars", {})
        session.design_state = _load_design_state(data.get("design_state"))
        session.turn_stats = clean_history(data.get("turn_stats"))
        reports = data.get("design_reports")
        session.design_reports = [
            r for r in reports
            if isinstance(r, dict) and isinstance(r.get("rows"), list)
            and type(r.get("after")) is int and r["after"] > 0
        ] if isinstance(reports, list) else []
        # Only trust the first message as the system prompt if it actually
        # IS one — a legacy session starting with a user message used to be
        # re-injected as system by clear() (S2-B12)
        if session.messages and session.messages[0].get("role") == "system":
            session._system_prompt = session.messages[0].get("content", "")
        else:
            session._system_prompt = ""
        return session
