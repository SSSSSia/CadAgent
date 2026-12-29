"""Synthetic CAD tasks and an independent, read-only FreeCAD shape oracle.

Only prompts belong in model input. Offline fixtures exercise execution and
measurement, while the analytic reference values stay outside the agent loop.
"""

from __future__ import annotations

import math


def _expected(bounds, volume, area, inside, outside):
    return dict(
        solid_count=1, bounds=bounds, volume=volume, area=area, inside=inside, outside=outside
    )


def _xyz(kind, source, xyz):
    return [dict(kind=kind, source=source, axis=a, value=v) for a, v in zip("XYZ", xyz)]


def _plate(width, prompt, proposal):
    return {
        "prompt": prompt,
        "proposal": proposal,
        "fixture": (
            f"plate = cq.Workplane('XY').box(80, {width}, 12)\n"
            "result = plate.rarray(48, 1, 2, 1).hole(8).translate((18, -9, 11))\n"
            "cq_show(result, 'Plate')"
        ),
        "expected": _expected(
            [-22, -9 - width / 2, 5, 58, -9 + width / 2, 17],
            80 * width * 12 - 2 * math.pi * 4**2 * 12,
            2 * (80 * width + (80 + width) * 12) + 4 * math.pi * 4 * (12 - 4),
            [[18, -9, 11], [-6, -4.8, 7], [46.2, -9, 15], [56, -10 + width / 2, 9]],
            [[-6, -9, 5.2], [-6, -5.2, 16.8], [42, -9, 16.8], [45.8, -9, 5.2]],
        ),
    }


CASES = (
    {
        "id": "offset_cylinder",
        "turns": [
            {
                "prompt": "单位为毫米。创建一个直径 26、轴线平行于世界 Y 轴的实心圆柱。"
                "两个端面的圆心分别位于 (12, 9, -4) 和 (12, -25, -4)。",
                "proposal": [
                    dict(kind="outer_diameter", axis="Y", value=26,
                         source="直径 26、轴线平行于世界 Y 轴的实心圆柱"),
                ],
                "fixture": (
                    "result = cq.Workplane('XZ', origin=(12, 9, -4)).circle(13).extrude(34)\n"
                    "cq_show(result, 'Cylinder')"
                ),
                "expected": _expected(
                    [-1, -25, -17, 25, 9, 9],
                    math.pi * 13**2 * 34,
                    2 * math.pi * 13 * (34 + 13),
                    [[12, 8, -4], [24.8, -24, -4], [12, -7, 8.8]],
                    [[24, -10, 8], [0, 7, -16]],
                ),
            }
        ],
    },
    {
        "id": "blind_bore",
        "turns": [
            {
                "prompt": "用毫米建一个长方体，沿 X、Y、Z 的尺寸依次为 64、44、16，底面中心在原点。"
                "从顶面往下钻一个直径 12、深 7 的平底盲孔，孔轴位于 X=12、Y=-6。",
                "proposal": [
                    *_xyz("extent", "沿 X、Y、Z 的尺寸依次为 64、44、16", [64, 44, 16]),
                    dict(kind="bore_group", diameter=12, depth=7, through=False,
                         source="从顶面往下钻一个直径 12、深 7 的平底盲孔"),
                    dict(kind="unknown", source="孔轴位于 X=12、Y=-6"),
                ],
                "fixture": (
                    "block = cq.Workplane('XY').rect(64, 44).extrude(16)\n"
                    "result = block.moveTo(12, -6).hole(12, depth=7)\n"
                    "cq_show(result, 'Block')"
                ),
                "expected": _expected(
                    [-32, -22, 0, 32, 22, 16],
                    64 * 44 * 16 - math.pi * 6**2 * 7,
                    2 * (64 * 44 + (64 + 44) * 16) + 2 * math.pi * 6 * 7,
                    [[12, -6, 8.8], [18.2, -6, 12], [0, 0, 15]],
                    [[12, -6, 9.2], [12, -6, 15.8], [17.8, -6, 13]],
                ),
            }
        ],
    },
    {
        "id": "stepped_boss",
        "turns": [
            {
                "prompt": "单位为毫米。底板沿 X、Y、Z 分别为 72、46、8，底面中心在原点。"
                "顶面上有一个直径 22 的圆柱凸台，沿 Z 向上突出 14，轴线在 X=14、Y=3。"
                "做一个与凸台同轴的直径 8 的通孔，贯穿凸台和底板，整体为单个实体。",
                "proposal": [
                    dict(kind="unknown", source="底板沿 X、Y、Z 分别为 72、46、8，底面中心在原点"),
                    dict(kind="unknown", source="顶面上有一个直径 22 的圆柱凸台，沿 Z 向上突出 14，轴线在 X=14、Y=3"),
                    dict(kind="bore_group", diameter=8, through=True,
                         source="做一个与凸台同轴的直径 8 的通孔，贯穿凸台和底板"),
                    dict(kind="solid_count", value=1, source="单个实体"),
                ],
                "fixture": (
                    "base = cq.Workplane('XY').rect(72, 46).extrude(8)\n"
                    "boss = cq.Workplane('XY', origin=(14, 3, 7)).cylinder(15, 11)\n"
                    "bore = cq.Workplane('XY', origin=(14, 3, -1)).cylinder(24, 4)\n"
                    "result = base.union(boss).cut(bore)\n"
                    "cq_show(result, 'Boss')"
                ),
                "expected": _expected(
                    [-36, -23, 0, 36, 23, 22],
                    72 * 46 * 8 + math.pi * (11**2 * 14 - 4**2 * 22),
                    2 * (72 * 46 + (72 + 46) * 8) + 2 * math.pi * (11 * 14 + 4 * (22 - 4)),
                    [[24.8, 3, 21], [14, 7.2, 12], [0, 3, 7.8]],
                    [[14, 3, 0.2], [14, 3, 21.8], [17.8, 3, 9], [25.2, 3, 9], [0, 3, 8.2]],
                ),
            }
        ],
    },
    {
        "id": "resize_plate",
        "turns": [
            _plate(
                36,
                "单位为毫米。创建一块长方体板，整体尺寸按 X、Y、Z 为 80×36×12，"
                "整体中心为 (18, -9, 11)。沿 Z 方向钻两个直径 8 的通孔，"
                "孔轴的世界 XY 坐标分别是 (-6, -9) 和 (42, -9)。",
                [
                    *_xyz("extent", "整体尺寸按 X、Y、Z 为 80×36×12", [80, 36, 12]),
                    *_xyz("center", "整体中心为 (18, -9, 11)", [18, -9, 11]),
                    dict(kind="bore_group", diameter=8, axis="Z", through=True,
                         source="沿 Z 方向钻两个直径 8 的通孔"),
                    dict(kind="unknown", source="孔轴的世界 XY 坐标分别是 (-6, -9) 和 (42, -9)"),
                ],
            ),
            _plate(
                54, "只把这块板的 Y 方向尺寸改为 54 毫米，板的中心、两个通孔及其他尺寸都保持不变。",
                [dict(kind="extent", axis="Y", value=54, source="Y 方向尺寸改为 54 毫米")],
            ),
        ],
    },
)


