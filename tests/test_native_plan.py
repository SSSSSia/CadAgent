"""Plan-only checks. The native kernel round trips live in verify_native.py."""
from copy import deepcopy
import math

import pytest

from core.feature_plan import FeatureError
from core.native_plan import native_steps, parameter_names, scalar


def plan(*nodes, **params):
    return dict(params=params, nodes=list(nodes), output=nodes[-1]["id"])


STOCK = dict(op="box", id="stock", anchor="center", size=[100, 100, 20])
TOOL = dict(op="cylinder", id="tool", radius=1, height=24, origin=[9, 0, -12])
CUT = dict(op="cut", id="end", left="stock", right="array")


def test_property_names_are_unique_for_unicode_and_long_identifiers():
    keys = ["mm", "X", "Length", "长", "宽", "宽X", "a"*99, "a"*100]
    props = parameter_names({"params": dict.fromkeys(keys, 1)})
    assert len(props) == len(set(props.values())) == len(keys)
    assert all(name.isascii() and name.isidentifier() and len(name) < 60 for name in props.values())


def test_only_compiler_validated_numeric_terms_can_enter_an_expression():
    item = scalar({"offset": -2, "terms": {"长": 0.5, "宽": -1}})
    params = {"长": 10, "宽": 2}
    assert item.value(params) == 1
    assert item.add(item.scale(-1)).expression({}, "mm") is None
    exp = item.expression(parameter_names({"params": params}), "mm")
    assert exp.count("CadInputs.Value") == 2 and exp.endswith("1 mm") and "长" not in exp
    with pytest.raises(FeatureError):
        native_steps(plan(dict(STOCK, size=["$a + 1", 2, 3]), a=3))


@pytest.mark.parametrize("angle", [360, -360, -165, 225])
@pytest.mark.parametrize("axis", ["Z", "-Z"])
def test_polar_semantics_preserve_a_translated_driver(angle, axis):
    array = dict(id="array", op="polar_pattern", input="seed", origin=[1, 2, 3], count=4, angle=angle, axis=axis)
    shift = dict(id="seed", op="translate", input="tool", offset=["$offset", 2, 0])
    graph = plan(STOCK, TOOL, shift, array, CUT, offset=2)
    old = deepcopy(graph)
    steps = native_steps(graph)
    assert [s.kind for s in steps] == ["Pad"] + 4*["Pocket"]
    assert [s.result for s in steps] == ["stock", "", "", "", "end"]
    for i, step in enumerate(steps[1:]):
        a = math.radians(i*angle/(4 if abs(angle) == 360 else 3))*(-1 if axis == "-Z" else 1)
        for x in (1, 2.5):
            assert [v.value({"offset": x}) for v in step.center] == pytest.approx(
                [1+(8+x)*math.cos(a), 2+(8+x)*math.sin(a), -12])
    assert graph == old


def test_linear_array_positions_are_driven_and_origin_is_not_doubled():
    array = dict(id="array", op="linear_pattern", input="tool", step=["$pitch", 2, 0], count=3)
    steps = native_steps(plan(STOCK, TOOL, array, CUT, pitch=7))
    assert [[dim.value({"pitch": 8}) for dim in step.center] for step in steps[1:]] == [
        [9, 0, -12], [17, 2, -12], [25, 4, -12]]


@pytest.mark.parametrize("operation,kind", [("revolve", "Revolution"), ("extrude", "Pad")])
def test_negative_sweeps_bind_the_positive_dimension(operation, kind):
    arguments = {"axis": "V", "angle": "$a"} if operation == "revolve" else {"distance": "$a"}
    step, = native_steps(plan(dict(id="a", op=operation, profile=[[1, 0], [2, 0], [1, 2]], **arguments), a=-20))
    dim, sign = step.dimension()
    assert step.kind == kind and sign == -1 and dim.value({"a": -10}) == 10


@pytest.mark.parametrize("node", [
    dict(id="tool", op="cylinder", start=[1, 2, 0], end=[4, "$n", 0], radius=1),
    dict(id="array", op="linear_pattern", input="tool", step=[3, 0, 0], count="$n"),
    dict(id="array", op="polar_pattern", input="tool", origin=[0, 0, 0], angle="$n", count=3),
    dict(id="end", op="intersect", left="stock", right="tool"),
    dict(id="end", op="attach", input="tool", reference=dict(node="stock", kind="plane")),
])
def test_explicitly_unsupported_topologies_keep_the_original_graph(node):
    if node["id"] == "tool":
        graph = plan(node, n=4)
    elif node["id"] == "array":
        graph = plan(STOCK, TOOL, node, CUT, n=4)
    else:
        graph = plan(STOCK, TOOL, node)
    old = deepcopy(graph)
    with pytest.raises(FeatureError) as error:
        native_steps(graph)
    assert error.value.diagnostic["code"] == "native_unsupported" and graph == old
