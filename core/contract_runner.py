"""Prepare a private kernel check and validate the actual worker reply.

Do not import FreeCAD, Part or the provider here. The GUI sends exact bytes
to a fresh interpreter without putting the request or original paths on its
command line. Offline callers can use the CLI directly.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import math
from pathlib import Path

from core.contract_check import decision
from core.contract_files import InputError, SCHEMA, digest, read_brep


@dataclass(frozen=True)
class CheckJob:
    arguments: list[str]
    inputs: dict
    stdin: bytes
    kinds: list[str]
    geometry: dict

    @classmethod
    def prepare(cls, directory, snapshot, source, before):
        if source.needs_before != bool(before):
            raise InputError("baseline_mismatch")
        target = source.source
        args = ["--brep", "candidate.brep", "--" + target]
        files = {"candidate.brep": snapshot.brep}
        inputs = {"candidate_sha256": snapshot.checksum, "source": target, target + "_sha256": source.checksum}
        stdin = b""
        if target == "request":
            stdin = source.raw
            args.append("-")
        else:
            name = "reference.brep" if target == "reference" else "checks.json"
            args.append(name)
            files[name] = source.raw
        if before:
            files["before.brep"] = read_brep(before)
            inputs["before_sha256"] = digest(files["before.brep"])
            args += ["--before", "before.brep"]
        for name, data in files.items():
            with (Path(directory) / name).open("xb") as stream:
                stream.write(data)
        if target == "reference":
            kinds = ["reference"]
        else:
            specs, brief, change = source.contract
            kinds = [s["kind"] for s in specs]
            if brief:
                kinds += ["solids", *(s["kind"] for s in brief.data["checks"])]
            if change:
                kinds.append("change")
        return cls(args, inputs, stdin, kinds, snapshot.info)

    def checked(self, data, code, version):
        if not data or len(data) > 2 * 1024 * 1024:
            raise InputError("invalid_reply")
        result = json.loads(data)
        rows = result["rows"]
        status = decision(rows)
        g = result["geometry"]
        if (result.get("schema") != SCHEMA or result.get("freecad") != list(version)
                or result.get("inputs") != self.inputs or not rows or result.get("status") != status
                or code != {"verified": 0, "mismatch": 1, "unconfirmed": 2}[status]
                or [row.get("kind") for row in rows] != self.kinds
                or any(r.get("status") not in ("pass", "fail", "unknown") for r in rows)
                or result.get("scope") != ("reference_material" if self.kinds == ["reference"] else "declared_checks")
                or any(g.get(k) != self.geometry[k] for k in ("solids", "min_mm", "max_mm"))
                or not math.isclose(g["volume_mm3"], self.geometry["volume_mm3"], rel_tol=0, abs_tol=1e-7)):
            raise InputError("invalid_reply")
        json.dumps(result, allow_nan=False)
        return result