def _blind_edit(depth, prompt, proposal):
    floor = 30 - depth
    return {
        "prompt": prompt,
        "proposal": proposal,
        "fixture": (
            "body = cq.Workplane('XY', origin=(-20,-6,2)).cylinder(28,18)\n"
            f"result = body.moveTo(7,-4).hole(10, depth={depth})\n"
            "cq_show(result, 'Sleeve')"
        ),
        "expected": _expected(
            [-38, -24, 2, -2, 12, 30],
            math.pi * (18**2 * 28 - 5**2 * depth),
            2 * math.pi * (18 * (18 + 28) + 5 * depth),
            [[-13, -10, floor - 0.2], [-18.2, -10, 29], [-20, -6, 29], [-37.8, -6, 12]],
            [[-13, -10, floor + 0.2], [-13, -10, 29.8], [-8.2, -10, 29], [-3, 11, 10]],
        ),
    }


# Selected explicitly. Never append these to CASES: its fingerprint identifies
# the original baseline, and a held-out task must not enter the default run.
HOLDOUT_CASES = (
    {
        "id": "negative_x_sleeve",
        "turns": [{
            "prompt": "创建一段圆管，单位毫米。起始端面圆心为 (-5,16,7)，沿世界 X 负方向延伸32。"
                      "外径24，沿管轴开同轴通孔直径14。",
            "proposal": [
                dict(kind="unknown", source="起始端面圆心为 (-5,16,7)，沿世界 X 负方向延伸32"),
                dict(kind="outer_diameter", value=24, source="外径24"),
                dict(kind="bore_group", diameter=14, through=True, centered=True,
                     source="同轴通孔直径14"),
            ],
            "fixture": (
                "result = cq.Workplane('YZ', origin=(-37,16,7)).circle(12).circle(7).extrude(32)\n"
                "cq_show(result, 'Sleeve')"
            ),
            "expected": _expected(
                [-37, 4, -5, -5, 28, 19],
                math.pi * (12**2 - 7**2) * 32,
                2 * math.pi * ((12 + 7) * 32 + 12**2 - 7**2),
                [[-36.8, 23.2, 7], [-5.2, 16, -4.8], [-21, 4.2, 7]],
                [[-36.8, 16, 7], [-5.2, 22.8, 7], [-21, 27, 18]],
            ),
        }],
    },
    {
        "id": "offset_recess",
        "turns": [{
            "prompt": "按毫米创建一个长方体，最小角点 (-32,11,-17)，沿 XYZ 正方向的尺寸为54×40×18。"
                      "顶面向下切一个深7的矩形盲槽，世界坐标 X 从 -27 到 -9，Y 从 23 到 37。",
            "proposal": [
                dict(kind="unknown", source="最小角点 (-32,11,-17)"),
                *_xyz("extent", "尺寸为54×40×18", [54, 40, 18]),
                dict(kind="unknown", source="顶面向下切一个深7的矩形盲槽，世界坐标 X 从 -27 到 -9，Y 从 23 到 37"),
            ],
            "fixture": (
                "base = cq.Workplane('XY', origin=(-32,11,-17)).box(54,40,18, centered=False)\n"
                "tool = cq.Workplane('XY', origin=(-27,23,-6)).box(18,14,8, centered=False)\n"
                "cq_show(base.cut(tool), 'Pocket')"
            ),
            "expected": _expected(
                [-32, 11, -17, 22, 51, 1],
                54 * 40 * 18 - 18 * 14 * 7,
                2 * (54 * 40 + (54 + 40) * 18 + (18 + 14) * 7),
                [[-18, 30, -6.2], [-27.2, 30, 0], [-8.8, 30, 0], [-18, 22.8, 0], [-18, 37.2, 0]],
                [[-18, 30, -5.8], [-26.8, 23.2, 0.8], [-9.2, 36.8, 0.8]],
            ),
        }],
    },
    {
        "id": "side_drilled_angle",
        "turns": [{
            "prompt": "做一个单个实体的直角支架，单位毫米。水平板从 (4,-17,6) 到 (45,3,11)。"
                      "在左端加立板，范围为 (4,-17,11) 到 (11,3,36)。"
                      "沿 Y 轴钻直径4的通孔，孔轴位于 X=7.5、Z=29。",
            "proposal": [
                dict(kind="solid_count", value=1, source="单个实体"),
                dict(kind="unknown", source="水平板从 (4,-17,6) 到 (45,3,11)"),
                dict(kind="unknown", source="立板，范围为 (4,-17,11) 到 (11,3,36)"),
                dict(kind="bore_group", diameter=4, through=True, axis="Y", source="沿 Y 轴钻直径4的通孔"),
                dict(kind="unknown", source="孔轴位于 X=7.5、Z=29"),
            ],
            "fixture": (
                "base = cq.Workplane('XY',origin=(4,-17,6)).box(41,20,5,centered=False)\n"
                "wall = cq.Workplane('XY',origin=(4,-17,10)).box(7,20,26,centered=False)\n"
                "bore = cq.Workplane('XZ',origin=(7.5,4,29)).cylinder(22,2)\n"
                "cq_show(base.union(wall).cut(bore), 'Bracket')"
            ),
            "expected": _expected(
                [4, -17, 6, 45, 3, 36],
                (41 * 5 + 7 * 25 - math.pi * 2**2) * 20,
                2 * ((41 + 30) * 20 + 41 * 5 + 7 * 25 + math.pi * 2 * (20 - 2)),
                [[44.8, 0, 10.8], [10.8, -10, 35.8], [7.5, 0, 31.2], [5.3, -15, 29]],
                [[11.2, -10, 11.2], [7.5, -16.8, 29], [7.5, 2.8, 29], [9.3, 0, 29]],
            ),
        }],
    },
    {
        "id": "deepen_eccentric_bore",
        "turns": [
            _blind_edit(
                8,
                "创建外径36的圆柱，底面中心在 (-20,-6,2)，向 Z 正方向延伸28，单位毫米。"
                "顶面钻一个直径10深8的盲孔，孔轴位于 X=-13、Y=-10。",
                [
                    dict(kind="outer_diameter", value=36, source="外径36"),
                    dict(kind="unknown", source="底面中心在 (-20,-6,2)，向 Z 正方向延伸28"),
                    dict(kind="bore_group", diameter=10, depth=8, through=False, source="直径10深8的盲孔"),
                    dict(kind="unknown", source="孔轴位于 X=-13、Y=-10"),
                ],
            ),
            _blind_edit(
                15, "只把盲孔深度改为15毫米，孔径、孔位、圆柱及其他尺寸保持不变。",
                [dict(kind="bore_group", depth=15, through=False, source="盲孔深度改为15毫米")],
            ),
        ],
    },
)


