"""Initial camera for a new design, chosen from measured access directions."""
from __future__ import annotations


def viewing_direction(readings):
    """Favor views into a passage with a secondary tilt toward open faces.

    A camera direction is a presentation choice only. Never feed a view or a
    projection back into geometric evidence.
    """
    if not readings or any(row.get("status") != "pass" for row in readings):
        return
    # In the absence of a preference use a conventional three-quarter view.
    weights = [1., -1., 1.]
    preferred = {}
    passage = None
    for row in readings:
        spec = row["spec"]
        if spec["kind"] == "opening":
            axis = spec["axis"]
            if spec.get("backed") or axis[-1] not in preferred:
                preferred[axis[-1]] = axis[0]
        elif spec["kind"] == "sections" and not passage:
            clear = set(spec["clear"])
            for key in "XYZ":
                if clear == {"+"+key, "-"+key}:
                    passage = key
                    # Prefer the side of an off-center passage with an
                    # outward material boundary, leaving the other end visible.
                    for d in spec["material"]:
                        if not any(v != d and v[-1] == d[-1] for v in spec["material"]):
                            preferred.setdefault(d[-1], d[0])
                    break
    if not passage and not preferred:
        return
    for i, k in enumerate("XYZ"):
        if k in preferred:
            weights[i] = 1. if preferred[k] == "+" else -1.
        if passage and k != passage:
            weights[i] *= .42 if k == "Z" else .28
    return tuple(weights)
