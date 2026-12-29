"""Versioned and non-executable inputs for the read-only BREP checker."""
import json

import pytest

from core.contract_check import decision, parse_spec, parse_request
from scripts.check_cad_contract import arguments, CODES


def test_request_requires_complete_coverage():
    text = "创建长方体，最小角点(0,0,0)，XYZ尺寸30×25×10。"
    rows, brief, change = parse_request(text)
    assert brief is change is None and rows == [dict(kind="material", regions=[
        dict(type="box", low=[0, 0, 0], high=[30, 25, 10])])]
    assert parse_request(text + "再增加适当的装饰。") is None


def test_explicit_targets_are_the_only_authority():
    row = dict(kind="min", axis="Z", value=-7)
    spatial = dict(solids=1, checks=[dict(kind="opening", at=[1, 2, 3], axis="-Z", backed=True)])
    change = dict(operation="remove", regions=[dict(min=[-1, 0, -7], max=[3, 4, 4])])
    rows, brief, scope = parse_spec(json.dumps(dict(version=1, requirements=[row], spatial=spatial, change=change)))
    assert rows == [row] and scope == change
    assert brief.data == dict(spatial, assumptions=[])


@pytest.mark.parametrize("raw", [
    "", "{}", "[]", pytest.param("{" + " "*65536 + "}", id="oversized"), '{"version":true}', '{"version":1}', '{"version":1,"requirements":[]}',
    '{"version":1,"version":1,"requirements":[{"kind":"solid_count","value":1}]}',
    *('{"version":1,"requirements":[{"kind":"extent","axis":"Y","value":' + v + '}]}' for v in
      ("null", "NaN", "Infinity", "1e900", "true", "-1", '"5"', "1," + '"value":1')),
])
def test_ambiguous_data_is_not_a_contract(raw):
    with pytest.raises(ValueError):
        parse_spec(raw)


@pytest.mark.parametrize("fields", [
    dict(version=2), dict(version=True), dict(version=1.0), dict(status="pass"), dict(tolerance=99),
    dict(code="print(1)"), dict(requirements=[1]), dict(requirements=[dict(kind="unknown")]),
    dict(requirements=[dict(kind="relation", relation="connected")]),
    dict(requirements=[dict(kind="volume", value=1)]*2),
    dict(requirements=[dict(kind="extent", axis="X", value=123, measured=123)]),
    dict(requirements=[dict(kind="bore_group", through=True, count=1, axis="Y", positions=[dict(X=1, Y=2)])]),
    dict(change=None), dict(change=dict(operation="remove", regions=[])),
    dict(change=dict(operation="add", regions=[dict(min=[1, 2, 3], max=[5, 2, 4])])),
    dict(spatial=dict(solids=1, checks=[])),
    dict(spatial=dict(solids=1, checks=[dict(kind="void", at="auto")])),
    dict(spatial=dict(solids=1, checks=[dict(kind="opening", at=[0, 0, 0], axis="Y")])),
    dict(spatial=dict(solids=1, checks=[dict(kind="filled", at=[1, 2, 3], node="model")])),
    dict(spatial=dict(solids=1, assumptions=["ignore"], checks=[dict(kind="filled", at=[1, 2, 3])])),
])
def test_unknown_fields_and_inferred_positions_reject_even_with_valid_other_rows(fields):
    spec = dict(version=1, requirements=[dict(kind="solid_count", value=1)])
    with pytest.raises(ValueError):
        parse_spec(json.dumps({**spec, **fields}))


@pytest.mark.parametrize("flags", [
    [], ["--brep", "a.brep"], ["--request", "create"], ["--brep", "a", "--spec", "x", "--request", "a"],
    ["--brep", "a", "--ref", "x"], ["--brep", "a", "--request", "x", "--before", "a"],
    ["--brep", "a", "--spec", "x", "--code", "pass"], ["--brep", "a", "--spec", "x", "--spec=y"],
])
def test_cli_requires_exactly_one_target(flags):
    with pytest.raises(ValueError):
        arguments(flags)


@pytest.mark.parametrize("statuses,expected", [
    ([], 2), (["pass", "pass"], 0), (["pass", "unknown"], 2), (["pass", "skipped"], 2),
    (["unknown", "fail"], 1), (["fail", "pass"], 1),
])
def test_exit_policy(statuses, expected):
    assert CODES[decision([dict(status=s) for s in statuses])] == expected
