"""Check the profile benchmark independently of FreeCAD and model responses."""

from copy import deepcopy
import json
import math
import sys
from types import SimpleNamespace

import pytest

from core.feature_plan import compile_plan, impacted
from scripts.cad_benchmark_cases import CASES, HOLDOUT_CASES, PROFILE_CASES, assess


@pytest.fixture(autouse=True)
def _vectors(monkeypatch):
    monkeypatch.setitem(sys.modules, "FreeCAD", SimpleNamespace(Vector=lambda *coords: coords))


def _shape(bounds, volume, area, material):
    names = ("XMin", "YMin", "ZMin", "XMax", "YMax", "ZMax")
    box = SimpleNamespace(**dict(zip(names, bounds, strict=True)))
    return SimpleNamespace(
        isNull=lambda: False, isValid=lambda: True, Solids=[object()],
        Volume=volume, Area=area, optimalBoundingBox=lambda *_: box,
        isInside=lambda point, *_: material(*point),
    )


def test_profile_cases_are_independent_and_fixture_data_is_serializable():
    ids = [case["id"] for case in (*CASES, *HOLDOUT_CASES, *PROFILE_CASES)]
    assert len(ids) == len(set(ids))
    assert [len(case["turns"]) for case in PROFILE_CASES] == [1, 3]
    for case in PROFILE_CASES:
        for index, turn in enumerate(case["turns"]):
            assert json.loads(json.dumps(turn, allow_nan=False)) == turn
            assert set(turn["fixture"]) == ({"changes"} if index else {"plan"})
            assert all(p["source"] and p["source"] in turn["prompt"] for p in turn["proposal"])
            assert turn["expected"]["inside"] and turn["expected"]["outside"]


def test_signed_prism_closes_in_local_coordinates_and_preserves_the_world_origin():
    turn = PROFILE_CASES[0]["turns"][0]
    node, = compile_plan(turn["fixture"]["plan"])
    assert node["plane"] == "XZ" and node["origin"] == [11, -7, 5]
    assert node["distance"] == -13
    assert len(node["profile"]) == 9 and node["profile"][0] != node["profile"][-1]
    expected = turn["expected"]

    def material(x, y, z):
        # 4u + 3v = 144 is the slanted edge through (30,8) and (24,16).
        return (11 < x < 41 and -7 < y < 6 and 5 < z < 21
                and 4 * (x - 11) + 3 * (z - 5) < 144
                and not (19 < x < 25 and z > 15))

    bounds = [11, -7, 5, 41, 6, 21]
    assert assess(_shape(bounds, 5460, 2140, material), expected) == []
    for wrong in (lambda x, y, z: material(x, -14 - y, z),
                  lambda x, y, z: material(52 - x, y, z),
                  lambda x, y, z: material(x, y, z) or 19 < x < 25):
        assert any("世界坐标" in e for e in assess(_shape(bounds, 5460, 2140, wrong), expected))


def test_consecutive_edits_reuse_stock_and_keep_the_previous_parameter():
    turns = PROFILE_CASES[1]["turns"]
    plan = deepcopy(turns[0]["fixture"]["plan"])
    for index, (radius, depth) in enumerate(((3, 9), (5, 9), (5, 21))):
        if index:
            changes = turns[index]["fixture"]["changes"]
            assert len(changes) == 1 and impacted(plan, changes) == ["drill", "part"]
            plan["params"].update(changes)
        stock, drill, part = compile_plan(plan)
        assert stock["plane"] == "YZ" and stock["distance"] == 36
        assert stock["origin"] == [-15, 6, -4]
        assert drill["axis"] == "-X" and drill["origin"][1:] == [17, 11]
        assert drill["radius"] == radius and drill["origin"][0] - drill["height"] == 21 - depth
        assert part["op"] == "cut" and part["left"] == "stock" and part["right"] == "drill"


@pytest.mark.parametrize("index,radius,depth", [(0, 3, 9), (1, 5, 9), (2, 5, 21)])
def test_bore_probes_reject_wrong_face_position_radius_and_floor(index, radius, depth):
    expected = PROFILE_CASES[1]["turns"][index]["expected"]
    bounds = [-15, 6, -4, 21, 38, 20]
    volume = 26784 - math.pi * radius**2 * depth
    area = 5376 + math.tau * radius * depth

    def sample(y0=17, z0=11, r=radius, d=depth, reverse=False):
        def material(x, y, z):
            in_stock = -15 < x < 21 and 6 < y < 38 and -4 < z < 20 and 3 * y + 4 * z < 170
            drilled = x < -15 + d if reverse else x > 21 - d
            return in_stock and not (drilled and math.hypot(y - y0, z - z0) < r)

        # Keep all scalar measurements correct to exercise the probes alone.
        return _shape(bounds, volume, area, material)

    assert assess(sample(), expected) == []
    for wrong in (sample(reverse=True), sample(y0=18), sample(z0=10), sample(r=radius - 1),
                  sample(r=radius + 1), sample(d=depth - 1), sample(d=depth + 1)):
        errors = assess(wrong, expected)
        assert errors and all("世界坐标" in e for e in errors)
