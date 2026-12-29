"""A local dimension cannot silently constrain a combined result."""
from __future__ import annotations

from copy import deepcopy

import pytest

from core.design_requirements import ground_requirements
from core.explicit_dimensions import extract_explicit
from core.material_requirements import valid_material
from core.region_dimensions import region_spans
from scripts.cad_benchmark_cases import SPATIAL_CASES


def test_operands_have_independent_sizes_in_world_space():
    text = SPATIAL_CASES[1]["turns"][0]["prompt"]
    result = ground_requirements(text)
    assert not result.incomplete
    row, = result.rows
    assert row["kind"] == "material"
    assert row["regions"] == [
        {"type": "box", "low": [-18, 6, -5], "high": [24, 36, 21]},
        {"type": "box", "operation": "cut", "low": [-10, 12, 1], "high": [14, 26, 13]}]
    assert "减去" in row["source"]
    assert not extract_explicit(text)


def test_shared_size_is_assigned_to_each_placed_operand_not_the_output():
    text = SPATIAL_CASES[2]["turns"][0]["prompt"]
    result = ground_requirements(text)
    assert not result.incomplete
    row, = result.rows
    assert row["kind"] == "material"
    assert row["regions"] == [
        {"type": "box", "low": [-22, -14, 2], "high": [-10, 14, 22]},
        {"type": "box", "low": [10, -14, 2], "high": [22, 14, 22]},
        {"type": "box", "low": [-10, -4, 8], "high": [10, 4, 16]}]
    assert not extract_explicit(text)


def test_scaled_reordered_dimensions_and_quoted_offsets():
    text = ("单位厘米。生成三个按 Z、X、Y 的尺寸均为 4×3×2 的矩形块，最小角点分别为 "
            "(1,2,3)、(4,2,3)  和 (7,2,3)。合并为一个实体。")
    parts = list(region_spans(text))
    assert len(parts) == 3
    assert all(a < b <= c < d for (a, b, _), (c, d, _) in zip(parts, parts[1:]))
    assert text[slice(*parts[-1][:2])] == "(7,2,3)"
    assert parts[-1][2] == {"type": "box", "low": [70, 20, 30], "high": [100, 40, 70]}
    assert not ground_requirements(text).incomplete


@pytest.mark.parametrize("text", [
    "生成一个长方体并切除一个尺寸为8×10×7的长方体",
    "Create two components 8×6×3 and 5×4×2",
    "创建两个尺寸均为 4×3×2 的长方体，最小角点分别为 (1,2,3) 和 (4,2,3)",
    "创建三个尺寸均为 4×3×2 的长方体，最小角点分别为 (1,2,3) 和 (4,2,3)。合并。",
    "创建两个尺寸均为 4×3×2 的长方体，最小角点分别为 (1,2,3) 和 (1,2,3)。合并。",
    "创建两个尺寸均为 4×3×2 的长方体，最小角点分别为 (1,2,3) 和 (4,2,3)。不要合并。",
    "长方体范围从 (0,0,0) 到 (20,10,12)。求交最小角点 (4,5,6)、尺寸为 3×4×5 的长方体。",
])
def test_uncertain_membership_is_not_a_global_extent_or_implicit_union(text):
    req = ground_requirements(text)
    assert req.incomplete
    assert not any(r["kind"] in ("extent", "material") for r in req.rows)


def test_explicit_global_still_wins_over_operand_dimensions():
    world = extract_explicit("减去尺寸为 8×6×4 的实体。整体外形 30×20×10。")
    assert [(r["axis"], r["value"]) for r in world] == [("X", 30), ("Y", 20), ("Z", 10)]


@pytest.mark.parametrize("op", ["union", "intersect", "", True, None, {}])
def test_stored_unrecognized_operations_are_refused(op):
    row = deepcopy(ground_requirements(SPATIAL_CASES[1]["turns"][0]["prompt"]).rows[0])
    del row["source"]
    assert valid_material(row)
    row["regions"][1]["operation"] = op
    assert not valid_material(row)
    row["regions"].reverse()
    row["regions"][0]["operation"] = "cut"
    assert not valid_material(row)
