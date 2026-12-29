"""The checker runs out of process. Never accept partial or stale evidence."""
from copy import deepcopy
import json
from types import SimpleNamespace

import pytest

from core.contract_files import InputError, Target, digest, read_brep
from core.contract_runner import CheckJob

BREP = b"\nCASCADE Topology V1, (c) Matra-Datavision\nLocations 0\nTShapes 1\n+1 0 *\n\n+1 0 "
GEO = dict(solids=1, volume_mm3=75.0, min_mm=[0, 0, 0], max_mm=[5, 5, 3])
CANDIDATE = SimpleNamespace(brep=BREP, checksum=digest(BREP), info=GEO)
TEXT = "创建长方体，最小角点(0,0,0)，沿XYZ尺寸5×5×3。"
VERSION = ["1", "1", "1"]


@pytest.mark.parametrize("data", [b"", b"random", BREP[:-8], BREP + BREP, BREP + b"trailing",
                                   BREP.replace(b"Locations", b"\x00Locations")])
def test_incomplete_or_ambiguous_native_inputs_stop_before_import(tmp_path, data):
    target = tmp_path / "reference.brep"
    target.write_bytes(data)
    with pytest.raises(InputError, match="invalid_reference"):
        Target.from_brep(target)


def test_read_envelope_accepts_native_and_export_encodings(tmp_path):
    for source in (BREP, b"DBRep_DrawableShape\r\n"+BREP.replace(b"\n", b"\r\n")):
        path = tmp_path / "part.brp"
        path.write_bytes(source)
        assert read_brep(path) == source
        assert Target.from_brep(path).checksum == digest(source)


def test_gui_copies_user_inputs_to_unnamed_work_area_and_uses_their_original_bytes(tmp_path):
    spec = tmp_path / "outside.json"
    data = dict(version=1, requirements=[dict(kind="solid_count", value=1)],
                spatial=dict(solids=1, checks=[dict(kind="filled", at=[1, 1, 1])]),
                change=dict(operation="add", regions=[dict(min=[0, 0, 0], max=[1, 2, 3])]))
    raw = json.dumps(data).encode()
    spec.write_bytes(raw)
    source = Target.specification(spec)
    before = tmp_path / "previous.brep"
    before.write_bytes(BREP)
    directory = tmp_path / "private"
    directory.mkdir()
    with pytest.raises(InputError):
        CheckJob.prepare(directory, CANDIDATE, source, None)
    assert not list(directory.iterdir())
    spec.write_bytes(b"{}")
    job = CheckJob.prepare(directory, CANDIDATE, source, before)
    assert job.kinds == ["solid_count", "solids", "filled", "change"] and job.stdin == b""
    assert job.inputs["spec_sha256"] == digest(raw) and job.inputs["before_sha256"] == digest(BREP)
    assert (directory / "checks.json").read_bytes() == raw
    assert "previous" not in " ".join(job.arguments)
    assert spec.read_bytes() == b"{}"


@pytest.mark.parametrize("bad", [
    dict(freecad=["1", "1", "0"]), dict(schema="cadagent.check/0"), dict(inputs={}), dict(rows=[]),
    dict(rows=[dict(kind="material", status="unknown")]), dict(status="mismatch"), dict(scope="all"),
    dict(rows=[dict(kind="volume", status="pass")]), dict(geometry=dict(GEO, volume_mm3=75.01)),
    dict(geometry=dict(GEO, min_mm=[1, 0, 0])), dict(geometry=dict(GEO, solids=2)),
])
def test_malformed_or_unrelated_replies_cannot_pass(tmp_path, bad):
    job = CheckJob.prepare(tmp_path, CANDIDATE, Target.request(TEXT), None)
    assert TEXT not in job.arguments and job.stdin == TEXT.encode()
    good = dict(schema="cadagent.check/1", freecad=VERSION, inputs=job.inputs, status="verified",
                rows=[dict(kind="material", status="pass")], geometry=deepcopy(GEO), scope="declared_checks")
    assert job.checked(json.dumps(good).encode(), 0, VERSION) == good
    with pytest.raises(ValueError):
        job.checked(json.dumps(good).encode(), 1, VERSION)
    with pytest.raises(ValueError):
        job.checked(json.dumps({**good, **bad}).encode(), 0, VERSION)
