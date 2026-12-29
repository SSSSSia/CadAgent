"""Measure a local BREP with isolated FreeCAD Python. Output one JSON verdict.

Supply exactly one independent target. A successful verdict covers only the
listed checks. Exit 0 verified, 1 mismatch, 2 unconfirmed or invalid input.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile

CODES = {"verified": 0, "mismatch": 1, "unconfirmed": 2}


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        # Never echo arbitrary input, arguments, paths or exception messages.
        raise ValueError("Invalid arguments")


def arguments(argv):
    parser = _Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--brep", type=Path, required=True, help="candidate .brep or .brp in world mm")
    targets = parser.add_mutually_exclusive_group(required=True)
    targets.add_argument("--request", help="fully specified construction text")
    targets.add_argument("--reference", type=Path, help="independent reference BREP in the same frame")
    targets.add_argument("--spec", type=Path, help="version 1 JSON acceptance specification")
    parser.add_argument("--before", type=Path, help="baseline BREP, required only for a change specification")
    flags = [a.partition("=")[0] for a in argv if a.startswith("--")]
    if len(flags) != len(set(flags)):
        parser.error("Repeated option")
    args = parser.parse_args(argv)
    if args.before and not args.spec:
        parser.error("Unexpected baseline")
    return args


def _read(path, extensions, limit):
    if (path.suffix.lower() not in extensions or path.anchor.startswith(("//", chr(92)*2))
            or not path.is_file() or not 0 < path.stat().st_size <= limit):
        raise ValueError("Invalid input")
    with path.open("rb") as stream:
        data = stream.read(limit+1)
    if not data or len(data) > limit:
        raise ValueError("Invalid input")
    return data


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _shape(path, record, key):
    import Part

    data = _read(path, (".brep", ".brp"), 32 * 1024 * 1024)
    record[key + "_sha256"] = _digest(data)
    shape = Part.Shape()
    shape.importBrepFromString(data.decode("utf8"))
    return shape


def run(argv):
    reply = dict(schema="cadagent.check/1", status="unconfirmed", rows=[])
    step = "invalid_arguments"
    try:
        args = arguments(argv)
        if not sys.flags.isolated:
            return dict(reply, reason="requires_isolated_python")
        step = "kernel_unavailable"
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from core.contract_check import check, parse_request, parse_spec
        with tempfile.TemporaryDirectory(prefix="cadagent_check_", ignore_cleanup_errors=True) as root:
            for key in ("FREECAD_USER_HOME", "FREECAD_USER_DATA", "FREECAD_USER_TEMP", "CADAGENT_DATA_DIR"):
                os.environ[key] = root
            import FreeCAD
            import Part  # noqa: F401
            if FreeCAD.GuiUp or FreeCAD.listDocuments():
                return dict(reply, reason="requires_fresh_interpreter")
            reply["freecad"] = list(FreeCAD.Version()[:3])
            record = reply["inputs"] = {}
            contract = reference = before = None
            if args.request is not None:
                step = "uncovered_request"
                record.update(source="request", request_sha256=_digest(args.request.encode("utf8")))
                contract = parse_request(args.request)
                if not contract:
                    return dict(reply, reason=step)
            elif args.spec:
                step = "invalid_spec"
                data = _read(args.spec, (".json",), 65536)
                record.update(source="spec", spec_sha256=_digest(data))
                contract = parse_spec(data.decode("utf-8-sig"))
                if bool(contract[2]) != bool(args.before):
                    return dict(reply, reason="baseline_mismatch")
                if args.before:
                    step = "invalid_baseline"
                    before = _shape(args.before, record, "before")
            else:
                step = "invalid_reference"
                record["source"] = "reference"
                if args.brep.samefile(args.reference):
                    return dict(reply, reason="self_reference")
                reference = _shape(args.reference, record, "reference")
            step = "invalid_candidate"
            shape = _shape(args.brep, record, "candidate")
            step = "measurement_unavailable"
            result = check(shape, contract=contract, reference=reference, before=before)
            if FreeCAD.listDocuments() or "core.config" in sys.modules:
                return dict(reply, reason="isolation_failed")
            json.dumps(result, allow_nan=False)
            return dict(reply, **result)
    except Exception:
        return dict(reply, reason=step)


if __name__ == "__main__":
    result = run(sys.argv[1:])
    print(json.dumps(result, allow_nan=False, ensure_ascii=True, separators=(",", ":")))
    raise SystemExit(CODES[result["status"]])
