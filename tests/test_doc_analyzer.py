"""Face adapter tests for the FreeCAD API, without importing the GUI."""
from __future__ import annotations

import math
import sys
from types import SimpleNamespace as Data

from core.geometry_analyzer import ShapeInfo, SolidInfo, extract_holes
from tests.helpers import load_module


def _adapter(monkeypatch):
    monkeypatch.setitem(sys.modules, "FreeCAD", Data(Vector=lambda *coords: coords))
    return load_module("doc_analyzer", "core", "doc_analyzer.py")


def _cylinder(lo=0, hi=10, inward=True):
    # The cutter starts outside the object. Its center is not the bore center.
    return Data(
        Surface=Data(TypeId="Part::GeomCylinder", Radius=5,
                     Center=Data(x=35, y=0, z=-1), Axis=Data(x=0, y=0, z=1)),
        ParameterRange=(0, math.tau, lo + 1, hi + 1),
        Area=math.tau * 5 * (hi - lo),
        BoundBox=Data(ZMin=lo, ZMax=hi),
        valueAt=lambda u, v: (30, 0, v - 1),
        normalAt=lambda u, v: (1 if inward else -1, 0, 0),
    )


def _holes(adapter, face, inside=lambda *args: False):
    solid = Data(BoundBox=Data(ZMin=0, ZMax=10), isInside=inside)
    info = adapter._extract_face_info(face, solid)
    return extract_holes(ShapeInfo(solids=[SolidInfo(faces=[info])]))


def test_surface_types_match_freecad_and_older_adapters(monkeypatch):
    adapter = _adapter(monkeypatch)
    assert adapter._surface_type(Data(TypeId="Part::GeomPlane")) == "Plane"
    assert adapter._surface_type(Data(geomType="Cone")) == "Cone"
    assert adapter._surface_type(Data(geomType=lambda: "Sphere")) == "Sphere"
    assert adapter._surface_type(type("Cylinder", (), {})()) == "Cylinder"


def test_cylinder_outward_or_trimmed_is_not_a_bore(monkeypatch):
    adapter = _adapter(monkeypatch)
    assert not _holes(adapter, _cylinder(inward=False))
    split = _cylinder()
    split.ParameterRange = (0, math.pi, 1, 11)
    assert not _holes(adapter, split)
    cross_drilled = _cylinder()
    cross_drilled.Area -= 15
    assert not _holes(adapter, cross_drilled)


def test_cylinder_uses_trimmed_span_and_probes_blind_floor(monkeypatch):
    adapter = _adapter(monkeypatch)
    hole, = _holes(adapter, _cylinder())
    assert hole.center == (35, 0, 5) and hole.through is True
    blind, = _holes(adapter, _cylinder(lo=4), lambda point, *args: point[2] < 4)
    assert blind.through is False and blind.depth == 6
    uncertain, = _holes(adapter, _cylinder(lo=4))
    assert uncertain.through is None


def test_kernel_measurement_failure_cannot_pass_a_bore(monkeypatch):
    def unavailable(*args):
        raise RuntimeError("no classifier")

    hole, = _holes(_adapter(monkeypatch), _cylinder(lo=1), unavailable)
    assert hole.through is None
