"""Global dimension extraction is independent of FreeCAD and user settings."""
import pytest

from core.explicit_dimensions import bore_positions, extract_explicit, source_numbers


@pytest.mark.parametrize("source,points", [
    ("孔轴位于 X=0、Y=-8", [{"X": 0, "Y": -8}]),
    ("孔的轴线位于 Y=7、Z=8", [{"Y": 7, "Z": 8}]),
    ("孔轴的世界坐标为 (Y=0.2, Z=1.5) cm", [{"Y": 2, "Z": 15}]),
    ("孔轴线 Z=-1.3 cm、X=4 mm", [{"Z": -13, "X": 4}]),
    ("孔心的世界 ZX 坐标分别是 (3,-2) 和 (3,7) cm",
     [{"Z": 30, "X": -20}, {"Z": 30, "X": 70}]),
    ("bore axis at x=-1.5, z=7", [{"X": -1.5, "Z": 7}]),
    ("hole axes at world YX coordinates (2,3) and (-1,4)",
     [{"Y": 2, "X": 3}, {"Y": -1, "X": 4}]),
])
def test_named_transverse_bore_positions_preserve_axes_and_units(source, points):
    text = "检查，" + source + "。"
    (start, end, measured), = bore_positions(text)
    assert text[start:end] == source and measured == points


@pytest.mark.parametrize("text", [
    "孔轴 X=5", "孔轴在(1,2)", "孔轴在 X=2、X=4", "孔轴在 X=1,Y=2,Z=3",
    "孔轴坐标 X=1,Y=2°", "孔轴 XY (2,4) cm³", "孔轴 XY (1,2,3)", "孔轴 XY (1,2) ±0.3",
    "孔轴 XY (1,2) 或 (3,4)", "局部孔轴 X=1,Y=2", "斜孔轴线 X=1,Y=2",
    "采用局部坐标，孔轴 X=1,Y=2", "斜孔，孔轴 X=1,Y=2", "孔轴 X=1,Y=2，方向倾斜",
    "旧孔轴 X=1,Y=2", "孔轴相对位置 X=1,Y=2", "凸台轴线在 X=1、Y=2",
])
def test_bore_location_needs_two_unambiguous_world_axis_labels(text):
    assert not list(bore_positions(text))


def _measurements(text):
    facts = extract_explicit(text)
    assert all(f["source"] and f["source"] in text for f in facts)
    return [(f["kind"], f.get("axis"), f["value"]) for f in facts]


@pytest.mark.parametrize("text", [
    "长80、宽40、高10", "80×40×10 mm", "8 x 4 x 1 cm",
    "外形尺寸为 0.08m * 4cm * 10mm", "length 80 mm, width 4 cm, height .01 m",
    "X轴向尺寸=80，Y向尺寸为40，Z尺寸10",
])
def test_xyz_dimensions_and_shared_units(text):
    assert _measurements(text) == [("extent", "X", 80), ("extent", "Y", 40), ("extent", "Z", 10)]


def test_world_boundaries_after_feature_descriptions():
    text = "外形长20、宽12、高8，开4个孔，底面位于Z=0，顶面在 Z = 8"
    assert _measurements(text) == [
        ("extent", "X", 20), ("extent", "Y", 12), ("extent", "Z", 8),
        ("min", "Z", 0), ("max", "Z", 8),
    ]
    assert extract_explicit(text)[-1]["source"] == "顶面在 Z = 8"
    assert _measurements("底面Z=0，不要开槽，顶面Z=8") == [("min", "Z", 0), ("max", "Z", 8)]


def test_axis_bounds_and_world_coordinates():
    assert _measurements("X范围[-3,7]，中心坐标(0,0,5)") == [
        ("min", "X", -3), ("max", "X", 7),
        ("center", "X", 0), ("center", "Y", 0), ("center", "Z", 5),
    ]
    assert _measurements("y range [-.3, +.7] cm; centered at (1,2,3) cm") == [
        ("min", "Y", -3), ("max", "Y", 7),
        ("center", "X", 10), ("center", "Y", 20), ("center", "Z", 30),
    ]
    assert _measurements("bottom face at Z=-3 mm, top at Z=7 mm") == [
        ("min", "Z", -3), ("max", "Z", 7),
    ]
    assert _measurements("Xmin=-3 cm; X_max=4 cm; Y中心=2 mm") == [
        ("min", "X", -30), ("max", "X", 40), ("center", "Y", 2),
    ]


@pytest.mark.parametrize("text,axis,points", [
    ("轴线平行于世界 Y 轴。两个端面的圆心分别位于 (3, 7, -5) 和 (3, -9, -5)。",
     "Y", [[3, -9, -5], [3, 7, -5]]),
    ("沿 X 轴，端面中心分别为（-2，1，0）与（4，1，0）厘米",
     "X", [[-20, 10, 0], [40, 10, 0]]),
    ("Along global Z, end face centres at [0, 1, -1] cm and [0, 10, 7] mm",
     "Z", [[0, 10, -10], [0, 10, 7]]),
    ("Axis parallel to the world x axis. Centers of the two end faces are (8,0,4) and (-1,0,4)",
     "X", [[-1, 0, 4], [8, 0, 4]]),
])
def test_two_end_face_centres_are_one_world_constraint(text, axis, points):
    pair, = extract_explicit(text)
    assert pair["source"] in text
    assert pair == dict(source=pair["source"], kind="end_centers", axis=axis, points=points)


