"""The modal editor's temporary scene and previous-requirements report, without Qt."""
from __future__ import annotations

import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tests.helpers import load_module
from ui.feature_preview import FeaturePreview
from ui.panel_params import _PanelParamsMixin, feature_error_message
from ui.strings import t


class Group:
    def __init__(self):
        self.children = []
        self.refs = 0

    def addChild(self, node):
        self.children.append(node)

    def removeChild(self, node):
        self.children.remove(node)

    def findChild(self, node):
        return self.children.index(node) if node in self.children else -1

    def ref(self):
        self.refs += 1

    def unref(self):
        self.refs -= 1


@pytest.fixture
def scene(monkeypatch):
    original = object()
    graph = Group()
    graph.addChild(original)
    view = SimpleNamespace(getSceneGraph=lambda: graph)
    gui = SimpleNamespace(getDocument=lambda name: SimpleNamespace(activeView=lambda: view))
    obj = SimpleNamespace(ID=5, CadAgentPlan="plan", Shape=SimpleNamespace(hashCode=lambda: 3))
    doc = SimpleNamespace(Name="Main", Uid="doc", getObject=lambda name: obj)
    observers = []
    app = SimpleNamespace(ActiveDocument=doc, addDocumentObserver=observers.append,
                          removeDocumentObserver=observers.remove)
    coin = SimpleNamespace(SoSeparator=Group, SoMaterial=Mock, SoCoordinate3=Mock, SoIndexedFaceSet=Mock,
                           SoDepthBuffer=Mock, SoPickStyle=Mock(UNPICKABLE=8))
    monkeypatch.setenv("CADAGENT_LANG", "en")
    for key, value in {"FreeCAD": app, "FreeCADGui": gui, "pivy": SimpleNamespace(coin=coin)}.items():
        monkeypatch.setitem(sys.modules, key, value)
    shape = Mock()
    shape.BoundBox.DiagonalLength = 20
    shape.copy.return_value.tessellate.return_value = (
        [SimpleNamespace(x=x, y=y, z=2) for x, y in ((0, 0), (0, 1), (1, 1))], [(0, 1, 2)]
    )
    result = dict(added=shape, removed=shape, added_volume=20, removed_volume=10, rebuilt=["a"])
    state = {"target": "Main.obj", "identity": "doc:5", "record": "plan"}
    return SimpleNamespace(graph=graph, app=app, view=view, obj=obj, original=original, observers=observers,
                           overlay=FeaturePreview(state), state=state, result=result)


def assert_clean(scene):
    assert scene.graph.children == [scene.original] and scene.graph.refs == 0
    assert not scene.observers and not scene.overlay.current()


def test_preview_shades_two_detached_meshes_without_picking_or_history(scene):
    preview = scene.overlay
    preview.show(scene.result)
    assert preview.current() and scene.graph.children == [scene.original, preview.node]
    style, depth, added, removed = preview.node.children
    style.style.setValue.assert_called_once_with(8)
    depth.test.setValue.assert_called_once_with(False)
    depth.getField.assert_called_once_with("write")
    depth.getField.return_value.setValue.assert_called_once_with(False)
    assert added.children[0].diffuseColor.setValue.call_args != removed.children[0].diffuseColor.setValue.call_args
    added.children[2].coordIndex.setValues.assert_called_once_with(0, 4, [0, 1, 2, -1])
    scene.result["added"].tessellate.assert_not_called()
    preview.show(dict(scene.result, removed=None))
    assert len(preview.node.children) == 3 and scene.graph.refs == 1
    assert scene.observers == [preview]
    preview.clear()
    preview.clear()
    assert_clean(scene)


@pytest.mark.parametrize("event", ["switch", "closed", "replace", "shape", "record", "view", "notify"])
def test_cleanup_uses_original_scene_when_target_or_view_lost(scene, event):
    preview = scene.overlay
    preview.show(scene.result)
    if event == "switch":
        scene.app.ActiveDocument = None
    elif event == "closed":
        preview.slotDeletedDocument(scene.app.ActiveDocument)
    elif event == "replace":
        scene.obj.ID += 1
    elif event == "shape":
        scene.obj.Shape.hashCode = lambda: 4
    elif event == "record":
        scene.obj.CadAgentPlan = "new plan"
    elif event == "view":
        scene.view.getSceneGraph = Group
    else:
        preview.slotActivateDocument(SimpleNamespace(Name="Other"))
    assert not preview.current()
    preview.clear()
    assert_clean(scene)


@pytest.mark.parametrize("error", ["mesh", "commit", "stale", "no_view"])
def test_failed_second_preview_never_leaves_first_or_partial_overlay(scene, error):
    scene.overlay.show(scene.result)
    if error == "mesh":
        scene.result["added"].copy.return_value.tessellate.return_value = ([], [])
    elif error == "commit":
        scene.app.addDocumentObserver = Mock(side_effect=RuntimeError("observer"))
    elif error == "stale":
        scene.obj.ID += 1
    else:
        scene.view.getSceneGraph = lambda: None
    with pytest.raises((RuntimeError, ValueError)):
        scene.overlay.show(scene.result)
    assert_clean(scene)


