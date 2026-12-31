"""Tests for core tool definitions and prompts.

Tests cover:
- Tool definition schemas (pure data, no FreeCAD)
- Prompt structure and context placeholder
- Snapshot per-document support (no FreeCAD)
"""
from __future__ import annotations

import json

from agent.react_parser import parse_react_tool_calls
from agent.tool_defs import TOOL_DEFINITIONS, edit_description
from agent.prompts import (
    AGENT_SYSTEM_PROMPT,
    REACT_SYSTEM_PROMPT,
)
from core.feature_plan import compile_plan
from tests.helpers import load_module

# Load snapshot module without FreeCAD
_snap_mod = load_module("snapshot", "core", "snapshot.py")
SnapshotManager = _snap_mod.SnapshotManager


# ---------------------------------------------------------------------------
# Tool definition schema tests
# ---------------------------------------------------------------------------

def _get_tool_def(name: str) -> dict:
    for td in TOOL_DEFINITIONS:
        if td["function"]["name"] == name:
            return td
    return {}


def test_execute_code_definition():
    td = _get_tool_def("execute_code")
    assert td, "execute_code tool definition not found"
    props = td["function"]["parameters"]["properties"]
    assert "code" in props
    assert "description" in props
    assert "document" in props
    assert props["code"]["type"] == "string"
    assert props["document"]["type"] == "string"
    # document is NOT required
    assert "document" not in td["function"]["parameters"]["required"]
    # code and description ARE required
    assert "code" in td["function"]["parameters"]["required"]
    assert "description" in td["function"]["parameters"]["required"]


def test_apply_features_definition_and_react_example():
    fn = _get_tool_def("apply_features")["function"]
    assert "exactly one" in fn["description"]
    params = fn["parameters"]
    props = params["properties"]
    assert set(props) == {"plan", "changes", "document", "description"}
    assert params["additionalProperties"] is False
    assert props["changes"]["additionalProperties"] == {"type": "number"}
    plan = props["plan"]
    assert set(plan["properties"]) == {"params", "nodes", "output"}
    assert plan["properties"]["params"]["maxProperties"] == 128
    assert plan["properties"]["nodes"]["maxItems"] == 128
    nodes = plan["properties"]["nodes"]["items"]["anyOf"]
    assert all(not n["additionalProperties"] for n in nodes)
    ops = {op for n in nodes for op in n["properties"]["op"]["enum"]}
    assert ops == {"box", "cylinder", "arc_sweep", "add_arch", "extrude", "revolve", "translate", "rotate", "attach",
                   "linear_pattern", "polar_pattern", "cut", "union", "intersect"}
    calls = parse_react_tool_calls(REACT_SYSTEM_PROMPT)
    args = next(c["function"]["arguments"] for c in calls if c["function"]["name"] == fn["name"])
    example = json.loads(args)["plan"]
    for width in (40, 60):
        example["params"]["width"] = width
        [box] = compile_plan(example)
        assert box["size"][0] == width
        assert box["origin"][0] == -width / 2
    for prompt in (REACT_SYSTEM_PROMPT, AGENT_SYSTEM_PROMPT):
        assert "apply_features" in prompt and '"changes"' in prompt and "CadAgentPlan" in prompt


def test_extrude_node_schema_and_example_in_both_call_modes():
    props = _get_tool_def("apply_features")["function"]["parameters"]["properties"]
    forms = props["plan"]["properties"]["nodes"]["items"]["anyOf"]
    form = next(f for f in forms if "extrude" in f["properties"]["op"]["enum"])
    assert set(form["required"]) == {"id", "op", "profile", "distance"}
    fields = form["properties"]
    assert set(fields) == {"id", "op", "profile", "distance", "plane", "origin"}
    assert fields["plane"]["enum"] == ["XY", "XZ", "YZ"] and fields["plane"]["default"] == "XY"
    assert fields["origin"]["default"] == [0, 0, 0]
    profile = fields["profile"]
    assert (profile["minItems"], profile["maxItems"]) == (3, 129)
    point = profile["items"]
    assert point["minItems"] == point["maxItems"] == 2
    assert point["items"]["anyOf"] == fields["distance"]["anyOf"] == fields["origin"]["items"]["anyOf"]
    for prompt in (REACT_SYSTEM_PROMPT, AGENT_SYSTEM_PROMPT):
        section = prompt.split("apply_features (preferred", 1)[1].split("execute_code (Python", 1)[0]
        assert all(text in section for text in ("signed", "nonzero distance", "XZ -Y", "YZ +X"))
        example_start = section.rindex("{", 0, section.index('"op":"extrude"'))
        example, _ = json.JSONDecoder().raw_decode(section[example_start:])
        assert example["distance"] < 0
        [resolved] = compile_plan({"nodes": [example], "params": {"width": 20}, "output": example["id"]})
        assert resolved["op"] == "extrude"


