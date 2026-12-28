"""Exercise links on temporary Part geometry from verify_workbench.py only."""
from __future__ import annotations

import math
from pathlib import Path
import time


def _check_wall_identity():
    """One group can own multiple walls. Same-size neighbors must stay separate."""
    from FreeCAD import Vector
    import Part
    from core.design_checks import measure_requirements
    from ui.inspection_geometry import resolve_faces

    def faces(shape, requirements):
        readings = measure_requirements(shape, requirements)
        assert all(r["status"] == "pass" for r in readings)
        rows = [dict(spec, source="measured feature", **r)
                for spec, r in zip(requirements, readings, strict=True)]
        return resolve_faces(shape, dict(target="Test.Solid", rows=rows))

    axis = Vector(-1, 0, 0)
    stepped = Part.makeCylinder(16, 32, Vector(1, 2, 3), axis)
    stepped = stepped.cut(Part.makeCylinder(2, 38, Vector(4, 2, 3), axis))
    stepped = stepped.cut(Part.makeCylinder(4, 9, Vector(4, 2, 3), axis))
    matches = faces(stepped, [dict(kind="bore_group", diameter=4, axis="X", count=1, through=True),
                              dict(kind="outer_diameter", axis="X", value=32)])
    assert sorted(stepped.Faces[i].Surface.Radius for i in matches[0]) == [2, 4]
    assert [stepped.Faces[i].Surface.Radius for i in matches[1]] == [16]

    slab = Part.makeBox(60, 40, 20)
    claims = []
    for x in (14, 46):
        slab = slab.cut(Part.makeCylinder(3, 25, Vector(x, 14, -1)))
        claims.append(dict(kind="bore_group", diameter=6, axis="Z", count=1,
                           positions=[dict(X=x, Y=14)], through=True))
    matches = faces(slab, claims)
    assert [slab.Faces[matches[i][0]].Surface.Center.x for i in (0, 1)] == [14, 46]
    # An unconstrained count of one in the presence of two distinct candidates
    # is not, by itself, evidence of which physical wall should be marked.
    claims[1].pop("positions")
    assert set(faces(slab, claims)) == {0}


def verify_inspection_view(panel, preview=None):
    import FreeCAD as app
    import FreeCADGui as gui
    import Part
    from pivy import coin  # noqa: F401 — register native Coin types
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication

    from core.design_checks import measure_requirements
    from ui.inspection_geometry import resolve_faces
    from ui.inspection_view import linkable_rows
    from verify_panel_ui import capture

    _check_wall_identity()
    prior = app.ActiveDocument
    doc = app.newDocument("InspectChecks")
    view = gui.getDocument(doc.Name).activeView()
    obj = doc.addObject("Part::Feature", "Measured")
    obj.Shape = Part.makeBox(50, 27, 12).cut(Part.makeCylinder(3, 16, app.Vector(32, 10, -2)))
    doc.recompute()
    view.viewAxonometric()
    view.fitAll()
    graph = view.getSceneGraph()
    shape = obj.Shape
    assert shape.isValid() and math.isclose(shape.Volume, (50*27 - math.pi*9)*12)
    requirements = [
        dict(kind="bore_group", diameter=6, axis="Z", positions=[dict(X=32, Y=10)], through=True),
        dict(kind="extent", axis="X", value=50),
        dict(kind="min", axis="Z", value=1),
    ]
    quotes = ["Z 向直径 6 通孔，中心 (32, 10)", "X 向长度 50", "底部 Z=1"]
    report = dict(target=doc.Name + "." + obj.Name, revision=1, coverage=dict(complete=True),
                  rows=[dict(spec, source=text, **reading) for spec, text, reading
                        in zip(requirements, quotes, measure_requirements(shape, requirements), strict=True)])
    assert [row["status"] for row in report["rows"]] == ["pass", "pass", "fail"]
    assert linkable_rows(report) == {0, 1, 2}
    assert not linkable_rows(dict(report, restored=True)) and not linkable_rows(dict(report, historical=True))
    indices = resolve_faces(shape, report)
    assert [len(indices[i]) for i in range(3)] == [1, 2, 1], indices
    wall = shape.Faces[indices[0][0]]
    assert isinstance(wall.Surface, Part.Cylinder) and math.isclose(wall.Surface.Radius, 3)
    assert all(round(shape.Faces[i].CenterOfMass.x) in (0, 50) for i in indices[1])
    assert math.isclose(shape.Faces[indices[2][0]].CenterOfMass.z, 0, abs_tol=1e-6)
    rim = next(i for i, edge in enumerate(shape.Edges, 1)
               if isinstance(edge.Curve, Part.Circle) and abs(edge.CenterOfMass.z) < 1e-6)

    def settle():
        until = time.monotonic() + .18
        while time.monotonic() < until:
            QApplication.processEvents()
            time.sleep(.01)

    def click(url):
        panel.check_display.anchorClicked.emit(QUrl(url))
        settle()

    def state():
        selected = tuple((s.ObjectName, tuple(s.SubElementNames)) for s in gui.Selection.getSelectionEx(doc.Name))
        return (selected, obj.Shape.hashCode(), doc.UndoCount, obj.ViewObject.Transparency,
                obj.ViewObject.Visibility, len(doc.Objects), panel._session.message_count())

    try:
        panel._reset_inspection()
        panel._append_design_report(report)
        panel.pages.setCurrentIndex(1)
        gui.Selection.addSelection(doc.Name, obj.Name, f"Edge{rim}")
        settle()
        baseline = state()
        assert baseline[0]
        assert "highlight:0" in panel.check_display.toHtml()
        assert panel.btn_related.isVisible()
        camera = view.getCamera()
        click("highlight:1")
        locator = panel._locator
        assert locator.node is not None and graph.findChild(locator.node) >= 0, locator.message
        assert view.getCamera() == camera and state() == baseline
        node = locator.node
        panel.btn_clear_highlight.click()
        assert graph.findChild(node) < 0 and locator.node is None
        panel.btn_related.click()
        assert panel._related_rows == (0, 2), (panel._related_rows, locator.message)
        assert state() == baseline
        capture(panel, preview, "related")
        panel.btn_clear_highlight.click()
        click("locate:0")
        assert locator.node is not None and graph.findChild(locator.node) >= 0, locator.message
        assert view.getCamera() != camera, locator.message
        assert state() == baseline
        if preview:
            dest = Path(preview).with_name(Path(preview).stem + "-highlight.png")
            assert not dest.exists()
            view.saveImage(str(dest), 900, 680, "Current")
            assert not QImage(str(dest)).isNull()
        panel.pages.setCurrentIndex(0)
        assert locator.node is None and state() == baseline
        panel.pages.setCurrentIndex(1)
        click("highlight:2")
        assert locator.node is not None
        obj.Placement = app.Placement(app.Vector(5, 7, 0), app.Rotation())
        doc.recompute()
        panel._poll_inspection()
        click("highlight:2")
        assert locator.node is None and not panel.btn_related.isVisible()
        print("PASS real Coin overlay, camera framing, edge reverse lookup and stale-link refusal", flush=True)
    finally:
        panel._reset_inspection()
        app.closeDocument(doc.Name)
        if prior:
            app.setActiveDocument(prior.Name)
