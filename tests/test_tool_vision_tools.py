"""Branch coverage for the two vision tools (S11-R5).

_tool_capture_view and _tool_analyze_image were the only registered tools
with zero test coverage — both collect paths, the error branches, and the
argument validation are exercised here with MagicMock FreeCADGui and a
stubbed vision client. PySide6 is not installed in the test environment,
so _call_vision_offthread takes its synchronous fallback.
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock

import pytest

from tests.helpers import load_tools_module

TOOLS, _FC, _FCGUI = load_tools_module()


@pytest.fixture()
def vision_stub(monkeypatch):
    """Replace core.vision_client.analyze_image with a recorder."""
    import core.vision_client as vc
    calls = {}

    def fake_analyze(image_base64, prompt, mime_type="image/png"):
        calls["prompt"] = prompt
        calls["mime"] = mime_type
        calls["b64_len"] = len(image_base64)
        return "VISION-OK"

    monkeypatch.setattr(vc, "analyze_image", fake_analyze)
    return calls


def _gui_doc_with_saver():
    view = MagicMock()

    def fake_save(path, w, h, mode):
        with open(path, "wb") as f:
            f.write(b"\x89PNG-fake-viewport-bytes")

    view.saveImage.side_effect = fake_save
    gui_doc = MagicMock()
    gui_doc.activeView.return_value = view
    return gui_doc, view


class TestCaptureView:
    def test_no_active_document(self, vision_stub):
        _FCGUI.activeDocument = MagicMock(return_value=None)
        result = TOOLS._tool_capture_view("{}")
        assert result.startswith("ERROR: No active 3D view")

    def test_save_image_capture_reaches_vision(self, vision_stub):
        gui_doc, view = _gui_doc_with_saver()
        _FCGUI.activeDocument = MagicMock(return_value=gui_doc)
        result = TOOLS._tool_capture_view(json.dumps({"prompt": "check the flange"}))
        assert result == "VISION-OK"
        assert vision_stub["prompt"] == "check the flange"
        assert vision_stub["mime"] == "image/png"
        assert vision_stub["b64_len"] > 0
        view.viewIsometric.assert_not_called()
        view.fitAll.assert_not_called()

    def test_disabled_vision_returns_local_measurements(self, monkeypatch):
        import sys
        from types import SimpleNamespace
        from core import vision_client
        gui_doc, view = _gui_doc_with_saver()
        _FCGUI.activeDocument = MagicMock(return_value=gui_doc)
        monkeypatch.setattr(vision_client, "analyze_image",
                            lambda *a, **kw: "ERROR: Vision API HTTP 403: Model disabled.")
        monkeypatch.setitem(sys.modules, "core.doc_analyzer", SimpleNamespace(
            analyze_document=lambda doc, concise: "Measured features" if concise else "",
        ))
        result = TOOLS._tool_capture_view("{}")
        assert result.startswith("ERROR: Vision API HTTP 403")
        assert "capture succeeded" in result and "Measured features" in result
        view.viewIsometric.assert_not_called()
        view.fitAll.assert_not_called()


class TestAnalyzeImage:
    def test_missing_path(self, vision_stub):
        result = TOOLS._tool_analyze_image("{}")
        assert result.startswith("ERROR: image_path is required")

    def test_not_found(self, vision_stub):
        result = TOOLS._tool_analyze_image(
            json.dumps({"image_path": "Z:/definitely/missing.png"})
        )
        assert result.startswith("ERROR: Image file not found")

    def test_unsupported_format(self, vision_stub, tmp_path):
        image = tmp_path / "img.gif"
        image.write_bytes(b"fake")
        result = TOOLS._tool_analyze_image(json.dumps({"image_path": str(image)}))
        assert result.startswith("ERROR:")
        assert "Unsupported image format" in result

    def test_png_reaches_vision(self, vision_stub, tmp_path):
        image = tmp_path / "img.png"
        image.write_bytes(b"fake-png")
        result = TOOLS._tool_analyze_image(
            json.dumps({"image_path": str(image), "prompt": "read the dims"})
        )
        assert result == "VISION-OK"
        assert vision_stub["prompt"] == "read the dims"
