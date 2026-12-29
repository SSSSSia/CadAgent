"""Measure a local BREP with isolated FreeCAD Python. Output one JSON verdict.

Supply exactly one independent target. A successful verdict covers only the
listed checks. Exit 0 verified, 1 mismatch, 2 unconfirmed or invalid input.
"""
from __future__ import annotations

import argparse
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
    targets.add_argument("--request", help="fully specified construction text, or - for UTF-8 stdin")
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


def run(argv):
    reply = dict(schema="cadagent.check/1", status="unconfirmed", rows=[])
    step = "invalid_arguments"
    try:
        args = arguments(argv)
        if not sys.flags.isolated:
            return dict(reply, reason="requires_isolated_python")
        step = "kernel_unavailable"
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from core.contract_files import InputError, Target, load_brep
        with tempfile.TemporaryDirectory(prefix="cadagent_check_", ignore_cleanup_errors=True) as root:
            for key in ("FREECAD_USER_HOME", "FREECAD_USER_DATA", "FREECAD_USER_TEMP", "CADAGENT_DATA_DIR"):
                os.environ[key] = root
            import FreeCAD
            import Part  # noqa: F401
            if FreeCAD.GuiUp or FreeCAD.listDocuments():
                return dict(reply, reason="requires_fresh_interpreter")
            reply["freecad"] = list(FreeCAD.Version()[:3])
            try:
                if args.request is not None:
                    step = "uncovered_request"
                    request = sys.stdin.buffer.read(8193).decode("utf8") if args.request == "-" else args.request
                    target = Target.request(request)
                elif args.spec:
                    target = Target.specification(args.spec)
                else:
                    step = "invalid_reference"
                    target = Target.from_brep(args.reference)
                step = "invalid_candidate"
                if args.reference and args.brep == args.reference:
                    return dict(reply, reason="self_reference")
                shape, checksum = load_brep(args.brep)
                if args.reference and args.brep.samefile(args.reference):
                    return dict(reply, reason="self_reference")
                step = "measurement_unavailable"
                result = target.evaluate(shape, checksum, before=args.before)
            except InputError as exc:
                return dict(reply, reason=str(exc))
            if FreeCAD.listDocuments() or "core.config" in sys.modules:
                return dict(reply, reason="isolation_failed")
            return result
    except Exception:
        return dict(reply, reason=step)


if __name__ == "__main__":
    result = run(sys.argv[1:])
    print(json.dumps(result, allow_nan=False, ensure_ascii=True, separators=(",", ":")))
    raise SystemExit(CODES[result["status"]])
