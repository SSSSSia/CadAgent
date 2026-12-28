"""Camera commands must never touch model geometry or invoke vision."""
from __future__ import annotations

import json
import sys
from unittest.mock import Mock, call

import pytest

from tests.helpers import load_module

set_view = load_module("camera_tool", "agent", "view_tool.py").set_view


@pytest.fixture
def gui(monkeypatch):
    gui = Mock()
    monkeypatch.setitem(sys.modules, "FreeCADGui", gui)
    # No geometry API should be necessary, even with no document open.
    monkeypatch.setitem(sys.modules, "FreeCAD", Mock(spec=[]))
    monkeypatch.setitem(sys.modules, "core.vision_client", Mock(spec=[]))
    return gui


def test_no_document_or_3d_view(gui):
    gui.activeDocument.return_value = None
    assert set_view("{}").startswith("ERROR: No active document")
    gui.activeDocument.return_value = Mock()
    gui.activeDocument.return_value.activeView.return_value = None
    assert set_view("{}").startswith("ERROR: No active 3D view")
    gui.activeDocument.return_value.activeView.return_value = object()
    assert set_view("{}").startswith("ERROR: No active 3D view")


def test_default_only_fits_the_camera(gui):
    result = set_view("{}")
    assert result.startswith("OK:")
    assert gui.mock_calls == [
        call.activeDocument(), call.activeDocument().activeView(),
        call.activeDocument().activeView().fitAll(),
    ]


@pytest.mark.parametrize(("orientation", "method"), [
    ("current", None),
    ("top", "viewTop"),
    ("bottom", "viewBottom"),
    ("front", "viewFront"),
    ("back", "viewRear"),
    ("left", "viewLeft"),
    ("right", "viewRight"),
    ("isometric", "viewIsometric"),
])
@pytest.mark.parametrize("fit", [True, False])
def test_only_allowed_camera_methods_are_called(gui, orientation, method, fit):
    result = set_view(json.dumps({"orientation": orientation, "fit": fit}))
    assert result.startswith("OK:")
    expected = [call.activeDocument(), call.activeDocument().activeView()]
    if method:
        expected.append(getattr(call.activeDocument().activeView(), method)())
    if fit:
        expected.append(call.activeDocument().activeView().fitAll())
    assert gui.mock_calls == expected


@pytest.mark.parametrize("args", [
    "invalid", "[]", '{"fit":1}', '{"fit":"false"}', '{"orientation":[]}',
    '{"orientation":"saveImage"}', '{"code":"create"}',
])
def test_invalid_requests_leave_the_camera_and_document_alone(gui, args):
    assert set_view(args).startswith("ERROR:")
    assert not gui.mock_calls