@pytest.mark.parametrize("field", [None, "target", "identity"])
def test_document_hook_only_rechecks_identical_target(scene, monkeypatch, field):
    backend = Mock(return_value=scene.result)
    for key, mod in {
        "agent.feature_model": SimpleNamespace(preview_changes=backend),
        "agent.tools": SimpleNamespace(dispatch_tool=Mock()),
        "core.doc_analyzer": SimpleNamespace(analyze_all_documents=Mock(), analyze_document=Mock()),
        "core.logger": SimpleNamespace(log_warning=Mock()),
    }.items():
        monkeypatch.setitem(sys.modules, key, mod)
    module = load_module("preview_doc", "ui", "panel_document.py")
    previous = dict(target="Main.obj", identity="doc:5", revision=2)
    if field:
        previous[field] = "another"
    assert module.preview_panel_features(scene.state, {"r": 2}, previous) is scene.result
    backend.assert_called_once_with(scene.state, {"r": 2}, design_state=None if field else previous)


@pytest.fixture
def module(monkeypatch):
    monkeypatch.setitem(sys.modules, "PySide6", SimpleNamespace(
        QtWidgets=SimpleNamespace(QDialog=object), QtCore=None,
    ))
    return load_module("dialog_preview", "ui", "params_dialog.py")


def test_report_is_escaped_and_replaced_on_failure_or_document_switch(scene, module):
    dialog = object.__new__(module.ParamsDialog)
    for field in ("_watch", "_legend", "_report", "_ok_button", "hint", "_move_beside_preview", "palette"):
        setattr(dialog, field, Mock())
    dialog._overlay = scene.overlay
    dialog._preview = Mock(return_value={"r": 2})
    dialog.palette.return_value.color.return_value.lightness.return_value = 200
    scene.result["report"] = {"rows": [dict(source="<x>", measured=10, status="fail")]}
    dialog._preview_provider = Mock(return_value=scene.result)
    dialog._show_preview()
    assert scene.overlay.current()
    report = dialog._report.setHtml.call_args.args[0]
    assert "&lt;x&gt;" in report and t("feature_preview_report") in report
    assert "20 mm³" in dialog._legend.setText.call_args.args[0]
    scene.obj.ID += 1
    dialog._check_preview()
    dialog._ok_button.setEnabled.assert_called_with(False)
    dialog._report.hide.assert_called()
    assert_clean(scene)
    dialog._preview_provider.side_effect = ValueError("invalid draft")
    dialog._show_preview()
    assert "invalid draft" in dialog.hint.setText.call_args.args[0]
    assert_clean(scene)


@pytest.mark.parametrize("available", [True, False])
def test_committed_edit_reassesses_prior_requirements_without_publishing_another_turn(scene, monkeypatch, available):
    previous = dict(identity="doc:5", target="Main.obj", revision=2, constraints=[{"source": "width 50"}])
    report = dict(revision=2, rows=[dict(source="width 50", status="fail", measured=48)])
    backend = Mock(return_value=report, side_effect=None if available else RuntimeError("stale"))
    monkeypatch.setitem(sys.modules, "agent.feature_model", SimpleNamespace(reassess_change=backend))
    panel = _PanelParamsMixin()
    panel._session = SimpleNamespace(design_state=previous, design_reports=[])
    panel._insert_html, panel._append_design_report, panel._append_system_msg = Mock(), Mock(), Mock()
    panel._recheck_manual_edit(scene.state)
    backend.assert_called_once_with(scene.state, previous)
    if available:
        panel._insert_html.assert_not_called()
        panel._append_design_report.assert_called_once_with(dict(report, _caption=t("feature_recheck_report")))
        assert "_caption" not in report
    else:
        panel._append_design_report.assert_not_called()
        panel._append_system_msg.assert_called_once_with(t("feature_recheck_failed"))
    assert not panel._session.design_reports


@pytest.mark.parametrize("lang", ["en", "zh"])
def test_attach_shows_input_reference_and_nested_parameter_dependencies(module, monkeypatch, lang):
    monkeypatch.setenv("CADAGENT_LANG", lang)
    plan = dict(params={"r": 2, "h": 3, "dx": 1}, output="positioned", nodes=[
        dict(id="base", op="cylinder", height="$h", radius="$r"),
        dict(id="pin", op="box", size=[2, 2, 1]),
        dict(id="positioned", op="attach", input="pin", offset=["$dx", 0, 0],
             reference=dict(node="base", kind="plane", position=[0, 0, {"terms": {"h": 1}}],
                            adjacent=dict(kind="circle", radius="$r"))),
    ])
    assert list(module._feature_rows(plan))[-1] == ("positioned", "attach", "pin, base, $dx, $h, $r")
    assert t("feature_op_attach") != "feature_op_attach"
    for code in ("missing_reference", "ambiguous_reference"):
        error = ValueError("reason")
        error.diagnostic = dict(code=code, path="positioned.reference")
        assert "positioned.reference" in feature_error_message(error)
