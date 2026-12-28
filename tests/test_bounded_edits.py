"""Edit permissions come from host/user state, never generated tool arguments."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from agent.controller import AgentController
from agent.design_review import DesignReview
from agent.feature_model import prepare, preview_changes, reassess_change
from agent.loop import AgentLoop, LoopActionKind
from agent.tool_defs import TOOL_DEFINITIONS
from core.edit_scope import named_patch, split_bounds
from core.feature_plan import FeatureError
from core.session import ChatSession


def test_literal_edit_accepts_numeric_assignments_and_multiple_closed_regions():
    patch, bounds = named_patch("/edit R=3.2，角度=-4e1；修改范围：（-4,-1,-1）至（2,1,1） | (5,0,2) 到 (7,8,4)毫米")
    assert patch == {"R": 3.2, "角度": -40}
    assert bounds == [{"min": [-4, -1, -1], "max": [2, 1, 1]}, {"min": [5, 0, 2], "max": [7, 8, 4]}]
    assert named_patch("/edit radius=5") == ({"radius": 5}, None)
    assert split_bounds("change width to 2; edit bounds (-2,-3,-4) to (1,2,3) mm")[1][0]["max"] == [1, 2, 3]


@pytest.mark.parametrize("text", [
    "/edit", "/edit n=1,n=2", "/edit c=1.2.3", "/edit n=1.2 extra", "/edit r=nan",
    "/edit r=1e309", "/edit h=9; print(3)", "/edit h=pi", "/edit h=True", "/edit h=1,,w=3",
    "/edit h=12; edit bounds (0,0,0) to (0,1,1)", "/edit h=1; edit bounds (1,1,1) to (0,0,0)",
    "/edit h=1; edit bounds (1,1,1) to (9,9,9) cm", "/edit h=1; edit bounds (1,1,1) to (9,9,9)|",
    "/edit h=1；修改范围 (-1,0,0)到(1,1,1)；修改范围 (-1,0,0)到(1,1,1)",
])
def test_malformed_literal_commands_are_never_executable(text):
    with pytest.raises(ValueError):
        named_patch(text)


def test_provider_cannot_supply_a_larger_scope(monkeypatch):
    import sys
    monkeypatch.setitem(sys.modules, "FreeCAD", SimpleNamespace(ActiveDocument=None))
    monkeypatch.setitem(sys.modules, "agent.cad_helpers", SimpleNamespace(_CQ_OBJ_PREFIX="cqobj_"))
    with pytest.raises(FeatureError):
        prepare({"changes": {"w": 2}, "regions": [{"min": [0]*3, "max": [50]*3}]}, None)
    with pytest.raises(FeatureError):
        prepare({"plan": {}}, None, regions=[{"min": [0]*3, "max": [50]*3}])
    with pytest.raises(FeatureError):
        preview_changes({}, {"w": 1})
    assert reassess_change({"identity": 1, "target": "d.a"}, {"identity": 2, "target": "d.a"}) is None


@pytest.mark.parametrize("mode", ["react", "auto"])
def test_boundaries_filter_tool_advertising_and_survive_until_steering(monkeypatch, mode):
    original = deepcopy(TOOL_DEFINITIONS)
    # A fresh edit now resolves the live output even without a saved chat.
    loop = AgentLoop(AgentController(ChatSession()), "", mode, capture=lambda _: {
        "target": "Doc.Body", "identity": "doc:1", "snapshot": {}})
    monkeypatch.setattr(DesignReview, "bind_regions", lambda self, regions: True)
    request = "把宽改为5；修改范围 (-3,-3,-3) 到 (3,3,3)"
    action = loop.start(request)
    assert action.kind == LoopActionKind.CALL_LLM and not action.extracting
    if mode == "auto":
        patch = next(t["function"] for t in action.tools if t["function"]["name"] == "apply_features")
        assert patch["parameters"]["required"] == ["changes"]
        assert "plan" not in patch["parameters"]["properties"]
    assert TOOL_DEFINITIONS == original
    assert action.messages[-1]["content"] == request
    assert "execute_code" not in action.messages[0]["content"]
    assert loop.tool_restriction("execute_code", "{}") and loop.tool_restriction("undo_last", "{}")
    assert loop.queue_steering("同时改一下位置")
    stopped = loop.prepare_llm_call()
    assert not stopped.success and stopped.summary == "local_restate"
    assert loop.budget.calls == 1


@pytest.mark.parametrize("suffix", ["修改范围 (-1,0,0) 到 (1,1,1)", "；修改范围 (0,0,0)到(4,4,0)",
                                    "；修改范围 (0,0,0)到(4,4,4)", "；修改范围", "；修改范围 未定义"])
def test_invalid_or_unbound_scope_stops_before_calling_model(suffix):
    loop = AgentLoop(AgentController(ChatSession()), "", capture=lambda _: None)
    end = loop.start("把宽改为2" + suffix)
    assert end.kind == LoopActionKind.FINISH and not end.success
    assert end.summary in ("local_syntax", "local_requires_plan")
    assert loop.budget.calls == 0