@pytest.mark.parametrize("text", [
    "沿 Y 轴，两端中心在(0,0,0) 和 (1,0,0)",
    "沿 X 轴，两端中心在(0,0,0) 和 (1,1,0)",
    "沿 Z 轴，端面中心为(1,2,3) 和 (1,2,3)",
    "沿 Z 轴，孔的两端中心在(1,2,3) 和 (1,2,4)",
    "沿 Z 轴，槽的两端中心在(1,2,3) 和 (1,2,4)",
    "沿 Z 轴，端面中心为(1,2,3)",
    "沿 Z 轴，大约两个端面中心在(1,2,3) 和 (1,2,4)",
    "不要沿 Z 轴，两端中心在(1,2,3) 和 (1,2,4)",
    "沿 X 轴或沿 Z 轴，两端中心在(1,2,3) 和 (1,2,4)",
    "两端中心在(1,2,3) 和 (1,2,4)",
    "沿 Z 轴，两个端面中心在(1,2,3) 和 (1,2,4) mm³",
])
def test_unbound_endpoints_do_not_become_box_centres(text):
    assert extract_explicit(text) == []


@pytest.mark.parametrize("text,expected", [
    ("底面中心在 (-20,-6,2)，向 Z 正方向延伸28", [("min", "Z", 2)]),
    ("顶面的中心坐标为 [3, 7, -2] cm", [("max", "Z", -20)]),
    ("bottom face center at (1,2,3)", [("min", "Z", 3)]),
    ("top centre (3,4,5)", [("max", "Z", 5)]),
    ("沿世界 X 轴，底面中心在 (0,0,0)", []),
    ("侧面中心在(5,5,5)", []),
    ("支撑的顶面中心在 (1,2,3)", []),
    ("front face center at (3,4,5)", []),
])
def test_individual_face_center_is_not_an_overall_midpoint(text, expected):
    assert _measurements(text) == expected


@pytest.mark.parametrize("text,expected", [
    ("单个实体", 1), ("一个实体", 1), ("single solid", 1), ("3 solids", 3),
    ("solid count: 2", 2), ("实体数量为2", 2),
])
def test_solid_counts(text, expected):
    assert _measurements(text) == [("solid_count", None, expected)]


@pytest.mark.parametrize("text,expected", [
    ("体积 120 mm³", 120), ("体积2.5 cm^3", 2500), ("volume: .002 m3", 2_000_000),
    ("体积1.5立方厘米", 1500), ("volume 5 cubic millimeters", 5),
])
def test_volume_units(text, expected):
    assert _measurements(text) == [("volume", None, expected)]


@pytest.mark.parametrize("text", [
    "壁厚2，孔径8，槽长20、宽5、高1", "凹槽中心坐标(0,0,5)", "孔底面位于 Z=0",
    "子组件尺寸10×20×30", "20×30×10 mm的凹槽", "a 20x10x5 mm pocket",
    "slot length 30, width 4, height 1", "hole center (2, 3, 4)", "支撑长80高12",
    "约80×40×10 mm", "长80左右", "宽10-20", "高10±0.5", "长40或50", "至少2个实体",
    "not a single solid", "roughly 10 x 12 x 5 cm", "height 8 to 10 mm",
    "不要长80、宽40、高10", "旧长度为30", "length -5 mm", "1.5个实体",
    "X范围[10,-10]", "2 × 80 × 40 × 10", "体积20 cm", "长20 mm³", "1至2个实体",
    "长80或长90", "width 10 or width 20", "非单个实体",
])
def test_ambiguous_local_or_invalid_measurements_are_not_global(text):
    assert _measurements(text) == []


def test_replacement_ignores_superseded_values():
    assert _measurements("从80×40×10修改到90×40×12") == [
        ("extent", "X", 90), ("extent", "Y", 40), ("extent", "Z", 12),
    ]
    assert _measurements("原长度 3 cm，改为长度 5 cm") == [("extent", "X", 50)]
    assert _measurements("将长80修改为90") == []


def test_number_offsets_are_exact_and_exclude_unit_exponents():
    text = "尺寸 −.25cm，+4.2毫米，0.5m，2cm³，8 mm^3，3m3，6，4.2。"
    spans = source_numbers(text)
    assert [text[i:j] for i, j, _ in spans] == ["−.25", "+4.2", "0.5", "2", "8", "3", "6", "4.2"]
    assert [v for _, _, v in spans] == [-2.5, 4.2, 500, 2000, 8, 3e9, 6, 4.2]
    assert [v for _, _, v in source_numbers("8x4x1cm; X范围[-1,2]cm")] == [80, 40, 10, -10, 20]


def test_ordered_world_axes_and_face_at_origin():
    assert _measurements("沿 Z、X、Y 的尺寸依次为 1、3、2 cm，底面中心在原点。") == [
        ("extent", "Z", 10), ("extent", "X", 30), ("extent", "Y", 20), ("min", "Z", 0),
    ]
    assert _measurements("顶面位于世界原点") == [("max", "Z", 0)]
    for request in ("槽底面中心在原点", "顶面在原点上方5毫米", "底面在原点 附近", "不要底面在原点",
                    "子件沿 X、Y、Z 尺寸为1、2、3", "X、Y、X尺寸为3、5、7"):
        assert _measurements(request) == []