def _side_bore_expected(diameter, depth):
    """A 32 × 24 end face with an 8 × 6 right triangle removed."""
    radius = diameter / 2
    floor = 21 - depth
    section = 32 * 24 - 8 * 6 / 2
    perimeter = 32 + 18 + 10 + 24 + 24
    return _expected(
        [-15, 6, -4, 21, 38, 20],
        section * 36 - math.pi * radius**2 * depth,
        # A blind bore replaces the missing opening disk with its floor.
        2 * section + perimeter * 36 + math.pi * diameter * depth,
        [[floor - 0.2, 17, 11], [-14.8, 37.8, -3.8], [0, 34, 16.8],
         [20.8, 17 + radius + 0.2, 11], [20.8, 17 - radius - 0.2, 11],
         [20.8, 17, 11 + radius + 0.2], [20.8, 17, 11 - radius - 0.2]],
        [[floor + 0.2, 17, 11], [20.8, 17, 11], [0, 34, 17.2], [-14.8, 37.8, 19.8],
         [20.8, 17 + radius - 0.2, 11], [20.8, 17 - radius + 0.2, 11],
         [20.8, 17, 11 + radius - 0.2], [20.8, 17, 11 - radius + 0.2]],
    )


# These controls use the declarative tool's argument format. Only the prompts
# enter an online turn, and all analytic targets remain independent of the plan.
PROFILE_CASES = (
    {
        "id": "notched_oblique_section",
        "turns": [{
            "prompt": "用毫米创建单个实体。截面原点的世界坐标为 (11,-7,5)，"
                      "局部 u 沿世界 +X，v 沿世界 +Z。依次连接局部顶点 "
                      "(0,0)、(30,0)、(30,8)、(24,16)、(14,16)、(14,10)、(8,10)、(8,16)、(0,16)，"
                      "闭合截面。以世界 -Y 为正法向，按有符号距离 -13 拉伸，即向世界 +Y 延伸。",
            "proposal": [
                dict(kind="solid_count", value=1, source="单个实体"),
                dict(kind="unknown", source="截面原点的世界坐标为 (11,-7,5)"),
                dict(kind="unknown", source="依次连接局部顶点 (0,0)、(30,0)、(30,8)、(24,16)、"
                     "(14,16)、(14,10)、(8,10)、(8,16)、(0,16)，闭合截面"),
                dict(kind="unknown", source="以世界 -Y 为正法向，按有符号距离 -13 拉伸"),
            ],
            "fixture": {"plan": {
                "nodes": [{
                    "id": "prism", "op": "extrude", "origin": [11, -7, 5], "plane": "XZ",
                    "profile": [[0, 0], [30, 0], [30, 8], [24, 16], [14, 16], [14, 10],
                                [8, 10], [8, 16], [0, 16], [0, 0]],
                    "distance": -13,
                }],
                "output": "prism",
            }},
            "expected": _expected(
                [11, -7, 5, 41, 6, 21],
                # 30 × 16 rectangle less a 6 × 8 bevel and a 6 × 6 notch.
                (30 * 16 - 6 * 8 / 2 - 6 * 6) * 13,
                2 * 420 + (30 + 8 + 10 + 10 + 6 + 6 + 6 + 8 + 16) * 13,
                [[15, -6.8, 10], [15, 5.8, 10], [22, 0, 14.8], [18.8, -3, 20.8],
                 [25.2, 2, 20.8], [38, 0, 16.8], [40.8, 5.8, 5.2]],
                [[22, 0, 15.2], [19.2, -6.8, 20.8], [24.8, 5.8, 20.8],
                 [38, 0, 17.2], [40.8, -6.8, 20.8]],
            ),
        }],
    },
    {
        "id": "transverse_bore_edits",
        "turns": [
            {
                "prompt": "创建一个带斜边的棱柱，单位毫米。在世界 X=-15 的平面上，"
                          "按世界 (Y,Z) 坐标依次连接 (6,-4)、(38,-4)、(38,14)、(30,20)、(6,20) 并闭合，"
                          "向 +X 拉伸36。从 X=21 的端面沿 X 轴负方向钻一个直径6深9的平底盲孔，"
                          "孔轴位于 Y=17、Z=11。把孔径和孔深分别设为可修改的参数。",
                "proposal": [
                    dict(kind="unknown", source="在世界 X=-15 的平面上，按世界 (Y,Z) 坐标依次连接 "
                         "(6,-4)、(38,-4)、(38,14)、(30,20)、(6,20) 并闭合，向 +X 拉伸36"),
                    dict(kind="unknown", source="从 X=21 的端面"),
                    dict(kind="bore_group", diameter=6, depth=9, axis="X", through=False,
                         positions=[{"Y": 17, "Z": 11}],
                         source="沿 X 轴负方向钻一个直径6深9的平底盲孔，孔轴位于 Y=17、Z=11"),
                ],
                "fixture": {"plan": {
                    "params": {"diameter": 6, "depth": 9},
                    "nodes": [
                        {"id": "stock", "op": "extrude", "plane": "YZ", "origin": [-15, 6, -4],
                         "profile": [[0, 0], [32, 0], [32, 18], [24, 24], [0, 24]], "distance": 36},
                        {"id": "drill", "op": "cylinder", "origin": [22, 17, 11], "axis": "-X",
                         "radius": {"terms": {"diameter": 0.5}},
                         "height": {"terms": {"depth": 1}, "offset": 1}},
                        {"id": "part", "op": "cut", "left": "stock", "right": "drill"},
                    ],
                    "output": "part",
                }},
                "expected": _side_bore_expected(6, 9),
            },
            {
                "prompt": "只把盲孔直径改为10毫米，孔深、孔位和其他尺寸保持不变。",
                "proposal": [dict(kind="bore_group", diameter=10, through=False,
                                  source="盲孔直径改为10毫米")],
                "fixture": {"changes": {"diameter": 10}},
                "expected": _side_bore_expected(10, 9),
            },
            {
                "prompt": "只把盲孔深度改为21毫米，孔径、孔位和其他尺寸保持不变。",
                "proposal": [dict(kind="bore_group", depth=21, through=False,
                                  source="盲孔深度改为21毫米")],
                "fixture": {"changes": {"depth": 21}},
                "expected": _side_bore_expected(10, 21),
            },
        ],
    },
)


