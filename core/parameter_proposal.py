"""Exchange revision-bound numeric parameter changes, never code or authority."""
from __future__ import annotations

import json
import math

from core.contract_check import _unique
from core.contract_files import digest
from core.feature_plan import impacted
from core.parameter_info import parameter_index


SCHEMA = "cadagent.edit/1"
LIMIT = 256 * 1024


def _encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()


def revision(target, identity, record):
    return digest(_encode([target, identity, record]))


def _basis(state):
    plan = state["plan"]
    params = plan["params"]
    if not params:
        raise ValueError("No editable parameters")
    fields = parameter_index(params, plan)
    return dict(schema=SCHEMA,
                revision_sha256=revision(state["target"], state["identity"], state["record"]),
                parameters={key: dict(current=params[key], dimension=info.dimension, drives=list(info.fields),
                                      affects=list(info.affected)) for key, info in fields.items()})


def export_template(state):
    """Only the changes object is writable. The user supplies checks separately."""
    raw = (json.dumps(dict(_basis(state), changes={}), indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode()
    if len(raw) > LIMIT:
        raise ValueError("Template too large")
    return raw


class StaleProposal(ValueError):
    pass


def read_proposal(state, raw):
    if not isinstance(raw, bytes) or not 0 < len(raw) <= LIMIT:
        raise ValueError("Invalid proposal size")
    obj = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique)
    if not isinstance(obj, dict) or obj.keys() != {"schema", "revision_sha256", "parameters", "changes"}:
        raise ValueError("Invalid proposal")
    changes = obj.pop("changes")
    if _encode(obj) != _encode(_basis(state)):
        raise StaleProposal("Parameter basis changed")
    params = state["plan"]["params"]
    if (not isinstance(changes, dict) or not 1 <= len(changes) <= 128 or not changes.keys() <= params.keys()
            or any(type(val) not in (float, int) or not math.isfinite(val) or params[key] == val
                   for key, val in changes.items())):
        raise ValueError("Expected changed, existing numeric parameters")
    plan = {**state["plan"], "params": {**params, **changes}}
    if not impacted(plan, changes):
        raise ValueError("No feature affected")
    return changes
