"""Exercise the real subprocess protocol with independent, temporary solids."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile


def verify_cli(report):
    import FreeCAD as App
    import Part
    from FreeCAD import Vector

    with tempfile.TemporaryDirectory(prefix="cadagent_contract_") as directory:
        root = Path(directory)
        script = Path(__file__).with_name("check_cad_contract.py")
        stock = Part.makeBox(32, 18, 24, Vector(-2, 3, -4))

        def drill(y):
            return stock.cut(Part.makeCylinder(2.5, 11, Vector(32, y, 5), Vector(-1, 0, 0)))

        original = drill(9)
        shifted = drill(11)
        assert math.isclose(original.Volume, shifted.Volume) and math.isclose(original.Area, shifted.Area)
        for label, shape in (("stock", stock), ("target", original), ("moved", shifted),
                             ("extra", Part.makeCompound([original, stock.Faces[0]]))):
            shape.exportBrep(str(root / (label + ".brep")))

        def invoke(code, *flags, candidate="target"):
            path = root / (candidate + ".brep")
            before = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in root.iterdir()}
            proc = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(script),
                                   "--brep", str(path), *flags], cwd=root, timeout=60, capture_output=True)
            reply = json.loads(proc.stdout)
            assert proc.returncode == code and reply["status"] == ("verified", "mismatch", "unconfirmed")[code], (
                proc.returncode, reply.get("reason"), reply.get("status"))
            assert reply["freecad"] == list(App.Version()[:3]) and reply["schema"] == "cadagent.check/1"
            if code != 2:
                assert reply["inputs"]["candidate_sha256"] == before[path.name]
            assert before == {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in root.iterdir()}
            return reply

        request = ("新建长方体，最小角点(-2,3,-4)，XYZ尺寸32×18×24。"
                   "从(30,9,5)沿-X钻半径2.5、深9的盲孔。")
        actual = invoke(0, "--request", request)
        assert actual["rows"][0]["missing_mm3"] + actual["rows"][0]["extra_mm3"] < 1e-6
        hole, = actual["geometry"]["axial_bores"]["bores"]
        assert hole["through"] is False and hole["axis"] == "X" and hole["diameter_mm"] == 5
        assert hole["depth_mm"] == 9 and hole["center_mm"] == [25.5, 9, 5]
        unknown = invoke(2, "--request", request + "额外要求外观光滑。")
        assert unknown["reason"] == "uncovered_request" and not unknown["rows"]
        assert invoke(2, "--reference", "target.brep")["reason"] == "self_reference"
        invoke(2, "--reference", "target.brep", candidate="extra")
        data = (root/"target.brep").read_bytes()
        for broken in (data[:-300], data + data, data + b"invalid"):
            (root/"broken.brep").write_bytes(broken)
            assert invoke(2, "--request", request, candidate="broken")["reason"] == "invalid_candidate"
        diff, = invoke(1, "--reference", "target.brep", candidate="moved")["rows"]
        assert diff["missing_mm3"] > 0 and math.isclose(diff["missing_mm3"], diff["extra_mm3"])
        assert diff["largest_missing"][0]["min_mm"][0] == 21 and diff["largest_extra"]
        localized = invoke(1, "--request", request, candidate="moved")["rows"][0]
        assert localized["largest_missing"] and localized["largest_extra"]
        assert localized["largest_extra"][0]["min_mm"][1] < localized["largest_missing"][0]["min_mm"][1]
        report(True, "Read-only CLI verified a real bore, detected a matched-mass relocation and refused partial evidence")

        spec = dict(version=1, requirements=[dict(kind="extent", axis="X", value=32),
                                            dict(kind="solid_count", value=1)],
                    spatial=dict(solids=1, checks=[dict(kind="opening", at=[24, 9, 5], axis="+X",
                                                       radius=2.4, backed=True)]),
                    change=dict(operation="remove", regions=[dict(min=[21, 6, 2], max=[30, 12, 8])]))

        def edited(code, *options):
            (root / "checks.json").write_text(json.dumps(spec), encoding="utf8")
            return invoke(code, "--spec", "checks.json", *options)

        assert edited(2)["reason"] == "baseline_mismatch"
        args = ("--before", "stock.brep")
        actual = edited(0, *args)
        assert actual["scope"] == "declared_checks" and len(actual["rows"]) == 5
        assert all(row["status"] == "pass" for row in actual["rows"])
        assert math.isclose(actual["rows"][-2]["measured"]["path_clearance"], 2.5)
        assert math.isclose(actual["rows"][-1]["removed_mm3"], math.pi * 2.5**2 * 9)
        assert edited(1, "--before", "target.brep")["rows"][-1]["removed_mm3"] == 0
        spec["change"]["operation"] = "add"
        assert edited(1, *args)["rows"][-1]["status"] == "fail"
        spec["change"]["regions"][0]["min"][0] += .01
        assert edited(1, *args)["rows"][-1]["reason"] == "outside_regions"
        spec["status"] = "pass"
        assert edited(2, *args)["reason"] == "invalid_spec"
        report(True, "CLI remeasured spatial constraints and rejected absent, reversed and out-of-bounds changes")