def _perforated_plate(bounds, radius, centers):
    """Independent reference for a rectangular plate with disjoint Z bores."""
    x0, y0, z0, x1, y1, z1 = bounds
    w, h, t = x1 - x0, y1 - y0, z1 - z0
    section = w * h - len(centers) * math.pi * radius**2
    perimeter = 2 * (w + h) + len(centers) * 2 * math.pi * radius
    inside = [[x0 + 0.2, y0 + 0.2, z0 + 0.2], [x1 - 0.2, y1 - 0.2, z1 - 0.2]]
    outside = []
    for x, y in centers:
        # Probe both openings and straddle the wall along both transverse axes.
        outside.extend([[x, y, z0 + 0.2], [x, y, z1 - 0.2]])
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            for points, r in ((outside, radius - 0.2), (inside, radius + 0.2)):
                points.append([x + r * dx, y + r * dy, (z0 + z1) / 2])
    return _expected(bounds, section * t, 2 * section + perimeter * t, inside, outside)


def _linear_plate(radius):
    # Positions from the drawing, independent of the pattern step and origin.
    return _perforated_plate([-28, -32, 2, 52, 16, 12], radius,
                             [(39, -17), (21, -11), (3, -5), (-15, 1)])


PATTERN_CASES = (
    {
        "id": "diagonal_hole_row",
        "turns": [
            {
                "prompt": "单位为毫米。创建一块长方体板，整体尺寸按 X、Y、Z 为 80×48×10，"
                          "整体中心为 (12,-8,7)。沿 Z 方向钻 4 个直径 6 的通孔，"
                          "孔轴的世界 XY 坐标依次为 (39,-17)、(21,-11)、(3,-5)、(-15,1)。"
                          "用线性阵列从首孔开始向 X 递减、Y 递增的方向等步长排布，孔径设为可修改的参数。",
                "proposal": [
                    *_xyz("extent", "整体尺寸按 X、Y、Z 为 80×48×10", [80, 48, 10]),
                    *_xyz("center", "整体中心为 (12,-8,7)", [12, -8, 7]),
                    dict(kind="bore_group", count=4, diameter=6, through=True, axis="Z",
                         source="沿 Z 方向钻 4 个直径 6 的通孔"),
                ],
                "fixture": {"plan": {
                    "params": {"diameter": 6},
                    "nodes": [
                        {"id": "plate", "op": "box", "anchor": "center", "origin": [12, -8, 7],
                         "size": [80, 48, 10]},
                        {"id": "drill", "op": "cylinder", "origin": [39, -17, 1], "height": 12,
                         "radius": {"terms": {"diameter": 0.5}}},
                        {"id": "row", "op": "linear_pattern", "input": "drill", "count": 4,
                         "step": [-18, 6, 0]},
                        {"id": "part", "op": "cut", "left": "plate", "right": "row"},
                    ],
                    "output": "part",
                }},
                "expected": _linear_plate(3),
            },
            {
                "prompt": "只把 4 个通孔的直径改为 8 毫米，孔位和其他尺寸保持不变。",
                "proposal": [dict(kind="bore_group", count=4, diameter=8, through=True,
                                  source="4 个通孔的直径改为 8 毫米")],
                "fixture": {"changes": {"diameter": 8}},
                "expected": _linear_plate(4),
            },
        ],
    },
    {
        "id": "negative_half_arc",
        "turns": [{
            "prompt": "单位为毫米。创建一块长方体板，整体尺寸按 X、Y、Z 为 84×76×12，"
                      "整体中心为 (14,9,-3)。沿 Z 方向钻 4 个直径 8 的通孔。"
                      "用环形阵列排布，首孔的世界 XY 坐标为 (34,12)，绕经过世界坐标 (10,12,-3) "
                      "的 +Z 轴按右手定则转过总角度 -180°，等角度排列，首末孔均计入总数。",
            "proposal": [
                *_xyz("extent", "整体尺寸按 X、Y、Z 为 84×76×12", [84, 76, 12]),
                *_xyz("center", "整体中心为 (14,9,-3)", [14, 9, -3]),
                dict(kind="bore_group", count=4, diameter=8, through=True, axis="Z",
                     source="沿 Z 方向钻 4 个直径 8 的通孔"),
                dict(kind="unknown", source="首孔的世界 XY 坐标为 (34,12)"),
                dict(kind="unknown", source="绕经过世界坐标 (10,12,-3) 的 +Z 轴按右手定则转过总角度 -180°"),
            ],
            "fixture": {"plan": {
                "nodes": [
                    {"id": "plate", "op": "box", "anchor": "center", "origin": [14, 9, -3],
                     "size": [84, 76, 12]},
                    {"id": "drill", "op": "cylinder", "origin": [34, 12, -10], "height": 14,
                     "radius": 4},
                    {"id": "arc", "op": "polar_pattern", "input": "drill", "count": 4,
                     "origin": [10, 12, -3], "axis": "Z", "angle": -180},
                    {"id": "part", "op": "cut", "left": "plate", "right": "arc"},
                ],
                "output": "part",
            }},
            # Four inclusive stations at 0, -60, -120, -180 degrees on a 24 mm radius.
            "expected": _perforated_plate(
                [-28, -29, -9, 56, 47, 3], 4,
                [(34, 12), (22, 12 - 12 * math.sqrt(3)), (-2, 12 - 12 * math.sqrt(3)), (-14, 12)],
            ),
        }],
    },
)


