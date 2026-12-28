"""Exercise the benchmark language with inert geometry stand-ins."""

import math
import sys
from types import SimpleNamespace

import pytest

from scripts.benchmark_subset import Unsupported, replay
from scripts.cad_benchmark_cases import CASES


class _Vector:
    def __init__(self, *coords):
        self.coords = coords


class _Shape:
    Faces = Edges = ()

    def __init__(self, *data):
        self.data = data

    def cut(self, other):
        return _Shape("cut", self, other)


class _Workplane:
    def __init__(self, plane="XY", origin=(0, 0, 0)):
        self.frame = (plane, origin)
        self._locations = self._pending = ()
        self._shapes = []

    def val(self):
        return self._shapes[-1]

    def step(self, **kwargs):
        wp = _Workplane(*self.frame)
        wp._shapes = [*self._shapes, _Shape(kwargs)]
        return wp

    box = circle = cylinder = rect = extrude = moveTo = hole = step
    rarray = translate = union = cut = polarArray = cutThruAll = step


@pytest.fixture(autouse=True)
def kernel(monkeypatch):
    checks = []

    def check(obj, **kwargs):
        checks.append((obj, kwargs))

    part = SimpleNamespace(Shape=_Shape, makeCylinder=_Shape, makeBox=_Shape)
    monkeypatch.setitem(sys.modules, "Part", part)
    monkeypatch.setitem(sys.modules, "FreeCAD", SimpleNamespace(Vector=_Vector))
    monkeypatch.setitem(sys.modules, "agent.cq", SimpleNamespace(Workplane=_Workplane))
    monkeypatch.setitem(sys.modules, "core.geometry_checks", SimpleNamespace(check_geometry=check))
    return checks


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["id"])
def test_benchmark_fixtures_replay_without_document_access(case):
    state = {}
    for turn in case["turns"]:
        previous = dict(state)
        shown, candidate = replay(turn["fixture"], state)
        assert state == previous and candidate is not state
        assert shown is candidate["result"] and isinstance(shown.val(), _Shape)
        state = candidate


def test_check_and_display_are_not_document_operations(kernel):
    result, state = replay(
        "L, W, H = 64, 44, 16\n"
        "base = cq.Workplane('XY').box(L, W, H, centered=(True, True, False))\n"
        "result = base.moveTo(12, -6).hole(diameter=12, depth=7)\n"
        "check_geometry(result, size=(L, W, H), volume=L*W*H-math.pi*6**2*7, "
        "holes=[{'diameter': 12, 'center':[12,-6,12.5], 'through':False}])\n"
        "cq_show(result, label='Part')",
        {},
    )
    assert result.val().data == ({"diameter": 12, "depth": 7},)
    assert kernel[0][0] is result
    assert kernel[0][1]["volume"] == 64 * 44 * 16 - math.pi * 36 * 7
    assert kernel[0][1]["holes"][0]["center"] == [12, -6, 12.5]
    assert len(state["base"]._shapes) == 1


def test_part_and_cq_argument_orders_and_vectors():
    result, state = replay(
        "p = FreeCAD.Vector(1,-2,3)\n"
        "tool = Part.makeCylinder(26/2, 34, p, FreeCAD.Vector(0,-1,0))\n"
        "host = Part.makeBox(50, 50, 50, p)\n"
        "cq_show(host.cut(tool))",
        {},
    )
    assert result.data == ("cut", state["host"], state["tool"])
    radius, height, base, direction = state["tool"].data
    assert (radius, height, base.coords, direction.coords) == (13, 34, (1, -2, 3), (0, -1, 0))
    shown, _ = replay("cq_show(cq.Workplane().cylinder(34,13))", {})
    assert shown.val().data == ({"height": 34, "radius": 13},)


