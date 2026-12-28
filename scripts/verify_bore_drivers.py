"""Run with FreeCAD's python.exe -I -B -X utf8 scripts/verify_bore_drivers.py."""
from __future__ import annotations

import math
import os
from pathlib import Path
import shutil
import sys
import tempfile


def _plan(tool, params, pattern=None):
    nodes = [dict(id="stock", op="box", size=[60, 60, 60], anchor="center"),
             dict(id="bit", op="cylinder", **tool)]
    if pattern:
        nodes.append(dict(id="tools", input="bit", **pattern))
    nodes.append(dict(id="result", op="cut", left="stock", right=nodes[-1]["id"]))
    return dict(params=params, nodes=nodes, output="result")


def _cases():
    for k, axis in enumerate("XYZ"):
        for side in (-1, 1):
            # The opening is at ±30, and the tool starts 2 mm outside it.
            start = [3, -5, 4]
            start[k] = side * 32
            floor = start.copy()
            floor[k] = {"terms": {"η": -side}, "offset": side * 30}
            center = start.copy()
            center[k] = {"terms": {"η": -side / 2}, "offset": side * 31}
            inward = "-" + axis if side == 1 else axis
            label = f"{axis} {side:+d} opening"
            length = {"terms": {"η": 1}, "offset": 2}
            for field, params in (
                ("height", dict(origin=start, height=length, axis=inward)),
                ("start", dict(start=floor, end=start)),
                ("end", dict(start=start, end=floor)),
                ("center", dict(origin=center, anchor="center", height=length, axis=inward)),
            ):
                plan = _plan(dict(radius=2, **params), {"η": 8})
                request = dict(kind="bore_group", depth=12, through=False)
                yield f"{label} {field}", plan, request, {"η": 12}, k, side, [start]
            tool = dict(radius={"terms": {"δ": 0.5}}, origin=start, height=10, axis=inward)
            request = dict(kind="bore_group", diameter=6, through=False)
            yield f"{label} diameter", _plan(tool, {"δ": 4}), request, {"δ": 6}, k, side, [start]

            # Four positions at 0/60/120/180 or 0/90/180/270 degrees.
            u, v = (k + 1) % 3, (k + 2) % 3
            seed = [0, 0, 0]
            seed[k], seed[u] = side * 32, 10
            for angle in (-180, 180, 360):
                tool = dict(radius="$v", origin=seed, height=66, axis=inward)
                pattern = dict(op="polar_pattern", origin=[0, 0, 0], axis=inward, angle=angle, count=4)
                locations = []
                degrees = (0, 90, 180, 270) if angle == 360 else (0, 60, 120, 180)
                for degree in degrees:
                    point = [0, 0, 0]
                    a = math.radians(degree) * (side if angle < 0 else -side)
                    point[u], point[v] = 10 * math.cos(a), 10 * math.sin(a)
                    locations.append(point)
                request = dict(kind="bore_group", diameter=6, through=True, count=4)
                yield (f"{label} polar {angle:+d}", _plan(tool, {"v": 2}, pattern), request,
                       {"v": 3}, k, side, locations)
    tool = dict(radius="$u", origin=[-14, 2, -32], height=64)
    pattern = dict(op="linear_pattern", step=[10, 4, 0], count=3)
    request = dict(kind="bore_group", diameter=6, count=3, through=True)
    yield ("Linear group", _plan(tool, {"u": 2}, pattern), request, {"u": 3}, 2, -1,
           [[-14, 2, 0], [-4, 6, 0], [6, 10, 0]])