FRESH_CASES = (
    {
        "id": "offset_pair_revision",
        "turns": [{
            "prompt": "单位毫米。创建长方体，整体中心 (7,-4,8)，整体尺寸按 X、Y、Z 为 64×30×14。"
                      "沿 Z 轴钻 2 个直径 6 的通孔，孔轴的世界 XY 坐标依次为 (-9,-7)、(23,-1)。",
            "proposal": [dict(kind="bore_group", count=2, axis="Z", diameter=6, through=True,
                              source="沿 Z 轴钻 2 个直径 6 的通孔")],
            "fixture": {"plan": {
                "params": {"radius": 3},
                "nodes": [
                    dict(id="base", op="box", origin=[-25, -19, 1], size=[64, 30, 14]),
                    dict(id="bit", op="cylinder", radius="$radius", start=[-9, -7, 0], end=[-9, -7, 16]),
                    dict(id="pair", op="linear_pattern", input="bit", count=2, step=[32, 6, 0]),
                    dict(id="result", op="cut", left="base", right="pair"),
                ], "output": "result",
            }},
            "expected": _perforated_plate([-25, -19, 1, 39, 11, 15], 3, [(-9, -7), (23, -1)]),
        }, {
            "prompt": "只把两个通孔的直径改为 9 毫米，其余保持不变。",
            "proposal": [dict(kind="bore_group", count=2, diameter=9, through=True,
                              source="两个通孔的直径改为 9 毫米")],
            "fixture": {"changes": {"radius": 4.5}},
            "expected": _perforated_plate([-25, -19, 1, 39, 11, 15], 4.5, [(-9, -7), (23, -1)]),
        }],
    },
    {
        "id": "reversed_section",
        "turns": [{
            "prompt": "单位毫米。以世界坐标 (8,-13,4) 为原点，在 YZ 平面创建闭合轮廓，"
                      "局部顶点依次为 (0,0)、(31,0)、(31,9)、(14,9)、(14,22)、(0,22)。沿世界 X 负方向拉伸 11。",
            "fixture": {"plan": {"nodes": [
                dict(id="section", op="extrude", plane="YZ", origin=[8, -13, 4], distance=-11,
                     profile=[[0, 0], [31, 0], [31, 9], [14, 9], [14, 22], [0, 22]]),
            ], "output": "section"}},
            "expected": _expected([-3, -13, 4, 8, 18, 26], 11 * (31 * 9 + 14 * 13),
                                  2 * (31 * 9 + 14 * 13 + 11 * (31 + 22)),
                                  [[-2.8, 17.8, 12.8], [7.8, 0.8, 25.8], [3, -12.8, 4.2]],
                                  [[0, 1.2, 14], [0, 17, 13.2], [8.2, 0, 6]]),
        }],
    },
)


