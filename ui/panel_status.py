"""Status bar mixin for AgentPanel — reactive state display with elapsed time."""
from __future__ import annotations

import time

from PySide6 import QtCore

from ui.strings import t


class _PanelStatusMixin:
    """Centralized status bar management — reactive to actual agent state.

    Observable states:
      idle            → "Ready"
      thinking        → LLM API call in progress
      executing_tool  → a specific tool is running
      stopping        → user requested stop, waiting for thread
    Terminal states (done/failed) set the label directly and stop the timer.
    """

    def _setup_status(self):
        """Initialize status state and timer. Call once from _setup_ui()."""
        self._status_state = "idle"
        self._status_phase_start = 0.0
        self._status_timer = QtCore.QTimer(self)
        self._status_timer.setInterval(500)
        self._status_timer.timeout.connect(self._status_tick)

    def _status_set(self, state):
        """Transition to a new status state and update display immediately."""
        self._status_state = state
        self._status_phase_start = time.time()

        if state == "idle":
            self._status_timer.stop()
            self._status_phase_start = 0.0

        if state in ("thinking", "executing_tool", "stopping"):
            if not self._status_timer.isActive():
                self._status_timer.start()

        self._status_tick()

    def _status_reset(self):
        """Reset to idle state."""
        self._status_set("idle")
        c = self._get_colors()
        self.status_label.setText(t("ready"))
        self.status_label.setToolTip("")
        self.status_label.setStyleSheet(
            f"color:{c.status_idle}; font-size:12px; font-family:'Segoe UI', sans-serif;"
        )

    def _status_tick(self):
        """Timer callback — rebuild and display current status text."""
        text = self._status_format()
        color = self._status_color()
        self.status_label.setText(text)
        self.status_label.setToolTip(text)
        self.status_label.setStyleSheet(
            f"color:{color}; font-size:12px; font-family:'Segoe UI', sans-serif;"
        )

    def _status_format(self):
        """Build status display string from current state."""
        state = self._status_state

        if state == "idle":
            return t("ready")

        elapsed = time.time() - self._status_phase_start if self._status_phase_start else 0
        elapsed_str = self._format_elapsed(elapsed)
        if state in ("thinking", "executing_tool"):
            if self._turn_active:
                # The banner explains the current action on both tabs. Counts
                # and tool metadata belong only to the on-demand activity page.
                total = time.time() - self._loop.start_time if self._loop else elapsed
                return t("chat_elapsed", elapsed=self._format_elapsed(total))
            return t("status_working", elapsed=elapsed_str)

        if state == "stopping":
            return t("status_stopping", elapsed=elapsed_str)

        return t("ready")

    @staticmethod
    def _format_elapsed(seconds):
        """Format elapsed time as '4.5s' or '2m 15s'."""
        if seconds < 60:
            return f"{seconds:.1f}s"
        m = int(seconds // 60)
        s = int(seconds % 60)
        return f"{m}m {s}s"

    def _status_color(self):
        """Return hex color for the current state."""
        c = self._get_colors()
        if self._turn_active and self._status_state in ("thinking", "executing_tool"):
            return c.status_idle
        return {
            "idle": c.status_idle,
            "thinking": c.status_thinking,
            "executing_tool": c.status_executing,
            "stopping": c.status_stopping,
        }.get(self._status_state, c.status_idle)

    def _status_finish(self, success: bool | None, text: str):
        """Terminal status (done/failed/interrupted) — stop timer, set label.

        Single entry point for end-of-turn status so callers stop writing
        status_label directly (S3-D15).
        """
        self._status_timer.stop()
        c = self._get_colors()
        color = c.status_idle if success is None else (c.status_success if success else c.status_error)
        self.status_label.setText(text)
        self.status_label.setToolTip(text)
        self.status_label.setStyleSheet(
            f"color:{color}; font-size:12px; font-family:'Segoe UI', sans-serif;"
        )
