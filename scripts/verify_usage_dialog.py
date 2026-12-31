"""Exercise the real history button and independent usage fixtures in the isolated workbench."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from unittest.mock import patch


def verify_usage_chunks():
    """Feed deterministic chunks to the same decoder used by the QThread."""
    from ui import panel as module
    from core.llm_client import LlmCancelled

    def chunks(mode):
        yield {"usage": {"prompt_tokens": 20, "completion_tokens": 1}}
        yield {"usage": {"completion_tokens": 5}}
        if mode == "cancel":
            raise LlmCancelled()
        if mode == "error":
            raise RuntimeError("fixture disconnect")
        yield {"choices": [{"delta": {"content": "ok"}, "finish_reason": "stop"}],
               "usage": {"total_tokens": 25}}

    for mode in ("complete", "cancel", "error"):
        done, errors = [], []
        worker = module._LlmCallThread([], [])
        worker.streamDone.connect(done.append)
        worker.error.connect(errors.append)
        with patch.object(module, "call_llm_streaming", return_value=chunks(mode)):
            worker.run()
        assert worker.usage["prompt_tokens"] == 20 and worker.usage["completion_tokens"] == 5
        if mode == "error":
            assert errors and not done
        else:
            assert done and not errors and done[0]["usage"] == worker.usage
            assert bool(done[0].get("interrupted")) == (mode == "cancel")
    print("PASS final usage counts across split messages, errors and cancellation", flush=True)


def verify_usage_dialog(panel, preview=None):
    from PySide6 import QtCore, QtWidgets as W
    from core.turn_stats import totals
    from ui.usage_dialog import UsageDialog

    records = deepcopy(panel._session.turn_stats)
    assert records and totals(records)["requests"] > 0
    before = panel.pages.currentIndex()
    completed, errors = [], []

    def inspect():
        dialog = W.QApplication.activeModalWidget()
        try:
            assert isinstance(dialog, UsageDialog)
            assert dialog.summary == totals(records) and dialog.table.rowCount() == len(records) + 1
            assert not dialog.input_rate.text() and not dialog.output_rate.text()
            assert int(dialog.table.item(0, 2).text().replace(",", "")) == dialog.summary["requests"]
            assert dialog.table.item(0, 8).text().endswith(f"/{dialog.summary['requests']})")
            if preview:
                path = Path(preview)
                dest = path.with_name(path.stem + "-usage.png")
                assert not dest.exists() and dialog.grab().save(str(dest), "PNG")
            completed.append(True)
        except Exception as exc:
            errors.append(exc)
        finally:
            if dialog:
                dialog.reject()

    panel.btn_activity.trigger()
    W.QApplication.processEvents()
    assert panel.btn_history.isVisible() and panel.btn_history.isEnabled()
    QtCore.QTimer.singleShot(150, inspect)
    panel.btn_history.click()
    panel.btn_back.click()
    assert panel.pages.currentIndex() == before and panel.pages.isVisible()
    if errors:
        raise errors[0]
    assert completed and records == panel._session.turn_stats

    one = dict(result="finished", ended=1_700_000_000, requests=1, extractions=0, tools=2, failures=1,
               wall_ms=2000, model_ms=1000, tool_ms=500,
               usage={"prompt_tokens": [1, 1000], "completion_tokens": [1, 250], "total_tokens": [1, 1250]})
    local = dict(one, requests=0, model_ms=0, usage={})
    incomplete = dict(one, usage={"prompt_tokens": [1, 90]})
    with patch("ui.usage_dialog.current_lang", return_value="en"), patch("ui.strings.current_lang", return_value="en"):
        for rows in ([], [local], [one, incomplete], [one, local]):
            dialog = UsageDialog(panel, rows)
            try:
                dialog.resize(640, 480)
                assert not dialog.input_rate.text()
                if not rows or rows == [local]:
                    assert not dialog.input_rate.isEnabled() and "No text" in dialog.cost.text()
                    continue
                dialog.input_rate.setText("2.5")
                assert "Estimated cost" not in dialog.cost.text()
                dialog.output_rate.setText("4")
                if incomplete in rows:
                    assert "Missing" in dialog.cost.text()
                    assert "(1/2)" in dialog.table.item(0, 7).text()
                else:
                    assert dialog.cost.text().endswith("0.0035")
                    dialog.input_rate.setText("0")
                    dialog.output_rate.setText("0")
                    assert dialog.cost.text().endswith(" 0")
                    dialog.input_rate.setText("-1")
                    assert "Estimated cost" not in dialog.cost.text()
            finally:
                dialog.reject()
                dialog.deleteLater()
    assert records == panel._session.turn_stats
    print("PASS session usage history, coverage counts, blank and zero rates, local actions and missing usage",
          flush=True)