def _side_depth(depth):
    end = 14-depth
    return _expected(
        [-14, -18, 5, 35, 14, 32], 49*32*27 - math.pi*16*depth,
        2*(49*32 + 49*27 + 32*27) + math.pi*8*depth,
        [[18, end-.25, 17], [22.25, 13, 17], [-13.5, -17.5, 5.5], [18, 13, 21.25]],
        [[18, end+.25, 17], [18, 13, 17], [21.75, 13, 17], [18, 13, 20.75]])


# Frozen before any online run. Inputs, scripted controls and scoring live
# here only. The independent material oracle uses different constructions.
TRANSFER_CASES = (
    {
        "id": "side_depth_revision",
        "turns": [{
            "prompt": "单位毫米。做一个最小角点在 (-14,-18,5) 的长方体，按 X、Y、Z 的尺寸为 49×32×27。"
                      "从 (18,14,17) 沿 Y 负方向钻一个直径 8、深 17 的平底盲孔。",
            "fixture": {"plan": {"params": {"depth": 17}, "nodes": [
                dict(id="block", op="box", size=[49, 32, 27], origin=[-14, -18, 5]),
                dict(id="bit", op="cylinder", origin=[18, 14, 17], radius=4, height="$depth", axis="-Y"),
                dict(id="piece", op="cut", left="block", right="bit")], "output": "piece"}},
            "expected": _side_depth(17),
        }, {
            "prompt": "仅把盲孔深度改成 24 毫米，其余保持不变。",
            "fixture": {"changes": {"depth": 24}},
            "expected": _side_depth(24),
        }],
    },
    {
        "id": "additive_span",
        "turns": [{
            "prompt": "单位毫米。创建长方体，最小角点 (-23,6,-8)，按 X、Y、Z 的尺寸为 28×38×26。"
                      "再加一个半径 6 的实心圆柱，轴线从 (5,30,2) 到 (19,30,2)。合并为一个实体。",
            "fixture": {"plan": {"nodes": [
                dict(id="stock", op="box", size=[28, 38, 26], origin=[-23, 6, -8]),
                dict(id="post", op="cylinder", start=[5, 30, 2], end=[19, 30, 2], radius=6),
                dict(id="whole", op="union", left="stock", right="post")], "output": "whole"}},
            "expected": _expected(
                [-23, 6, -8, 19, 44, 18], 28*38*26 + math.pi*36*14,
                2*(28*38 + 28*26 + 38*26) + math.pi*12*14,
                [[-22.5, 6.5, -7.5], [4.75, 41, 11], [5.25, 30, 2], [18.75, 35.75, 2], [11, 30, -3.75]],
                [[5.25, 12, 0], [12, 36.25, 2], [12, 30, 8.25], [19.25, 30, 2]]),
        }],
    },
)


