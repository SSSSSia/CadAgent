"""Host-only edit boundaries. Never accept authorization from a tool argument."""
from __future__ import annotations

import math
import re

from core.local_changes import validate_regions

_NUMBER = r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?"
_POINT = r"\(\s*(" + _NUMBER + r")\s*,\s*(" + _NUMBER + r")\s*,\s*(" + _NUMBER + r")\s*\)"
_BOX = re.compile(_POINT + r"\s*(?:到|至|->|to)\s*" + _POINT + r"\s*(?:mm|毫米)?", re.I)
_BOUNDARY = re.compile(r"修改范围|\bedit\s+bounds\b", re.I)
_NORMAL = str.maketrans("（），：；", "(),:;")


def split_bounds(text):
    """Recognize a separate, explicit suffix in world mm, or fail closed.

    Example: ...；修改范围 (-2,-2,0) 到 (2,2,10) | (6,-2,0) 到 (10,2,10)
    """
    marker = _BOUNDARY.search(text)
    if not marker:
        return text, None
    prefix = text[:marker.start()].rstrip(" \t")
    if not prefix.endswith((";", "；", "\n")) or not prefix[:-1].strip():
        if not re.search(r"[（(\[：:0-9]", text[marker.end():]):
            return text, None
        raise ValueError("Use a separate edit bounds clause.")
    request = prefix[:-1].strip()
    raw = text[marker.end():].translate(_NORMAL).strip().removeprefix(":").removesuffix("。")
    boxes = []
    for pair in raw.split("|"):
        match = _BOX.fullmatch(pair.strip())
        if not match or len(boxes) >= 64:
            raise ValueError("Expected world-space bounds in mm.")
        values = list(map(float, match.groups()))
        boxes.append({"min": values[:3], "max": values[3:]})
    validate_regions(boxes)
    return request, boxes


def named_patch(text):
    """The explicit local command accepts only unique named numbers, never Python."""
    request, boxes = split_bounds(text)
    command, *body = request.split(maxsplit=1)
    if command.lower() != "/edit" or not body:
        raise ValueError("Expected /edit name=number.")
    values = {}
    for field in body[0].translate(_NORMAL).split(","):
        key, sep, value = field.partition("=")
        key, value = key.strip(), value.strip()
        if (not sep or not key.isidentifier() or key in values or len(values) >= 128
                or not re.fullmatch(_NUMBER, value) or not math.isfinite(float(value))):
            raise ValueError("Expected one finite number per named parameter.")
        values[key] = float(value)
    return values, boxes
