"""A proposed edit is data. It cannot select its own target, scope, checks or status."""
import json

import pytest

from core.parameter_proposal import LIMIT, StaleProposal, export_template, read_proposal


def version():
    plan = dict(params={"x": 40, "y": 21, "rise": 7}, nodes=[
        dict(id="stock", op="box", size=["$x", "$y", "$rise"]),
        dict(id="tool", op="cylinder", radius=2, height="$rise", origin=[5, 8, 0]),
        dict(id="cut", op="cut", left="stock", right="tool")], output="cut")
    return dict(target="Active.Body", identity="opaque-runtime-id", plan=plan,
                record=json.dumps(dict(version=1, plan=plan)))


def example():
    data = json.loads(export_template(version()))
    data["changes"] = {"rise": 8}
    return data


def test_basis_has_exact_bindings_but_no_document_text_or_authority():
    raw = export_template(version())
    assert b"Active" not in raw and b"opaque-runtime-id" not in raw and b"record" not in raw
    assert example()["parameters"]["rise"] == dict(current=7, dimension="length",
        drives=["stock.size[2]", "tool.height"], affects=["stock", "tool", "cut"])
    assert read_proposal(version(), json.dumps(example()).encode()) == {"rise": 8}
    with pytest.raises(ValueError):
        read_proposal(version(), raw)


@pytest.mark.parametrize("key", ["record", "identity", "target"])
def test_change_in_revision_or_destination_requires_fresh_export(key):
    state = version()
    state[key] += "_later"
    with pytest.raises(StaleProposal):
        read_proposal(state, json.dumps(example()).encode())


@pytest.mark.parametrize("extra", [dict(code="print(1)"), dict(status="pass"), dict(schema="v2"),
    dict(regions=[]), dict(approval=True), dict(parameters={}), dict(requirements=[]),
    dict(changes={}), dict(changes={"rise": 7}), dict(changes={"rise": 0}), dict(changes={"rise": True}),
    dict(changes={"rise": "10"}), dict(changes={"rise": None}), dict(changes={"rise": float("inf")}),
    dict(changes={"unknown": 3}), dict(changes={"rise": 12, "x": 40})])
def test_not_code_and_no_new_parameters_or_override_of_checks(extra):
    with pytest.raises(ValueError):
        read_proposal(version(), json.dumps({**example(), **extra}).encode())


def test_repeated_fields_and_oversize_never_accepted():
    raw = json.dumps(example()).replace('"rise": 8', '"rise": 2, "rise": 8').encode()
    with pytest.raises(ValueError):
        read_proposal(version(), raw)
    with pytest.raises(ValueError):
        read_proposal(version(), b" "*LIMIT+raw)
