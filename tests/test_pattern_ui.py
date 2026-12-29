"""Pattern declarations, prompt visibility and parameter previews without Qt or OCC."""
from __future__ import annotations

from copy import deepcopy
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from agent.prompts import system_prompt
from agent.tool_defs import TOOL_DEFINITIONS
from core.feature_plan import MAX_PATTERN_INSTANCES, compile_plan
from tests.helpers import load_module
from ui.strings import t


def test_pattern_schemas_expose_parameterized_fields_and_only_valid_modes():
    tool = next(t["function"] for t in TOOL_DEFINITIONS if t["function"]["name"] == "apply_features")
    plan = tool["parameters"]["properties"]["plan"]["properties"]
    forms = plan["nodes"]["items"]["anyOf"]
    by_op = {op: form for form in forms for op in form["properties"]["op"]["enum"]}
    scalar = by_op["translate"]["properties"]["offset"]["items"]
    for op, field in (("linear_pattern", "step"), ("polar_pattern", "origin")):
        form = by_op[op]
        props = form["properties"]
        required = {"op", "id", "input", "count", field}
        assert set(form["required"]) == required
        assert set(props) == (required | ({"axis", "angle"} if op == "polar_pattern" else set()))
        assert form["additionalProperties"] is False
        assert props[field]["minItems"] == props[field]["maxItems"] == 3
        assert props[field]["items"] == scalar
        literal, *references = props["count"]["anyOf"]
        assert literal == {"type": "integer", "minimum": 2, "maximum": 64}
        assert references[1:] == scalar["anyOf"][2:]
        assert references[0]["pattern"] == r"^\$.+$"
        assert scalar["anyOf"][1]["pattern"] == r"^[$@].+$"
    polar = by_op["polar_pattern"]["properties"]
    assert polar["angle"]["default"] == 360
    assert polar["angle"]["anyOf"] == [{"type": "number"}, *references]
    assert polar["axis"]["default"] == "Z"
    assert set(polar["axis"]["enum"]) == {"X", "Y", "Z", "-X", "-Y", "-Z"}


@pytest.mark.parametrize("react", [True, False])
def test_pattern_guidance_follows_the_host_tool_filter(react):
    prompt = system_prompt(react, {"apply_features"})
    for phrase in ("linear_pattern", "polar_pattern", "including the seed", "both endpoints",
                   "duplicate endpoint", "right-hand", "must remove material"):
        assert phrase in prompt
    assert "execute_code" not in prompt
    for tools in ({"execute_code"}, {"verify_geometry", "set_view"}, set()):
        prompt = system_prompt(react, tools)
        assert "linear_pattern" not in prompt and "polar_pattern" not in prompt


@pytest.fixture
def dialog_module(monkeypatch):
    monkeypatch.setitem(sys.modules, "PySide6", SimpleNamespace(
        QtCore=None, QtWidgets=SimpleNamespace(QDialog=object),
    ))
    return load_module("pattern_params_dialog", "ui", "params_dialog.py")


def _plan(op):
    params = {"n": 3, "r": 1}
    pattern = {"id": "array", "op": op, "input": "seed", "count": "$n"}
    if op == "linear_pattern":
        params["pitch"] = 5
        pattern.update(step=[0, {"terms": {"pitch": -1}}, 0])
    else:
        params.update(pivot=1, sweep=180)
        pattern.update(origin=["$pivot", 0, 0], axis="-Z", angle={"terms": {"sweep": -1}})
    return {
        "params": params,
        "nodes": [
            {"id": "stock", "op": "box", "size": [100, 100, 5], "anchor": "base"},
            {"id": "seed", "op": "cylinder", "radius": "$r", "height": 7, "origin": [12, 0, -1]},
            pattern,
            {"id": "part", "op": "cut", "left": "stock", "right": "array"},
        ],
        "output": "part",
    }


@pytest.mark.parametrize("op,dependencies", [
    ("linear_pattern", "seed, $n, $pitch"),
    ("polar_pattern", "seed, $n, $pivot, $sweep"),
])
def test_pattern_preview_rebuilds_only_the_changed_branch(dialog_module, op, dependencies):
    plan = _plan(op)
    saved = deepcopy(plan)
    assert ("array", op, dependencies) in list(dialog_module._feature_rows(plan))
    for name, value in plan["params"].items():
        patch = {name: value + 1}
        changed, affected = dialog_module._feature_changes(plan, {**plan["params"], **patch})
        assert changed == patch
        assert affected == ({"seed", "array", "part"} if name == "r" else {"array", "part"})
    plan["nodes"][2]["count"] = {"terms": {"n": 2}, "offset": -1}
    assert compile_plan(plan)[-2]["count"] == 5
    plan["nodes"][2]["count"] = "$n"
    assert plan == saved


@pytest.mark.parametrize("op,parameter,value,path", [
    ("linear_pattern", "n", 1, "count"),
    ("linear_pattern", "pitch", 0, "step"),
    ("polar_pattern", "n", 3.5, "count"),
    ("polar_pattern", "n", 65, "count"),
    ("polar_pattern", "sweep", 0, "angle"),
    ("polar_pattern", "sweep", -361, "angle"),
])
def test_invalid_draft_blocks_accept_and_reports_the_field(dialog_module, monkeypatch, op, parameter, value, path):
    monkeypatch.setenv("CADAGENT_LANG", "zh")
    dialog = object.__new__(dialog_module.ParamsDialog)
    dialog._can_rebuild = True
    dialog._plan = _plan(op)
    dialog._values = Mock(return_value={**dialog._plan["params"], parameter: value})
    dialog.feature_table = SimpleNamespace(rowCount=lambda: 0)
    dialog._ok_button, dialog.hint, dialog.accept = Mock(), Mock(), Mock()
    dialog._on_accept()
    dialog.accept.assert_not_called()
    dialog._ok_button.setEnabled.assert_called_once_with(False)
    assert dialog.hint.setText.call_args.args[0] == t(
        "feature_invalid_" + path, path="array." + path, limit=MAX_PATTERN_INSTANCES,
    )


@pytest.mark.parametrize("lang,labels", [("en", ("Linear pattern", "Polar pattern")), ("zh", ("线性阵列", "圆周阵列"))])
def test_pattern_labels_hints_and_review_messages(monkeypatch, lang, labels):
    monkeypatch.setenv("CADAGENT_LANG", lang)
    for op, label in zip(("linear_pattern", "polar_pattern"), labels):
        assert t("feature_op_" + op) == label
        assert t("feature_hint_" + op) != "feature_hint_" + op
    assert "7" in t("design_measured_complete", count=7)
    assert t("design_stalled") != "design_stalled"
