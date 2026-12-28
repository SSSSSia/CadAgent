"""Geometry-to-report links must be conservative and session-local."""
from copy import deepcopy
import sys
from types import SimpleNamespace as Obj

import pytest

from ui.inspection_geometry import related_rows, resolve_faces
from ui.inspection_view import InspectionView, linkable_rows


@pytest.fixture(autouse=True)
def fake_surfaces(monkeypatch):
    surfaces = Obj(_surface_type=lambda surface: surface.TypeId.removeprefix("Part::Geom"))
    monkeypatch.setitem(sys.modules, "core.doc_analyzer", surfaces)


def _report():
    return dict(target="Test.Output", revision=1, coverage={"complete": True}, rows=[
        dict(kind="extent", axis="Z", source="height", value=10, status="pass", measured="10 mm"),
        dict(kind="min", axis="Z", source="bottom", value=0, status="pass", measured="0 mm"),
        dict(kind="volume", source="volume", value=100, status="pass", measured="100 mm³"),
        dict(kind="max", axis="Z", source="top", value=11, status="fail", measured="10 mm"),
        dict(kind="bore_group", diameter=1, source="diameter", status="fail", measured="None"),
    ])


@pytest.mark.parametrize("bad", [
    {"stale": True}, {"restored": True}, {"restore_failed": True}, {"historical": True},
    {"gaps": {"reasons": ["stale_review"]}}, {"gaps": {"reasons": ["rollback_failed"]}},
    {"target": None}, {"rows": None}, {"historical": 1},
])
def test_unsafe_reports_not_clickable_or_selectable(bad):
    report = {**_report(), **bad}
    assert not linkable_rows(report)
    view = InspectionView()
    assert view.highlight(report, None, 0) == () and view.message and not view.node
    view.clear()
    assert not view.message


def test_indices_are_in_unsorted_order_and_unconfirmed_sources_are_excluded():
    r = _report()
    assert linkable_rows(r) == {0, 1, 3}
    r["gaps"] = dict(unconfirmed=[0])
    assert linkable_rows(r) == {1, 3}
    r["rows"][1]["measured"] = ""
    r["rows"][3]["source"] = None
    assert not linkable_rows(r)


def _shape():
    class Face:
        def __init__(self, z):
            self.Surface = Obj(TypeId="Part::GeomPlane")
            self.CenterOfMass = (0, 0, z)
            self.sign = 1 if z else -1
            self.Edges = []

        def normalAt(self, u, v):
            return (0, 0, self.sign)

        def isSame(self, other):
            return self is other

    shared = Obj()
    shared.isSame = lambda e: e is shared
    end, start = Face(10), Face(0)
    start.Edges.append(shared)
    end.Edges.append(shared)
    return Obj(Faces=[end, start], Solids=[Obj(Faces=[start, end])], Edges=[shared],
               BoundBox=Obj(XMin=0, YMin=0, ZMin=0, XMax=10, YMax=10, ZMax=10))


def test_live_measurement_and_topological_identity_override_face_order_and_prose():
    r, shape = _report(), _shape()
    before = deepcopy(r)
    assert resolve_faces(shape, r) == {0: (0, 1), 1: (1,), 3: (0,)}
    assert r == before
    r["rows"][3]["measured"] = "11 mm"
    assert not resolve_faces(shape, r, 3)
    r["rows"][1]["status"] = "fail"
    assert not resolve_faces(shape, r, 1)
    shape.Solids *= 2
    assert not resolve_faces(shape, r)


@pytest.mark.parametrize("names, expected", [
    (["Face1"], (0, 3)), (["Face2"], (0, 1)), (["Edge1"], (0, 1, 3)),
    (["Face0", "Face3", "Edge9", "Nested.Face1", "Face1junk", "Vertex2", None], ()),
])
def test_reverse_lookup_accepts_only_exact_local_face_or_edge_names(names, expected):
    shape = _shape()
    assert related_rows(shape, resolve_faces(shape, _report()), names) == expected


def test_overlay_removes_only_its_own_node_once():
    remaining = [object(), object()]
    old = list(remaining)
    view = InspectionView()
    view.node = object()
    remaining.insert(1, view.node)
    refs = [1]
    view.graph = Obj(findChild=remaining.index, removeChild=remaining.remove, unref=refs.pop)
    view.clear()
    view.clear()
    assert remaining == old and not refs and view.graph is None