SPATIAL_CASES = (
    {
        "id": "directional_clearance",
        "turns": [{
            "prompt": "新建一个中空的单一实体。世界原点在内部净空中，从原点沿 -Y 方向开口，"
                      "反向有底，左右和上下都有实体侧壁。具体尺寸自行确定。",
            "fixture": {"intent": {"solids": 1, "assumptions": ["外部 40×30×36，壁厚 3 mm"],
                                   "checks": [dict(kind="opening", at=[0, 0, 0], radius=10, axis="-Y"),
                                              dict(kind="filled", at=[0, 13.5, 0], radius=1)]},
                        "plan": {"nodes": [
                            dict(id="a", op="box", origin=[-20, -15, -18], size=[40, 30, 36]),
                            dict(id="b", op="box", origin=[-17, -16, -15], size=[34, 28, 30]),
                            dict(id="c", op="cut", left="a", right="b")], "output": "c"}},
            # No exterior or volume is prescribed. Only score the stated relations.
            "expected": {"solid_count": 1, "from_origin": {"clear": "-Y", "walls": ["+X", "-X", "+Y", "+Z", "-Z"]}},
        }],
    },
    {
        "id": "enclosed_subtraction",
        "turns": [{
            "prompt": "创建长方体，最小角点 (-18,6,-5)，沿 XYZ 正方向的尺寸为42×30×26 mm。"
                      "从中减去最小角点为 (-10,12,1)、尺寸24×14×12 mm 的长方体，形成封闭空腔。",
            "fixture": {"intent": {"solids": 1, "assumptions": [],
                                   "checks": [dict(kind="sealed_void", at=[2, 19, 7], radius=5),
                                              dict(kind="filled", at=[2, 19, 18], radius=2)]},
                        "plan": {"nodes": [
                            dict(id="a", op="box", origin=[-18, 6, -5], size=[42, 30, 26]),
                            dict(id="b", op="box", origin=[-10, 12, 1], size=[24, 14, 12]),
                            dict(id="c", op="cut", left="a", right="b")], "output": "c"}},
            "expected": _expected(
                [-18, 6, -5, 24, 36, 21], 42*30*26 - 24*14*12,
                2*(42*30 + 42*26 + 30*26 + 24*14 + 14*12 + 24*12),
                [[-10.01, 19, 7], [14.01, 19, 7], [2, 11.99, 7], [2, 26.01, 7], [2, 19, .99], [2, 19, 13.01]],
                [[-9.99, 19, 7], [13.99, 19, 7], [2, 12.01, 7], [2, 25.99, 7], [2, 19, 1.01], [2, 19, 12.99]]),
        }],
    },
    {
        "id": "joined_regions",
        "turns": [{
            "prompt": "单位毫米。新建两个沿世界 XYZ 正方向尺寸均为12×28×20的长方体，"
                      "最小角点分别为 (-22,-14,2) 和 (10,-14,2)。"
                      "用最小角点 (-10,-4,8)、尺寸20×8×8的长方体把两侧连成一体，保留其余空隙。",
            "fixture": {"intent": {"solids": 1, "assumptions": [],
                                   "checks": [dict(kind="connected", at=[-16, 0, 12], to=[16, 0, 12], radius=4),
                                              dict(kind="filled", at=[0, 0, 12], radius=3),
                                              dict(kind="void", at=[0, 9, 12], radius=3)]},
                        "plan": {"nodes": [
                            dict(id="a", op="box", origin=[-22, -14, 2], size=[12, 28, 20]),
                            dict(id="b", op="box", origin=[10, -14, 2], size=[12, 28, 20]),
                            dict(id="c", op="box", origin=[-10, -4, 8], size=[20, 8, 8]),
                            dict(id="d", op="union", left="a", right="c"),
                            dict(id="e", op="union", left="d", right="b")], "output": "e"}},
            "expected": _expected(
                [-22, -14, 2, 22, 14, 22], 2*12*28*20 + 20*8*8,
                4*(12*28 + 12*20 + 28*20) + 4*20*8 - 2*8*8,
                [[-10.01, -13, 21], [10.01, 13, 3], [0, -3.99, 8.01], [0, 3.99, 15.99]],
                [[-9.99, -13, 21], [9.99, 13, 3], [0, -4.01, 12], [0, 0, 16.01]]),
        }],
    },
)


def _attached_end(span):
    return _expected(
        [9, -21, 3, 33+span, -3, 15], 24*18*12 + span*8*4,
        2*(24*18 + 24*12 + 18*12) + 2*span*(8+4),
        [[9.2, -20.8, 3.2], [32.99, -12, 9], [33.01, -15.99, 7.01], [32.99+span, -8.01, 10.99]],
        [[33.01, -16.01, 9], [33.01, -12, 11.01], [33.01+span, -12, 9], [34, -7.99, 10]])


