"""Exercise the GUI-thread document hooks without Qt or a live FreeCAD session."""
from __future__ import annotations

import sys
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

from agent.document_edit import current_review
from agent.verification import GeometryResult
from tests.helpers import load_module


@pytest.fixture
def panel(monkeypatch):
    docs = {}
    views = {}
    app = SimpleNamespace(listDocuments=lambda: docs, ActiveDocument=None)
    gui = SimpleNamespace(getDocument=lambda name: SimpleNamespace(activeView=lambda: views[name]))
    analyzer = SimpleNamespace(
        analyze_document=lambda doc: f"{doc.Name}:{doc.Objects[0].Shape.hashCode()}",
        analyze_all_documents=lambda: ",".join(sorted(docs)),
    )
    for key, module in {
        "FreeCAD": app,
        "FreeCADGui": gui,
        "core.doc_analyzer": analyzer,
        "core.logger": SimpleNamespace(log_warning=Mock()),
        "agent.tools": SimpleNamespace(dispatch_tool=Mock(return_value="OK: pass")),
    }.items():
        monkeypatch.setitem(sys.modules, key, module)
    hooks = load_module("panel_document_hooks", "ui", "panel_document.py")
    loop = Mock()

    def create(name):
        shape = SimpleNamespace(isNull=lambda: False, hashCode=Mock(return_value=1))
        obj = SimpleNamespace(Name="Body", Shape=shape, ViewObject=SimpleNamespace(Visibility=True))
        app.ActiveDocument = docs[name] = SimpleNamespace(Name=name, Objects=[obj])
        views[name] = Mock()
        return obj

    return SimpleNamespace(
        create=create, app=app, docs=docs, views=views, loop=loop,
        dispatch=hooks.dispatch_tool, warn=hooks.log_warning,
        update=hooks.update_panel_features,
        tracked=hooks.design_target_is_open,
        run=lambda name="execute_code": hooks.dispatch_panel_tool(loop, name, "{}"),
    )


def test_local_semantic_edit_requires_the_visible_gui_tab_to_match(panel, monkeypatch):
    panel.create("Target")
    panel.app.ActiveDocument.Uid = "original"
    gui = sys.modules["FreeCADGui"]
    different = SimpleNamespace(Name="Target", Uid="different")
    monkeypatch.setattr(gui, "activeDocument", lambda: SimpleNamespace(Document=different), raising=False)
    panel.loop.local_edit = True
    assert panel.run("apply_features").startswith("ERROR:")
    panel.dispatch.assert_not_called()


def test_manual_undo_identity_tracking_does_not_depend_on_active_document(panel):
    obj = panel.create("Target")
    obj.ID = 42
    panel.docs["Target"].Uid = "doc"
    panel.docs["Target"].getObject = lambda name: obj if name == "Body" else None
    panel.create("Other")
    state = {"target": "Target.Body", "identity": "doc:42"}
    assert panel.tracked(state)
    assert not panel.tracked({**state, "identity": "other:42"})
    del panel.docs["Target"]
    assert not panel.tracked(state)


@pytest.mark.parametrize("edited", [True, False])
def test_manual_parameter_change_only_fits_the_successfully_edited_document(panel, edited):
    obj = panel.create("Target")
    panel.create("Other")
    state, changes = {"target": "Target.Body"}, {"length": 30}

    def update(actual, patch):
        assert actual is state and patch == changes
        obj.Shape.hashCode.return_value = 3
        return GeometryResult("OK: updated" if edited else "ERROR: failed", edited=edited)

    sys.modules["agent.tools"].update_feature_parameters = update
    panel.update(state, changes)
    assert panel.views["Target"].method_calls == ([call.fitAll()] if edited else [])
    assert not panel.views["Other"].method_calls


def test_first_generation_and_edits_fit_immediately_then_leave_the_camera_alone(panel):
    def generate(*_):
        panel.create("Flange")
        return "OK: pass"

    panel.dispatch.side_effect = generate
    assert panel.run() == "OK: pass"
    view = panel.views["Flange"]
    assert view.method_calls == [call.viewIsometric(), call.fitAll()]
    panel.loop.update_document_context.assert_called_once_with("Flange:1")

    def drill(*_):
        # A hole changes the solid, but neither object count nor dimensions.
        panel.docs["Flange"].Objects[0].Shape.hashCode.return_value = 2
        return "OK: pass"

    panel.dispatch.side_effect = drill
    panel.run()
    assert view.method_calls == [call.viewIsometric(), call.fitAll(), call.fitAll()]
    panel.loop.update_document_context.assert_called_with("Flange:2")
    panel.dispatch.side_effect = None
    panel.run()  # inspection with no edit
    panel.run("export_step")
    assert view.fitAll.call_count == 2
    assert view.viewIsometric.call_count == 1


@pytest.mark.parametrize("tool", ["apply_features", "execute_code"])
def test_editing_another_document_never_moves_the_active_view(panel, tool):
    target = panel.create("Part")
    panel.create("Drawing")

    def edit(*_):
        assert current_review() is panel.loop.review
        target.Shape.hashCode.return_value = 3
        return GeometryResult("OK: pass", edited=True, target="Part.Body")

    panel.dispatch.side_effect = edit
    result = panel.run(tool)
    assert result.reviewed and current_review() is None
    panel.loop.review.on_edit.assert_called_once_with("Part.Body")
    assert panel.views["Part"].method_calls == [call.fitAll()]
    assert not panel.views["Drawing"].method_calls
    panel.loop.update_document_context.assert_called_once_with("Drawing,Part")


@pytest.mark.parametrize("tool", ["apply_features", "execute_code"])
@pytest.mark.parametrize("result", ["FAIL: invalid", "ERROR: partial edit"])
def test_partial_edits_refresh_context_without_fitting_bad_geometry(panel, result, tool):
    def partial(*_):
        panel.create("Partial")
        return result

    panel.dispatch.side_effect = partial
    assert panel.run(tool) == result
    panel.loop.review.on_edit.assert_not_called()
    assert not panel.views["Partial"].method_calls
    panel.loop.update_document_context.assert_called_once_with("Partial:1")


def test_undo_refreshes_context_without_second_fit(panel):
    panel.create("Part")

    def undo(*_):
        panel.docs.clear()
        panel.create("Restored")
        return "SUCCESS: Document restored"

    panel.dispatch.side_effect = undo
    panel.run("undo_last")
    panel.loop.update_document_context.assert_called_once_with("Restored:1")
    assert not panel.views["Restored"].method_calls


def test_hidden_or_missing_view_does_not_break_dispatch(panel):
    def create_hidden(*_):
        panel.create("Hidden").ViewObject.Visibility = False
        return "OK: pass"

    panel.dispatch.side_effect = create_hidden
    panel.run()
    assert not panel.views["Hidden"].method_calls

    def close_view(*_):
        panel.create("Closed")
        del panel.views["Closed"]
        return "OK: pass"

    panel.dispatch.side_effect = close_view
    assert panel.run() == "OK: pass"
    panel.warn.assert_called_once()
    panel.loop.update_document_context.assert_called_with("Closed,Hidden")