def test_revolve_schema_uses_in_plane_axis_and_parameterized_angle():
    props = _get_tool_def("apply_features")["function"]["parameters"]["properties"]
    forms = props["plan"]["properties"]["nodes"]["items"]["anyOf"]
    node = next(f for f in forms if "revolve" in f["properties"]["op"]["enum"])
    assert set(node["required"]) == {"id", "op", "axis", "profile"}
    fields = node["properties"]
    assert fields["axis"]["enum"] == ["U", "V"] and fields["angle"]["default"] == 360
    number, param, terms = fields["angle"]["anyOf"]
    assert param["pattern"] == r"^\$.+$"
    assert fields["origin"]["items"]["anyOf"] == [number, {"type": "string", "pattern": r"^[$@].+$"}, terms]
    for prompt in (REACT_SYSTEM_PROMPT, AGENT_SYSTEM_PROMPT):
        assert "revolve uses the same profile" in prompt


def test_edit_descriptions_only_accept_text_from_geometry_tools():
    for name in ("apply_features", "execute_code"):
        assert edit_description(name, '{"description":"修改厚度"}') == "修改厚度"
        for invalid in ("{", "[]", "null", "{}", '{"description":[]}', None):
            assert edit_description(name, invalid) == ""
    assert edit_description("set_view", '{"description":"修改厚度"}') == ""


def test_undo_last_definition():
    td = _get_tool_def("undo_last")
    assert td, "undo_last tool definition not found"
    # undo_last has no required parameters
    assert td["function"]["parameters"]["required"] == []


def test_set_view_definition():
    params = _get_tool_def("set_view")["function"]["parameters"]
    assert params["required"] == []
    assert params["additionalProperties"] is False
    props = params["properties"]
    assert set(props) == {"orientation", "fit"}
    assert props["fit"]["type"] == "boolean"
    assert props["fit"]["default"] is True
    assert props["orientation"]["default"] == "current"
    assert set(props["orientation"]["enum"]) == {
        "current", "top", "bottom", "front", "back", "left", "right", "isometric",
    }


def test_export_step_definition():
    td = _get_tool_def("export_step")
    assert td, "export_step tool definition not found"
    props = td["function"]["parameters"]["properties"]
    assert "filename" in props
    assert "format" in props
    assert "document" in props
    assert props["filename"]["type"] == "string"
    # filename IS required
    assert "filename" in td["function"]["parameters"]["required"]


def test_export_step_has_document_param():
    td = _get_tool_def("export_step")
    props = td["function"]["parameters"]["properties"]
    assert "document" in props
    assert props["document"]["type"] == "string"


def test_all_tools_count():
    assert len(TOOL_DEFINITIONS) == 8


def test_verification_tool_has_no_code_or_required_edits():
    params = _get_tool_def("verify_geometry")["function"]["parameters"]
    assert params["required"] == [] and not params["additionalProperties"]
    assert set(params["properties"]) == {
        "object", "document", "size", "center", "solid_count", "holes", "volume",
    }
    assert "verify_geometry" in AGENT_SYSTEM_PROMPT
    assert '<tool name="verify_geometry">' in REACT_SYSTEM_PROMPT


def test_tool_names():
    names = [td["function"]["name"] for td in TOOL_DEFINITIONS]
    assert "apply_features" in names
    assert "execute_code" in names
    assert "undo_last" in names
    assert "set_view" in names
    assert "export_step" in names
    assert "capture_view" in names
    assert "analyze_image" in names


# ---------------------------------------------------------------------------
# Prompt structure tests
# ---------------------------------------------------------------------------
# S7-E5: this file keeps only the tool-coverage assertions unique to it
# (all tools reachable in both modes). Generic prompt-content checks
# (context placeholder, CRITICAL RULES wording, vision notes...) live in
# test_prompts.py — maintaining both copies had already caused drift.

def test_agent_prompt_has_core_tools():
    assert "execute_code" in AGENT_SYSTEM_PROMPT
    assert "undo_last" in AGENT_SYSTEM_PROMPT
    assert "set_view" in AGENT_SYSTEM_PROMPT
    assert "export_step" in AGENT_SYSTEM_PROMPT
    assert "capture_view" in AGENT_SYSTEM_PROMPT
    assert "analyze_image" in AGENT_SYSTEM_PROMPT


def test_react_prompt_has_core_tools():
    assert '<tool name="execute_code">' in REACT_SYSTEM_PROMPT
    assert '<tool name="undo_last">' in REACT_SYSTEM_PROMPT
    assert '<tool name="set_view">' in REACT_SYSTEM_PROMPT
    assert '<tool name="export_step">' in REACT_SYSTEM_PROMPT
    assert '<tool name="capture_view">' in REACT_SYSTEM_PROMPT
    assert '<tool name="analyze_image">' in REACT_SYSTEM_PROMPT


# ---------------------------------------------------------------------------
# Snapshot per-document support tests
# ---------------------------------------------------------------------------

def test_snapshot_take_accepts_none():
    m = SnapshotManager()
    # take(None) should behave same as take() — returns None (no FreeCAD)
    result = m.take(None)
    assert result is None


def test_snapshot_take_accepts_explicit_none_kwarg():
    m = SnapshotManager()
    result = m.take(doc=None)
    assert result is None


def test_snapshot_manager_take_signature():
    """Verify take() method accepts doc parameter."""
    import inspect
    sig = inspect.signature(SnapshotManager.take)
    params = list(sig.parameters.keys())
    assert "doc" in params
