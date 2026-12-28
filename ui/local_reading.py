"""Create compact, display-only readings for the literal offline measurement command."""
from __future__ import annotations

from typing import NamedTuple

from ui.strings import t


class Reading(NamedTuple):
    state: str
    title: str
    summary: str
    detail: str


def reading_summary(shape, fields, mismatch=False):
    box = shape.optimalBoundingBox(False, False)
    lo = [getattr(box, k + "Min") for k in "XYZ"]
    hi = [getattr(box, k + "Max") for k in "XYZ"]
    size = " × ".join(f"{b-a:.9g}" for a, b in zip(lo, hi)) + " mm"
    center = "(" + ", ".join(f"{(b+a)/2:.9g}" for a, b in zip(lo, hi)) + ") mm"
    readings = dict(size=(t("read_size"), size), center=(t("read_center"), center),
                    volume=(t("read_volume"), f"{shape.Volume:.9f}".rstrip("0").rstrip(".") + " mm³"),
                    solid_count=(t("read_solids"), str(len(shape.Solids))))
    if not fields:
        return " · ".join(readings[key][1] for key in ("size", "volume")) + " · " + t("read_n", n=len(shape.Solids))
    key, value = next(iter(fields.items()))
    label, actual = readings[key]
    if not mismatch:
        return f"{label}　{actual}　" + t("read_matches")
    target = {
        "size": lambda: " × ".join(f"{v:.9g}" for v in value) + " mm",
        "center": lambda: "(" + ", ".join(f"{v:.9g}" for v in value) + ") mm",
        "volume": lambda: f"{value:.9f}".rstrip("0").rstrip(".") + " mm³",
        "solid_count": lambda: str(value),
    }[key]()
    return t("read_deviation", field=label, target=target, actual=actual)
