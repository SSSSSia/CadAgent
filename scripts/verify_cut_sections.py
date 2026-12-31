"""Closed geometric controls, distinct from the paired online holdout."""
from __future__ import annotations

import math

REQUESTS = {
    "equal": "这两道槽必须等宽",
    "optional": "两道槽允许不等宽",
    "unspecified": "表面有两道开口",
    "location": "第二处左边界固定在 X=42 mm",
}
# X ranges, equal width required, second low X required, material delta per side.
CONTROLS = (
    ((10, 18, 42, 50), True, True, 0),
    ((9, 19, 43, 49), False, False, 320),
    ((10, 18, 43, 51), True, False, 160),
    ((10, 18, 51, 59), True, False, 1280),
)


def part(spans):
    import Part
    from FreeCAD import Vector
    a, b, c, d = spans
    return Part.makeBox(60, 40, 12).cut(Part.makeBox(b-a, 40, 4, Vector(a, 0, 0))).cut(
        Part.makeBox(d-c, 40, 4, Vector(c, 0, 0)))


def reference_controls():
    """Freeze both the positive cases and the negative cases before adding new measurements."""
    target = part(CONTROLS[0][0])
    rows = []
    for spans, equal, location, delta in CONTROLS:
        shape = part(spans)
        shape.check(True)
        assert shape.isValid() and len(shape.Solids) == 1
        assert math.isclose(shape.Volume, 26240, abs_tol=1e-6)
        assert all(abs(g.Volume-delta) < 1e-6 for g in (shape.cut(target), target.cut(shape)))
        a, b, c, d = spans
        assert ((b-a) == (d-c)) is equal and (c == 42) is location
        expected = dict(equal=equal, optional=None, unspecified=None, location=location)
        rows.append((shape, expected))
    return rows


def inspect_targets():
    from core.design_checks import measure_requirements
    from core.design_requirements import ground_requirements
    from agent.design_state import bare
    observations = []
    for shape, expected in reference_controls():
        for name, text in REQUESTS.items():
            requirements = ground_requirements(text)
            targets = [bare(row) for row in requirements.rows if row["kind"] != "unknown"]
            measured = measure_requirements(shape, targets)
            outcome = ("unknown" if requirements.incomplete else "none" if not measured else
                       measured[0]["status"] if len(measured) == 1 else "ambiguous")
            answer = expected[name]
            wanted = "none" if answer is None else "pass" if answer else "fail"
            observations.append((name, outcome, wanted))
    return observations
