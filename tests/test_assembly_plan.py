"""Offline data contracts for cross-document rigid constraints."""
from copy import deepcopy
import json

import pytest

from agent.assembly import assemble_with, normalize_link
from core.assembly_plan import compile_assembly, read_assembly


def member(name, **kw):
    return {"id": name, "document": "Source", "object": "Body", **kw}


def mate(target, **kw):
    return dict({"to": target, "from": [0, 0, 0], "at": [1, 2, 3]}, **kw)


def test_plan_stably_resolves_forward_references_with_multiple_roots():
    anchor = {"kind": "plane", "direction": "Z", "adjacent": {"kind": "circle", "radius": 2}}
    joint = mate("B", **{"from": anchor, "at": {**anchor, "direction": "-X"}}, align="opposed", twist=45)
    plan = {"links": [member("A", mate=joint), member("B", mate=mate("C"), yaw=45),
                      member("D"), member("C", x=3)]}
    original = deepcopy(plan)
    resolved = read_assembly(json.dumps(plan))
    assert [link["id"] for link in resolved["links"]] == ["C", "B", "A", "D"]
    assert resolved["links"][1]["yaw"] == 45 and resolved["links"][2]["mate"] == joint
    assert compile_assembly(resolved) == resolved and plan == original


@pytest.mark.parametrize("links", [
    [], [member("A"), member("A")], [member("A", mate=mate("A"))],
    [member("A", mate=mate("B")), member("B", mate=mate("A"))],
    [member("A", mate=mate("C"))], [member("A", mate={"to": "A"})],
    [member("A", x=float("nan"))],
    [member("A", y=True)], [member("A", pitch=-float("inf"))],
    [member("A", roll="90")], [member("A", x=10**500)], [member("A", z=[0])],
    [member("A", X=1)], [member("A", mate=None)], [member("A", mate=mate("B", at="Face2")), member("B")],
    [member("A", mate=mate("B", at=[0, 1])), member("B")],
    [member("A", mate=mate("B", at={"kind": "plane", "direction": "A"})), member("B")],
    [member("A", mate=mate("B", at={"kind": "line", "distance": 1})), member("B")],
    [member("A", mate=mate("B", at={"kind": "circle", "node": "C"})), member("B")],
    [member("A", mate=mate("B", align="parallel")), member("B")],
    [member("A", mate=mate("B", twist=30)), member("B")],
    [member("A", yaw=0, mate=mate("B", align="opposed", **{
        "at": dict(kind="plane", direction="Z"), "from": dict(kind="line", direction="X")})), member("B")],
    [member("A", document="../source")], [member("A", object="Body.Face1")],
    [member("A B")], [member("N" + str(i)) for i in range(129)],
])
def test_invalid_member_or_mate_prevents_the_entire_assembly(links):
    with pytest.raises(ValueError):
        compile_assembly({"links": links})


@pytest.mark.parametrize("payload", [
    "[]", "{", '{"name":"bad","name":"ok","links":[]}', '{"links":[{"id":"a","id":"b"}]}',
    '{"name":"../escape","links":[]}', pytest.param(" "*256001, id="oversized"),
])
def test_ambiguous_path_duplicate_key_or_large_command(payload):
    with pytest.raises(ValueError):
        read_assembly(payload)


@pytest.mark.parametrize("invalid", ["NaN", True, "-Infinity", pytest.param(10**450, id="overflow")])
def test_legacy_pose_rejects_invalid_numbers(invalid):
    with pytest.raises(ValueError):
        normalize_link({"document": "D", "object": "B", "yaw": invalid})


def test_legacy_late_lookup_failure_never_opens_a_destination_or_places_an_earlier_part():
    calls = []
    with pytest.raises(ValueError, match="Missing"):
        assemble_with("Asm", [dict(document="D", object="B"), dict(document="Missing", object="C")],
                      lambda doc, obj: object() if doc == "D" else None, calls.append, lambda *args: calls.append(args))
    assert not calls