def test_candidate_state_is_not_committed_on_retry():
    shown, state = replay("base = Workplane().box(4,6,8)", {})
    assert shown is None
    with pytest.raises(Unsupported):
        replay("base = base.translate((1,0,0))\ncq_show(base)\nbase.invalid()", state)
    assert len(state["base"]._shapes) == 1
    shown, candidate = replay("base = base.translate((1,0,0))\ncq_show(base)", state)
    assert len(state["base"]._shapes) == 1
    assert shown is candidate["base"] and shown is not state["base"]


@pytest.mark.parametrize("flags", [True, False, (True, False), (False, True),
                                    (True, True), (False, False)])
def test_sketch_and_grid_pass_independent_axis_flags(flags):
    _, candidate = replay(
        "sketch = cq.Workplane('XZ').rect(64,44,centered=flags)\n"
        "grid = cq.Workplane('YZ').rarray(8,10,2,2,center=flags)",
        {"flags": flags},
    )
    assert candidate["sketch"].val().data[0]["centered"] == flags
    assert candidate["grid"].val().data[0]["center"] == flags


@pytest.mark.parametrize("flags", ["1", "'no'", "(True,)", "(1,False)", "[True,False]",
                                    "(True,False,True)"])
def test_sketch_and_grid_require_a_boolean_or_boolean_pair(flags):
    for call in ("rect(10,20,centered=", "rarray(8,10,2,2,center="):
        with pytest.raises(Unsupported):
            replay(f"cq.Workplane().{call}{flags})", {})
    with pytest.raises(Unsupported):
        replay("cq.Workplane().box(10,20,30,centered=(True,False))", {})


@pytest.mark.parametrize("code", [
    "import os", "from sys import path", "x = __import__('os')",
    "open('file')", "print('response')", "x = globals()", "x = (lambda: 3)()",
    "x = cq.Workplane.__globals__", "x = (1).__class__.__bases__",
    "x = cq.Workplane().__getattribute__('box')", "x = getattr(cq, 'Workplane')()",
    "x = FreeCAD.ActiveDocument", "Part.show(Part.makeBox(1,2,3))",
    "FreeCAD.newDocument()", "cq.Workplane(shapes=[])", "cq.Workplane('YZ')._copy()",
    "cq.Workplane().box(*[1,2,3])", "cq.Workplane(**{})", "cq.Workplane().box(1,2,3,H=5)",
    "cq_show(cq.Workplane(), doc=None)", "cq_show(cq.Workplane())\ncq_show(cq.Workplane())",
    "x = cq_show(cq.Workplane())", "x = cq.Workplane().box", "cq = 1",
    "x = Part.makeBox(1,2,3)\nx.translate(FreeCAD.Vector(1,2,3))",
    "x = Part.makeBox(1,2,3)\nx.Shape = None", "x = [1]\nx[0] = 2",
    "while True: pass", "for x in [1,2]: pass", "x = [y for y in [1,2]]",
    "x = 'hello'*1000000", "x = [0]*1000000", "x = 1e500", "x = 2**10000000",
    "x = 1/0", "x = True + 1", "x = 1 << 100000", "x = 1j", "x = f'{1}'",
    "cq.Workplane().rarray(1,1,1000000,1)", "cq.Workplane().rarray(1,1,5,4)",
    "cq.Workplane().polarArray(2,0,360,17)", "cq.Workplane().polarArray(2,0,360,True)",
    "x = cq.Workplane().polarArray(2,0,360,16)\n" * 5,
    "x=0\n" * 65, "#" * 8193, "x = (" + "1+" * 350 + "1)",
    "x=[1]\n" + "x=[x,x,x,x,x,x,x,x]\n" * 4,
])
def test_unsupported_or_excessive_operations_are_rejected(code):
    with pytest.raises(Unsupported):
        replay(code, {})


@pytest.mark.parametrize("code", ["x = 'private_text", "cq.Workplane('private_text')", "private_text()"])
def test_parser_and_call_errors_do_not_echo_model_content(code):
    with pytest.raises(Unsupported) as err:
        replay(code, {})
    assert "private_text" not in str(err.value)
    assert err.value.__context__ is None
