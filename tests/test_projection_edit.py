"""Local signed projection edits require a complete revision and independently measured support."""
from __future__ import annotations

import pytest

from agent.projection_edit import Projection
from core.feature_plan import FeatureError
from core.projection_edit import ProjectionChange, projection_change


@pytest.mark.parametrize("axis", ["+X", "-X", "+Y", "-Y", "+Z", "-Z"])
def test_axis_and_both_lengths_are_explicit(axis):
    sign = 1 if axis[0] == "+" else -1
    for phrase in (f"只将沿 {axis} 方向的外伸长度从 5 mm 改为 9 mm，其余保持不变。",
                   f"把该特征沿{axis}的伸出量由5毫米改成9毫米，保持根部和截面不变。",
                   f"Change the projection along {axis} from 5 mm to 9 mm, keep everything else unchanged."):
        assert projection_change(phrase) == ProjectionChange(axis[1], sign, 5., 9.)
    c = ProjectionChange(axis[1], sign, 9, 5)
    assert Projection(c, -3., None).target() == dict(kind="max" if sign == 1 else "min",
                                                      axis=axis[1], value=-3 + 5*sign)


@pytest.mark.parametrize("bad", [
    "只把整体长度从 5 改为 9，其余不变", "沿 X 的伸出长度从 5 改成 9，其余不变",
    "把其中一个沿 -Y 的伸出长度从5改成9，其余不变",
    "沿 -Z 的伸出长度从5改成5，其余不变", "沿 -Z 的伸出长度从0改成5，其余不变",
    "沿 -Z 的伸出长度从5改成9，增加一个孔并保持其余不变",
    "沿 -Z 的伸出长度从5改成9，保持根部不变，整体平移到原点",
    "请勿沿 +X 的伸出长度从 5 调整为 9，其余不变", "沿+X的伸出长度从5cm改为6cm，其余不变",
    "沿+X的伸出长度从5改为9±0.2，其余不变", "沿+X的伸出长度从5改为9，其余不变，另外截个图",
    "Change extension along -Z from 3 mm to 9 mm, change the base",
])
def test_ambiguous_or_extra_instructions_never_take_the_shortcut(bad):
    assert projection_change(bad) is None


def test_projection_is_independent_of_parameter_names_and_refuses_shared_or_ambiguous_drivers():
    target = Projection(ProjectionChange("Y", -1, 8, 4), -11, None)
    plan = dict(output="op", params=dict(t=3, other=8), nodes=[
        dict(id="body", op="box", size=[10, 20, 4]),
        dict(id="a", op="cylinder", height=dict(terms=dict(t=2), offset=2), radius="$other"),
        dict(id="op", op="union", left="body", right="a")])
    assert target.patch(plan) == {"t": 1} and plan["params"]["t"] == 3
    assert target.evidence(None)["status"] == "unknown"
    plan["nodes"][0]["size"][1] = "$other"
    assert target.patch(plan) is None
    plan["nodes"][0]["size"][1] = "$t"
    with pytest.raises(FeatureError, match="also drives"):
        target.patch(plan)


@pytest.mark.parametrize("statuses,expected", [
    (("pass", "fail"), {"x": 11}), (("fail", "pass"), {"z": 11}),
    (("pass", "pass"), None), (("unknown", "pass"), None),
    (("pass", "unknown"), None), (("fail", "fail"), None),
])
def test_equal_numbers_require_one_proven_effect(monkeypatch, statuses, expected):
    projection = Projection(ProjectionChange("Z", 1, 6, 11), 5, None)
    plan = dict(output="a", params=dict(x=6, z=6), nodes=[dict(id="a", op="box", size=["$x", 8, "$z"])])
    monkeypatch.setattr(Projection, "evidence", lambda self, s: dict(status=statuses[0 if "x" in s else 1]))
    assert projection.patch(plan) is None
    assert projection.patch(plan, preview=lambda patch: patch) == expected
    assert plan["params"] == dict(x=6, z=6)
