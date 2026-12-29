"""Parameter table context and previous requirements."""
from __future__ import annotations

from core.parameter_info import ParameterInfo, parameter_index

__all__ = ["ParameterInfo", "parameter_index", "prior_sources"]


def prior_sources(state, previous):
    """Previous goals are reminders, never fresh evidence or new constraints."""
    if not isinstance(previous, dict) or not state or any(
            not state.get(k) or state[k] != previous.get(k) for k in ("target", "identity")):
        return ()
    from agent.design_state import previous_constraints
    try:
        return tuple(row["source"] for row in previous_constraints(previous))
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError, OverflowError):
        return ()
