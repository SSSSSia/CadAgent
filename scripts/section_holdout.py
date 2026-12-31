"""Frozen paired evaluation inputs. Only the independent benchmark imports this file.

Dimensions use world XYZ, millimetres and the minimum corner of each block.
A requested free dimension is never replaced by a preferred nominal value.
"""

CASES = (
    dict(id="extent_a", group="explicit", stock=[[-39, -14, 0], [78, 28, 13]],
         turns=[
             ("做一块长方体，X 从 -39 到 39，Y 从 -14 到 14，Z 从 0 到 13。"
              "从顶面切两道沿 Y 贯通的矩形直槽，中心分别在 X=-17 和 X=21，宽度都为 6 mm，深 4 mm。",
              [[[-20, -14, 9], [6, 28, 4]], [[18, -14, 9], [6, 28, 4]]]),
             ("只把两道槽的宽度都改为 8 mm，保持各自中心和其余部分不变。",
              [[[-21, -14, 9], [8, 28, 4]], [[17, -14, 9], [8, 28, 4]]]),
         ]),
    dict(id="extent_b", group="explicit", stock=[[2, -24, 0], [36, 62, 11]],
         turns=[
             ("新建一个 36×62×11 mm 的矩形块，最小角在 (2,-24,0)。在底面开两条沿 X 贯通的矩形槽，"
              "Y 向宽度都为 7 mm，深度 3 mm。两条槽的 Y 最小值分别是 -16 mm 和 20 mm。",
              [[[2, -16, 0], [36, 7, 3]], [[2, 20, 0], [36, 7, 3]]]),
             ("只把 Y 较大那条槽向 +Y 平移 2 mm，其余保持不变。",
              [[[2, -16, 0], [36, 7, 3]], [[2, 22, 0], [36, 7, 3]]]),
         ]),
    dict(id="concept_a", group="open", turns=[
        ("帮我设计一个整块长方体，上表面有两道平行的等宽矩形直槽，沿 Y 贯通两端，"
         "两侧和底部都要留料，尺寸你定。", "open_pair"),
        ("将两道直槽的宽度都减半，中心位置和其他部分保持不变。", "half_width"),
    ]),
    dict(id="concept_b", group="open", turns=[
        ("做个一体的长方形敞口容器，外形和内腔都是直角长方体，开口朝 +Z，"
         "四周和底部留料，比例你来定。", "open_recess"),
        ("只把底部厚度增加一倍，外形及四周侧壁保持不变。", "double_floor"),
    ]),
    dict(id="preserve_a", group="preserve", stock=[[0, 0, 0], [66, 42, 16]],
         turns=[
             ("从原点建一个 66×42×16 的长方体，减去最小角 (8,0,0)、尺寸 9×42×5 的长方体，"
              "再减去最小角 (44,0,0)、尺寸 5×42×5 的长方体。",
              [[[8, 0, 0], [9, 42, 5]], [[44, 0, 0], [5, 42, 5]]]),
             ("只把第二道槽改成与第一道等宽，保留第二道槽的 X 最小值，其他保持不变。",
              [[[8, 0, 0], [9, 42, 5]], [[44, 0, 0], [9, 42, 5]]]),
         ]),
    dict(id="preserve_b", group="preserve", stock=[[-26, -18, 0], [52, 36, 10]],
         turns=[
             ("在最小角 (-26,-18,0) 建一个 52×36×10 mm 的长方体，沿 Z 轴在原点开一个直径 12 mm 的贯穿孔。",
              {"radius": 6}),
             ("只把中心通孔直径改为 16 mm，其他保持不变。", {"radius": 8}),
         ]),
)
