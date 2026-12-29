"""Shared, data-only contract inputs for the workbench and the isolated CLI."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import re
from pathlib import Path

from core.contract_check import check, parse_request, parse_spec

SCHEMA = "cadagent.check/1"


class InputError(ValueError):
    """A closed reason code. Do not echo documents, paths or exceptions."""


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def read_local(path, extensions, limit):
    path = Path(path)
    if (path.suffix.lower() not in extensions or path.anchor.startswith(("//", chr(92)*2)) or ":" in path.name
            or not path.is_file() or not 0 < path.stat().st_size <= limit):
        raise ValueError("Invalid input")
    with path.open("rb") as stream:
        data = stream.read(limit+1)
    if not data or len(data) > limit:
        raise ValueError("Invalid input")
    return data


def write_new(name, ext, data):
    path = Path(name)
    if not path.suffix:
        path = path.with_suffix(ext)
    if (path.suffix.lower() != ext or path.anchor.startswith(("//", chr(92)*2))
            or ":" in path.name or not path.is_absolute()):
        raise ValueError("Local path required")
    with path.open("xb") as stream:
        stream.write(data)


def read_brep(path):
    """Reject truncated/concatenated files before entering the native reader.

    Envelope checks are not a parser. Never feed external BREP bytes into a
    running workbench kernel. The workbench uses a timed separate process.
    """
    data = read_local(path, (".brep", ".brp"), 32 * 1024 * 1024)
    if (data.count(b"CASCADE Topology") != 1 or b"\x00" in data
            or not re.match(rb"(?:DBRep_DrawableShape\s+)?\s*CASCADE Topology V[123],", data[:256])
            or not re.search(rb"\*\s+[+\-]1 [0-9]+\s*\Z", data[-256:])):
        raise ValueError("Incomplete BREP")
    return data


def _shape(data):
    import Part

    shape = Part.Shape()
    shape.importBrepFromString(data.decode("utf8"))
    if shape.isNull():
        raise ValueError("No shape")
    return shape


def load_brep(path):
    data = read_brep(path)
    return _shape(data), digest(data)


@dataclass(frozen=True)
class Target:
    source: str
    raw: bytes
    contract: tuple | None = None

    @property
    def checksum(self):
        return digest(self.raw)

    @property
    def needs_before(self):
        return bool(self.contract and self.contract[2])

    @classmethod
    def request(cls, text):
        contract = parse_request(text)
        if not contract:
            raise InputError("uncovered_request")
        return cls("request", text.encode("utf8"), contract)

    @classmethod
    def specification(cls, path):
        try:
            raw = read_local(path, (".json",), 65536)
            return cls("spec", raw, parse_spec(raw.decode("utf-8-sig")))
        except Exception as exc:
            raise InputError("invalid_spec") from exc

    @classmethod
    def from_brep(cls, path):
        try:
            return cls("reference", read_brep(path))
        except Exception as exc:
            raise InputError("invalid_reference") from exc

    def evaluate(self, shape, candidate_digest, *, before=None):
        import FreeCAD

        if self.needs_before != bool(before):
            raise InputError("baseline_mismatch")
        baseline = None
        record = {"source": self.source, self.source + "_sha256": self.checksum,
                  "candidate_sha256": candidate_digest}
        if before:
            try:
                baseline, record["before_sha256"] = load_brep(before)
            except Exception as exc:
                raise InputError("invalid_baseline") from exc
        try:
            reference = _shape(self.raw) if self.source == "reference" else None
        except Exception as exc:
            raise InputError("invalid_reference") from exc
        result = check(shape, contract=self.contract, reference=reference, before=baseline)
        result.update(schema=SCHEMA, inputs=record, freecad=list(FreeCAD.Version()[:3]))
        json.dumps(result, allow_nan=False)
        return result