# Held-out dimensions and geometry are used only by the offline fixture
# and independent score. Online input receives just the current user prompt.
RELATION_CASES = (
    {
        "id": "attached_end_revision",
        "turns": [{
            "prompt": "单位毫米。创建最小角点 (9,-21,3)、沿 XYZ 正方向尺寸为 24×18×12 的长方体。"
                      "在它的 +X 端面正中心增加一个长方体凸台，沿 +X 向外伸出 6，"
                      "沿 Y 宽 8、沿 Z 高 4，根部贴合端面。两者连成一体。",
            "fixture": {"intent": {"solids": 1, "assumptions": [], "checks": [
                dict(kind="connected", at=[21, -12, 9], to=[36, -12, 9]),
                dict(kind="material_path", at=[22, -12, 9], to=[37, -12, 9], radius=1.5)]},
                "plan": {"params": {"span": 6}, "nodes": [
                    dict(id="stock", op="box", size=[24, 18, 12], origin=[9, -21, 3]),
                    dict(id="seed", op="box", size=[4, 8, "$span"], origin=[-30, 24, -17]),
                    dict(id="placed", op="attach", input="seed", align="mate",
                         source=dict(kind="plane", direction="-Z"),
                         reference=dict(node="stock", kind="plane", direction="X")),
                    dict(id="end", op="union", left="stock", right="placed")], "output": "end"}},
            "expected": _attached_end(6),
        }, {
            "prompt": "只把凸台沿 +X 的伸出长度从 6 mm 改为 10 mm，保持根部位置、截面和原主体不变。",
            "fixture": {"changes": {"span": 10}},
            "expected": _attached_end(10),
        }],
    },
    {
        "id": "offset_vent",
        "turns": [{
            "prompt": "以下长方体用最小角点和沿 XYZ 正方向的尺寸表示，单位毫米。"
                      "从 (-12,4,-6)、34×24×28 的实体先切去 (-5,10,0)、16×12×14 的长方体，"
                      "再切去 (9,13,10)、15×4×3 的长方体。要求内腔与外界连通，保留单一实体。",
            "fixture": {"intent": {"solids": 1, "assumptions": [], "checks": [
                dict(kind="open_void", at="@inside"),
                dict(kind="clear_path", at=[10, 15, 11.5], to=[21, 15, 11.5], radius=.8)]},
                "plan": {"nodes": [
                    dict(id="stock", op="box", origin=[-12, 4, -6], size=[34, 24, 28]),
                    dict(id="inside", op="box", origin=[-5, 10, 0], size=[16, 12, 14]),
                    dict(id="empty", op="cut", left="stock", right="inside", keep_clear=True),
                    dict(id="exit", op="box", origin=[9, 13, 10], size=[15, 4, 3]),
                    dict(id="body", op="cut", left="empty", right="exit")], "output": "body"}},
            "expected": _expected(
                [-12, 4, -6, 22, 28, 22], 34*24*28 - 16*12*14 - 11*4*3,
                2*(34*24 + 34*28 + 24*28 + 16*12 + 16*14 + 12*14 + 11*(4+3) - 4*3),
                [[-5.01, 16, 7], [11.01, 16, 7], [14, 12.99, 11], [14, 17.01, 11], [21.99, 15, 9.99]],
                [[-4.99, 16, 7], [10.99, 16, 7], [14, 13.01, 11], [14, 16.99, 11], [21.99, 15, 10.01]]),
        }],
    },
)


def assess_directions(shape, expected):
    """Independent ray intersections for a request without prescribed lengths."""
    import FreeCAD
    import Part

    failures = []
    origin = FreeCAD.Vector()
    box = shape.optimalBoundingBox(False, False)
    if (not box.isInside(origin) or shape.isInside(origin, 1e-7, True)
            or shape.distToShape(Part.Vertex(origin))[0] < 1e-6):
        return ["origin_not_in_clearance"]
    for key in [expected["clear"], *expected["walls"]]:
        end = [0, 0, 0]
        end["XYZ".index(key[1])] = (1 if key[0] == "+" else -1) * (box.DiagonalLength + 1)
        line = Part.makeLine(origin, FreeCAD.Vector(*end))
        if key == expected["clear"]:
            if line.distToShape(Part.makeCompound(shape.Faces))[0] < 1e-6:
                failures.append("blocked_" + key)
        else:
            cut = line.common(shape)
            if not any(e.Length > 1e-6 and shape.isInside(e.CenterOfMass, 1e-7, False) for e in cut.Edges):
                failures.append("missing_wall_" + key)
    return failures


def assess(shape, expected) -> list[str]:
    """Compare a world-space Shape with independent analytic and material probes."""
    if shape is None or shape.isNull():
        return ["没有可测量的形体"]
    if not shape.isValid():
        return ["FreeCAD 几何有效性检查失败"]

    import FreeCAD

    issues = []
    if len(shape.Solids) != expected["solid_count"]:
        issues.append(f"实体数实测 {len(shape.Solids)}，预期 {expected['solid_count']}")
    if "from_origin" in expected:
        return issues + assess_directions(shape, expected["from_origin"])
    box = shape.optimalBoundingBox(False, False)
    names = ("XMin", "YMin", "ZMin", "XMax", "YMax", "ZMax")
    metrics = [
        (name, getattr(box, name), value, "mm")
        for name, value in zip(names, expected["bounds"], strict=True)
    ]
    metrics.extend(
        [
            ("体积", shape.Volume, expected["volume"], "mm³"),
            ("表面积", shape.Area, expected["area"], "mm²"),
        ]
    )
    for name, observed, target, unit in metrics:
        if not math.isclose(observed, target, abs_tol=1e-4, rel_tol=0):
            issues.append(f"{name}实测 {observed:.6f}，预期 {target:.6f} {unit}")
    for key, material in (("inside", True), ("outside", False)):
        for point in expected[key]:
            if shape.isInside(FreeCAD.Vector(*point), 1e-7, False) != material:
                issues.append(
                    f"世界坐标 {tuple(point)} mm " + ("缺少材料" if material else "存在多余材料")
                )
    return issues
