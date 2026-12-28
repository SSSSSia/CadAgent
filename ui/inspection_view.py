"""Temporary, unpickable Coin highlights for current measured checks."""
from __future__ import annotations

from ui.inspection_geometry import linkable_rows, related_rows, resolve_faces
from ui.strings import current_lang

__all__ = ["InspectionView", "linkable_rows"]


def _text(zh, en):
    return zh if current_lang() == "zh" else en


def _active(report, watch):
    import FreeCAD
    import FreeCADGui
    from agent.design_state import current_shape

    target = report.get("target")
    if not watch or not watch.pin or target != watch.target or watch.stale(FreeCAD):
        return None
    doc, name, shape = current_shape(target)
    obj = doc.getObject(watch.pin.name)
    view = FreeCADGui.getDocument(doc.Name).activeView()
    if name != target or not obj or not obj.ViewObject.Visibility or not hasattr(view, "getSceneGraph"):
        return None
    return obj, view, shape


def _overlay(coin, faces):
    from ui.feature_preview import _surface

    node = coin.SoSeparator()
    picks = coin.SoPickStyle()
    picks.style.setValue(coin.SoPickStyle.UNPICKABLE)
    node.addChild(picks)
    depth = coin.SoDepthBuffer()
    depth.test.setValue(False)
    depth.getField("write").setValue(False)
    node.addChild(depth)
    for face in faces:
        node.addChild(_surface(coin, face, "#ff8a1e"))
    # Axial views show cylindrical walls edge-on. Draw boundaries too.
    light = coin.SoLightModel()
    light.model.setValue(coin.SoLightModel.BASE_COLOR)
    color = coin.SoBaseColor()
    color.rgb.setValue(1., .32, .03)
    style = coin.SoDrawStyle()
    style.lineWidth.setValue(2.)
    points, counts = [], []
    for face in faces:
        for edge in face.Edges:
            if edge.Length <= 1e-7:
                continue
            line = edge.discretize(Deflection=max(.001, edge.Length / 800))
            if len(line) >= 2:
                counts.append(len(line))
                points.extend(tuple(v) for v in line)
            if len(points) > 250_000:
                raise ValueError("Large boundary")
    coords = coin.SoCoordinate3()
    coords.point.setValues(0, len(points), points)
    lines = coin.SoLineSet()
    lines.numVertices.setValues(0, len(counts), counts)
    for child in (light, color, style, coords, lines):
        node.addChild(child)
    return node


def _frame(view, node):
    """Frame just the overlay, without mutating FreeCAD's global selection."""
    region = view.getViewer().getSoRenderManager().getViewportRegion()
    camera = view.getCameraNode()
    camera.viewAll(node, region, 1.25)


class InspectionView:
    """Own one highlight in its original scene, independently of active view."""

    def __init__(self):
        self.graph = self.node = None
        self.message = ""

    def clear(self):
        graph, node = self.graph, self.node
        self.graph = self.node = None
        self.message = ""
        if graph is not None:
            try:
                if graph.findChild(node) >= 0:
                    graph.removeChild(node)
            finally:
                graph.unref()

    def _unavailable(self):
        self.message = _text("当前实体无法可靠定位该项。请确认对象可见并重新核对。",
                             "No reliable location. Check visibility and measure the current object again.")
        return ()

    def highlight(self, report, watch, index, fit=False):
        """Map an original report row to FaceN names. Never add a document object."""
        self.clear()
        try:
            if type(index) is not int or index not in linkable_rows(report):
                return self._unavailable()
            context = _active(report, watch)
            if context is None:
                return self._unavailable()
            _, view, shape = context
            indices = resolve_faces(shape, report, index).get(index)
            if not indices:
                return self._unavailable()
            from pivy import coin
            import FreeCAD
            faces = shape.Faces
            node = _overlay(coin, [faces[i] for i in indices])
            if watch.stale(FreeCAD):
                return self._unavailable()
            graph = view.getSceneGraph()
            graph.ref()
            self.graph, self.node = graph, node
            graph.addChild(node)
            names = tuple(f"Face{i + 1}" for i in indices)
            self.message = _text(f"已高亮 {len(names)} 个面", f"Highlighted {len(names)} face(s)")
            if fit:
                try:
                    _frame(view, node)
                except Exception:
                    self.message += _text("，此视图无法自动缩放。", ". View framing unavailable.")
            return names
        except Exception:
            # OCC and Coin can raise native exceptions for unsupported topology.
            self.clear()
            return self._unavailable()

    def related(self, report, watch):
        """Find every linked row for selected faces and their bounding edges."""
        self.clear()
        try:
            import FreeCADGui
            context = _active(report, watch) if linkable_rows(report) else None
            if context is None:
                return self._unavailable()
            obj, _, shape = context
            names = [name for item in FreeCADGui.Selection.getSelectionEx(obj.Document.Name)
                     if item.Object == obj for name in item.SubElementNames]
            if not names:
                self.message = _text("请在当前对象上选择面或边。", "Select a face or edge on the current object.")
                return ()
            found = related_rows(shape, resolve_faces(shape, report), names)
            if not found:
                self.message = _text("所选面或边没有可定位的核对项。", "No mapped checks for this selection.")
                return ()
            self.message = _text(f"所选位置关联 {len(found)} 项", f"{len(found)} related check(s)")
            return found
        except Exception:
            return self._unavailable()