def _measure(shape, k, side, locations, radius, depth):
    """Analytic mass and material probes independent of the measurement adapter."""
    from FreeCAD import Vector

    shape.check(True)
    n = len(locations)
    volume = 60**3 - n * math.pi * radius**2 * depth
    area = 6 * 60**2 + n * math.tau * radius * (depth - (radius if depth == 60 else 0))
    if (len(shape.Solids) != 1 or not shape.isValid() or abs(shape.Volume - volume) > 1e-5
            or abs(shape.Area - area) > 1e-5):
        raise AssertionError("Unexpected solid count, volume or surface area")
    for location in locations:
        probes = [(0.2, 0, False), (depth - 0.2, 0, False),
                  (depth/2, radius - 0.15, False), (depth/2, radius + 0.15, True)]
        if depth < 60:
            probes.append((depth + 0.2, 0, True))
        for distance, radial, material in probes:
            point = location.copy()
            point[k] = side * (30 - distance)
            point[(k + 1) % 3] += radial
            if shape.isInside(Vector(*point), 1e-7, False) != material:
                raise AssertionError(f"Incorrect material at {point}")


def _exercise(plan, change, expected, k, side, locations):
    from agent.bore_drivers import bore_candidates
    from agent.feature_model import _build
    from core.design_checks import measure_requirements
    from core.design_preservation import compare_bore_material, compare_preserved, snapshot_shape

    original = _build(plan).shape
    depth = 60 if change["through"] else 8
    _measure(original, k, side, locations, 2, depth)
    before = snapshot_shape(original)
    patches = bore_candidates(plan, before, change)
    if patches != [expected]:
        raise AssertionError(f"Expected {expected}, got {patches}")
    result = _build({**plan, "params": {**plan["params"], **patches[0]}}).shape
    _measure(result, k, side, locations, change.get("diameter", 4) / 2, change.get("depth", depth))
    after = snapshot_shape(result)
    rows = measure_requirements(result, [change]) + compare_preserved(before, after, [change])
    rows.append(compare_bore_material(original, result, before, after))
    if any(r["status"] != "pass" for r in rows):
        raise AssertionError("Host measurement or protection check failed")


def run_bore_driver_checks(report):
    import FreeCAD

    if FreeCAD.GuiUp or FreeCAD.listDocuments():
        raise RuntimeError("Use a fresh headless FreeCAD process without open documents")
    for name, *args in _cases():
        try:
            _exercise(*args)
        except Exception as exc:
            report(False, name, str(exc))
        else:
            report(True, name)


def main():
    if not sys.flags.isolated or "FreeCAD" in sys.modules:
        raise SystemExit("Run with a fresh FreeCAD python.exe -I -B -X utf8.")
    root = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix="bore_checks_", ignore_cleanup_errors=True) as tmp:
        for key in ("FREECAD_USER_HOME", "FREECAD_USER_DATA", "FREECAD_USER_TEMP", "CADAGENT_DATA_DIR",
                    "APPDATA", "LOCALAPPDATA", "USERPROFILE", "HOME"):
            os.environ[key] = tmp
        # Pin a minimal package tree before FreeCAD adds installed Mod paths.
        for package, modules in (
            ("agent", ("bore_drivers", "feature_model")),
            ("core", ("feature_plan", "feature_bindings", "coordinates", "planar_profile",
                      "design_checks", "design_preservation", "doc_analyzer", "geometry_analyzer",
                      "local_changes")),
        ):
            dest = Path(tmp) / package
            dest.mkdir()
            (dest / "__init__.py").touch()
            for module in modules:
                shutil.copyfile(root / package / f"{module}.py", dest / f"{module}.py")
        sys.path.insert(0, tmp)
        import agent
        import core
        if any(not Path(p.__file__).resolve().is_relative_to(Path(tmp).resolve()) for p in (agent, core)):
            raise SystemExit("Unexpected source package")
        import FreeCAD
        print("FreeCAD", ".".join(FreeCAD.Version()[:3]))
        results = []

        def report(ok, name, detail=""):
            results.append(ok)
            print("PASS" if ok else "FAIL", name, detail)

        run_bore_driver_checks(report)
        print(f"{sum(results)}/{len(results)} passed")
        if len(results) != 49 or not all(results) or FreeCAD.listDocuments():
            raise SystemExit(1)


if __name__ == "__main__":
    main()
