"""One frozen two-turn case per invocation, alternating versions outside the process.

FreeCAD's python -I -B -X utf8 scripts/benchmark_feature_relations.py --case ... --output ...
Opt in to metered synthetic requests with --online. Without it only self-check the oracle.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

BASE = "a3f45b8d86611c38c021a30046f33305c4a7ca78"
ROOT = Path(__file__).resolve().parents[1]


def _sources(tmp, base):
    for key in ("FREECAD_USER_HOME", "FREECAD_USER_DATA", "FREECAD_USER_TEMP", "CADAGENT_DATA_DIR"):
        os.environ[key] = str(tmp)
    path = tmp / "src"
    path.mkdir()
    if base:
        data = subprocess.check_output(["git", "archive", "--format=zip", BASE, "agent", "core"], cwd=ROOT)
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for info in archive.infolist():
                if info.filename.endswith(".py") and len(Path(info.filename).parts) == 2:
                    archive.extract(info, path)
    else:
        for pkg in ("agent", "core"):
            (path / pkg).mkdir()
            for module in (ROOT / pkg).glob("*.py"):
                shutil.copyfile(module, path / pkg / module.name)
    sys.path.insert(0, str(path))
    digest = hashlib.sha256()
    for module in sorted(path.glob("*/*.py")):
        digest.update(module.relative_to(path).as_posix().encode()+b"\0"+module.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()[:16]


def _online(case, base, folder, backend, tmp):
    import agent
    from core import logger
    for module in (agent, logger):
        if not Path(module.__file__).resolve().is_relative_to(tmp.resolve()):
            raise RuntimeError("backend isolation")
    logger.log_info = logger.log_error = logger.log_warning = logger.log_quiet = lambda *a, **kw: None
    import FreeCAD as App
    from unittest.mock import patch
    from agent import feature_model, tools
    from agent.verification import _output
    from core.session import ChatSession
    import benchmark_cad as bench
    from section_oracle import _same, assess
    from section_holdout import CASES

    if (App.GuiUp or App.listDocuments()
            or not Path(App.getUserAppDataDir()).resolve().is_relative_to(tmp.resolve())
            or not Path(tools.__file__).resolve().is_relative_to(tmp.resolve())):
        raise RuntimeError("use a fresh interpreter")
    doc = App.newDocument("Synthetic")
    rows, session, variables = [], ChatSession(), {}
    try:
        for index, (text, _) in enumerate(case["turns"], 1):
            if bench._skip_dependent(rows, case["id"], index):
                continue
            before = None if index == 1 else _output(doc, "")[1].copy()
            turn = dict(prompt=text, expected=(case, index, before))
            prepared = []
            prepare = feature_model.prepare

            def observe(*args, **kwargs):
                model = prepare(*args, **kwargs)
                # Only the initial privately evaluated geometry. Never change
                # it or feed scoring information back to either agent.
                prepared.append(model.shape)
                return model

            with patch.object(feature_model, "prepare", observe):
                result = bench._run_turn(turn, session, variables, doc, True, folder, index, score=assess)
            if prepared:
                results = []
                for shape in prepared:
                    try:
                        results.append(assess(shape, turn["expected"]))
                    except Exception:
                        results.append(["unmeasurable"])
                result["prepared_differences"] = results
            if not result["commits"]:
                try:
                    result["unchanged"] = not doc.Objects if before is None else _same(_output(doc, "")[1], before)
                except Exception:
                    result["unchanged"] = None
            # Keep only public categories and numerical evidence.
            row = {k: result[k] for k in (
                "attempts", "calls", "seconds", "commits", "agent_success", "first_scorable",
                "first_match", "first_outcome", "final_scorable", "final_match", "outcome",
                "differences", "stop_reason", "events", "coverage", "statuses", "transport_error",
                "usage_reported_calls", "tokens", "geometry_sha256", "volume_mm3", "review_issues",
                "rejections", "commit_differences", "prepared_differences", "unchanged", "section_trial",
                "diagnostics", "first_tool", "archive_errors", "transport_failures", "published_links",
            ) if k in result}
            row.update(id=case["id"], turn=index)
            rows.append(row)
            print(index, row["calls"], row["outcome"], flush=True)
        return dict(mode="online", freecad=App.Version()[:3], backend=backend,
                    base=BASE if base else None, max_calls=bench.MAX_CALLS, rows=rows,
                    evaluator=bench._source_id(ROOT / "scripts", (
                        "section_oracle.py", "benchmark_feature_relations.py", "benchmark_cad.py",
                        "benchmark_subset.py")), suite=bench._digest(CASES))
    finally:
        App.closeDocument(doc.Name)


def _verify():
    from section_holdout import CASES
    from section_oracle import _reference, assess
    checks = 0
    for case in CASES:
        stock = case.get("stock", [[-30, 0, 0], [60, 40, 13]])
        if case["turns"][0][1] == "open_pair":
            samples = ([[[-18, 0, 7], [8, 40, 6]], [[10, 0, 7], [8, 40, 6]]],
                       [[[-16, 0, 7], [4, 40, 6]], [[12, 0, 7], [4, 40, 6]]])
        elif case["turns"][0][1] == "open_recess":
            samples = ([[[-26, 2, 3], [52, 34, 10]]], [[[-26, 2, 6], [52, 34, 7]]])
        else:
            samples = [p[1] for p in case["turns"]]
        before = None
        for n, sample in enumerate(samples, 1):
            shape = _reference(stock, sample)
            spec = (case, n, before)
            assert not assess(shape, spec)
            assert assess(_reference(stock, []), spec)
            if n == 2:
                assert assess(before, spec)
            before = shape
            checks += 1
    print("PASS", checks, "oracle positives, negatives and unchanged second turns")


def main():
    if not sys.flags.isolated:
        raise SystemExit("Run isolated")
    sys.path.insert(0, str(ROOT / "scripts"))
    from section_holdout import CASES
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", action="store_true")
    parser.add_argument("--online", action="store_true")
    parser.add_argument("--case", choices=[c["id"] for c in CASES])
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.online and (not args.case or not args.output or args.output.exists()):
        parser.error("Select a synthetic case and a new directory")
    with tempfile.TemporaryDirectory(prefix="section_pair_", ignore_cleanup_errors=True) as t:
        tmp = Path(t)
        key = _sources(tmp, args.baseline)
        if not args.online:
            import FreeCAD  # noqa: F401
            return _verify()
        args.output.mkdir()
        case = next(c for c in CASES if c["id"] == args.case)
        result = _online(case, args.baseline, args.output, key, tmp)
        with (args.output / "result.json").open("x", encoding="utf8") as f:
            json.dump(result, f, indent=2, allow_nan=False)
        logging.shutdown()


if __name__ == "__main__":
    main()
