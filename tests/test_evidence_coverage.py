"""Layout verification requires source coverage and independent material evidence."""

from copy import deepcopy
import json
import math
from types import SimpleNamespace

import pytest

from agent.completion import completion_coverage
from core.design_requirements import ground_requirements


def _inventory(axis, box):
    # Arbitrary translation and starting angle, with axis-dependent world bounds.
    k = "XYZ".index(axis)
    i, j = [n for n in range(3) if n != k]
    origin = [17, -23, 8]
    origin[k] = 8
    bounds = {a: [c-35, c+35] for a, c in zip("XYZ", origin)}
    bounds[axis] = [2, 14]
    holes = []
    for n in range(5):
        angle = .4 + n * math.tau / 5
        center = origin.copy()
        center[i] += 20 * math.cos(angle)
        center[j] += 20 * math.sin(angle)
        holes.append(dict(axis=axis, center=center, through=True, depth=12, radius=2, steps=[[2, 12]]))
    volume = 12 * ((70**2 if box else math.pi * 35**2) - len(holes) * math.pi * 2**2)
    return dict(bounds=bounds, full_cylinder_axis=None if box else axis, unsupported=[],
                outer=[] if box else [dict(axis=axis, diameter=70)], volume=volume,
                solid_count=1, holes=holes, hole_count=len(holes))


def _review(axis="Z", *, box=False, named=False, bound=True, add="", phrase="在分布圆40上均布5个直径4通孔"):
    label = "长宽厚"["XYZ".index(axis)]
    base = "创建长70、宽70、高12的实体" if box else f"创建外径70、{label}12"
    quote = (f"沿{axis}轴" if named else "") + phrase
    request = f"{base}，{quote}的零件" + (f"，{axis}min=2" if bound else "") + add
    group = dict(source=quote, kind="bore_group", count=5, diameter=4, pcd=40, through=True, uniform=True)
    if named:
        group["axis"] = axis
    proposals = [group] if box else [dict(source="外径70", kind="outer_diameter", value=70), group]
    requirements = ground_requirements(request, json.dumps(proposals))
    assert not requirements.incomplete
    # Deliberately leave all rows marked 'pass' even on bad inventory:
    # the coverage decision must not rely only on these flags or the prose.
    rows = [dict(row, status="pass", measured="value") for row in requirements.rows]
    target = "Doc.Result"
    return SimpleNamespace(text=request, target=target, revision=1, collecting=False, inspection=False,
                           rejected=None, conflict=False, restoration_failed=False, baseline=None, preserve=False,
                           requirements=requirements, report=dict(target=target, revision=1, rows=rows),
                           live=dict(target=target, identity="id:9", snapshot=_inventory(axis, box)))


@pytest.mark.parametrize("axis", list("XYZ"))
@pytest.mark.parametrize("phrase", [
    "沿直径4cm的节圆均布5个直径4通孔",
    "在分布圆直径40上均匀分布五个直径0.4cm的贯穿孔",
    "孔距圆40上等角分布5个通孔直径4",
])
def test_layout_with_independently_directed_stock_and_unit_conversion(axis, phrase):
    review = _review(axis, phrase=phrase)
    before = deepcopy(review)
    assert completion_coverage(review, review.text)["complete"]
    assert review == before


def test_layout_on_nonrotational_stock_requires_its_own_axis():
    review = _review(box=True, named=True, bound=False)
    assert completion_coverage(review, review.text)["complete"]
    for pending in (_review(box=True), _review(bound=False)):
        result = completion_coverage(pending, pending.text)
        assert not result["complete"]
        assert result["unconfirmed"] == [len(pending.requirements.rows) - 1]


@pytest.mark.parametrize("damage", [
    "axis", "angle", "radius", "translation", "diameter", "through", "missing",
    "extra", "step", "missing_material", "outer", "unsupported", "short", "displaced",
])
def test_readings_cannot_authorize_a_different_or_unproven_layout(damage):
    review = _review()
    snapshot = review.live["snapshot"]
    holes = snapshot["holes"]
    first = holes[0]
    if damage == "axis":
        first["axis"] = "X"
    elif damage == "angle":
        first["center"][0] = 17 + 20 * math.cos(.47)
        first["center"][1] = -23 + 20 * math.sin(.47)
    elif damage == "radius":
        for h in holes:
            for i, origin in enumerate((17, -23)):
                h["center"][i] = origin + 1.05 * (h["center"][i] - origin)
    elif damage == "translation":
        for h in holes:
            h["center"][1] += .1
    elif damage == "diameter":
        first["radius"] = 2.5
    elif damage == "through":
        first["through"] = False
    elif damage == "short":
        first["depth"] = 10
    elif damage == "displaced":
        for h in holes:
            h["center"][2] += .3
    elif damage == "missing":
        holes.pop()
    elif damage == "extra":
        holes.append(deepcopy(first))
    elif damage == "step":
        first["steps"] = [[2, 6], [2, 6]]
    elif damage == "missing_material":
        snapshot["volume"] -= .5
    elif damage == "outer":
        snapshot["full_cylinder_axis"] = None
    elif damage == "unsupported":
        snapshot["unsupported"] = ["unknown"]
    snapshot["hole_count"] = len(holes)
    assert not completion_coverage(review, review.text)["complete"]


def test_additional_uncovered_work_and_unconfirmed_rows_are_preserved():
    extra = "添加加强筋"
    review = _review(add="，" + extra)
    result = completion_coverage(review, review.text)
    assert not result["complete"] and not result["unconfirmed"]
    gap, = result["uncovered"]
    assert review.text[gap["start"]:gap["end"]] == extra
    review = _review(phrase="分布圆40上均布5个直径4通孔并抛光")
    assert not completion_coverage(review, review.text)["complete"]
    review = _review()
    review.report["rows"][-1]["status"] = "unknown"
    result = completion_coverage(review, review.text)
    assert not result["complete"] and result["unconfirmed"] == [3]
