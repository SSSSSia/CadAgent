"""Independent BREP counterexamples to apparently correct local features."""
from __future__ import annotations

import json
import math
from types import SimpleNamespace


def run_material_checks(report):
    import FreeCAD
    from FreeCAD import Vector
    import Part
    from agent.feature_model import _build, check_candidate
    from core.design_checks import measure_requirements
    from core.design_requirements import ground_requirements
    from core.feature_plan import FeatureError

    initial = FreeCAD.listDocuments()

    def check(shape, rows, expected, title):
        shape.check(True)
        actual = measure_requirements(shape, rows)
        report([r["status"] for r in actual] == expected, "Material " + title, str(actual))

    case = ground_requirements(
        "创建长方体，最小角点 (-12,5,8)，尺寸为40×30×20。"
        "顶面向下切一个深7的矩形盲槽，世界坐标 X 从 -9 到 6，Y 从 9 到 19。")
    assert not case.incomplete and case.rows[0]["kind"] == "material", case.rows
    base = Part.makeBox(40, 30, 20, Vector(-12, 5, 8))
    for x, z, status in ((-9, 21, "pass"), (-6, 21, "fail"), (-9, 7, "fail")):
        candidate = base.cut(Part.makeBox(15, 10, 8, Vector(x, 9, z)))
        assert math.isclose(candidate.Volume, 22950)
        assert math.isclose(candidate.Area, 5550)
        check(candidate, case.rows, [status], f"pocket x={x} z={z} identical mass, area and bounds")
    check(base, case.rows, ["fail"], "uncut stock")
    check(base.cut(Part.makeBox(15, 10, 9, Vector(-9, 9, 20))), case.rows, ["fail"], "floor too low")

    case = ground_requirements(
        "在世界 Y=9 的平面上，按世界 (X,Z) 坐标依次连接 "
        "(-9,3)、(23,3)、(23,20)、(14,20)、(14,12)、(5,12)、(5,20)、(-9,20) 并闭合，向 -Y 拉伸14。")
    assert not case.incomplete and case.rows[0]["kind"] == "material", case.rows
    prism = Part.makeBox(32, 14, 17, Vector(-9, -5, 3))
    for x, status in ((5, "pass"), (6, "fail")):
        candidate = prism.cut(Part.makeBox(9, 16, 10, Vector(x, -6, 12)))
        assert math.isclose(candidate.Volume, 6608)
        check(candidate, case.rows, [status], f"notch x={x}")
    check(prism, case.rows, ["fail"], "filled notch")

    # The boss and its hole move together. Their diameters and mutual
    # concentricity alone cannot prove correct world placement.
    text = ("底板沿 X、Y、Z 分别为 50、34、7，底面中心在原点。"
            "顶面上有一个直径 16 的圆柱凸台，沿 Z 向上突出 11，轴线在 X=-9、Y=4。"
            "做一个与凸台同轴的直径 6 的通孔。")
    spec = dict(kind="bore_group", diameter=6, through=True, source="做一个与凸台同轴的直径 6 的通孔")
    case = ground_requirements(text, json.dumps([spec]))
    assert not case.incomplete and case.rows[1]["positions"] == [{"X": -9, "Y": 4}], case.rows
    base = Part.makeBox(50, 34, 7, Vector(-25, -17, 0))
    for x, bx, statuses in ((-9, -9, ["pass", "pass"]), (-8, -8, ["fail", "fail"]),
                            (-9, -8, ["fail", "fail"]), (-8, -9, ["fail", "pass"])):
        candidate = base.fuse(Part.makeCylinder(8, 12, Vector(x, 4, 6)))
        candidate = candidate.cut(Part.makeCylinder(3, 20, Vector(bx, 4, -1)))
        assert math.isclose(candidate.Volume, 11900 + 542 * math.pi)
        check(candidate, case.rows, statuses, f"boss x={x}, hole x={bx}")

    # Independent source for a blind opening, including a through cut
    # of the same diameter and an unexpected extra opening.
    text = ("在世界 X=-13 的平面上，按世界 (Y,Z) 坐标依次连接 "
            "(-7,-6)、(12,-6)、(12,10)、(-7,10) 并闭合，向 +X 拉伸30。"
            "从 X=17 的端面沿 X 轴负方向钻一个直径6深8的盲孔，孔轴位于 Y=4、Z=2。")
    group = dict(kind="bore_group", diameter=6, depth=8, through=False, axis="X",
                 source="沿 X 轴负方向钻一个直径6深8的盲孔")
    case = ground_requirements(text, json.dumps([group]))
    assert not case.incomplete and case.rows[1]["entry"] == dict(side="max", value=17), case.rows
    base = Part.makeBox(30, 19, 16, Vector(-13, -7, -6))
    for x, depth, status in ((9, 9, "pass"), (-14, 9, "fail"), (-14, 32, "fail")):
        candidate = base.cut(Part.makeCylinder(3, depth, Vector(x, 4, 2), Vector(1, 0, 0)))
        if depth == 9:
            assert math.isclose(candidate.Volume, 9120 - 72 * math.pi)
        check(candidate, case.rows, [status, status], f"blind opening x={x}, tool length={depth}")
    candidate = base.cut(Part.makeCylinder(3, 9, Vector(9, 4, 2), Vector(1, 0, 0)))
    extra = candidate.cut(Part.makeCylinder(1, 32, Vector(-14, -4, 5), Vector(1, 0, 0)))
    check(extra, case.rows, ["fail", "pass"], "unrequested second bore")
    missing_entry = dict(case.rows[1])
    del missing_entry["entry"]
    check(candidate, [case.rows[0], missing_entry], ["unknown", "pass"], "unspecified blind opening")

    # No interpretation reply. A finished graph with only the correct blank
    # must fail before publication, even if it has the right outer measures.
    case = ground_requirements(
        "创建外径42的圆柱，底面中心在 (17,9,4)，向 Z 正方向延伸21。"
        "顶面钻一个直径8深6的盲孔，孔轴位于 X=22、Y=7。")
    assert not case.incomplete and case.rows[1]["entry"] == {"side": "max", "value": 25}, case.rows
    model = _build({"nodes": [{"id": "stock", "op": "cylinder", "origin": [17, 9, 4],
                               "radius": 21, "height": 21}], "output": "stock"})
    check(model.shape, case.rows, ["pass", "fail", "pass"], "directed stock without required opening")
    try:
        check_candidate(model, SimpleNamespace(requirements=case))
    except FeatureError as exc:
        report(exc.diagnostic["code"] == "target_mismatch", "Material missing opening blocked before publish")
    else:
        raise AssertionError("Incomplete stock was accepted")
    for z, expected in ((19, "pass"), (3, "fail")):
        candidate = model.shape.cut(Part.makeCylinder(4, 7, Vector(22, 7, z)))
        assert math.isclose(candidate.Volume, math.pi * (21**3 - 4**2 * 6))
        check(candidate, case.rows, ["pass", expected, "pass"], f"named opening z={z}")

    # The same meridian expressed in a translated, reversed basis. Generate
    # candidates from cylinder sectors, independent of the revolve operation.
    case = ground_requirements(
        "截面原点为(3,5,7)，局部 u 沿 +X，v 沿 -Z。"
        "依次连接局部顶点(4,0)、(12,0)、(12,6)、(4,6)并闭合。绕局部 V 轴旋转90度。")
    assert not case.incomplete and case.rows[0]["regions"][0]["angle"] == -90, case.rows
    center, axis = Vector(3, 5, 1), Vector(0, 0, 1)
    for rotation, expected in ((-90, "pass"), (0, "fail"), (90, "fail")):
        candidate = Part.makeCylinder(12, 6, center, axis, 90)
        candidate = candidate.cut(Part.makeCylinder(4, 8, Vector(3, 5, 0)))
        candidate.rotate(center, axis, rotation)
        assert math.isclose(candidate.Volume, 192 * math.pi)
        check(candidate, case.rows, [expected], f"signed local sweep azimuth={rotation}")
    report(initial == FreeCAD.listDocuments(), "Material checks do not publish any document")
