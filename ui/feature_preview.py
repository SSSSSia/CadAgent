"""A temporary Coin subtree for the signed volume difference of a feature edit."""
from __future__ import annotations

from ui.strings import t


ADDED = "#00ad80"
REMOVED = "#f05430"


def _surface(coin, shape, color):
    """Tessellate a detached copy. The document's own mesh and style stay intact."""
    tolerance = max(0.0001, min(0.05, shape.BoundBox.DiagonalLength / 800))
    vertices, triangles = shape.copy().tessellate(tolerance)
    if not triangles or len(triangles) > 250_000:
        raise ValueError(t("feature_preview_mesh"))
    points = [(v.x, v.y, v.z) for v in vertices]
    indices = [index for triangle in triangles for index in (*triangle, -1)]
    group = coin.SoSeparator()
    material = coin.SoMaterial()
    rgb = tuple(int(color[i:i + 2], 16) / 255 for i in (1, 3, 5))
    material.diffuseColor.setValue(*rgb)
    material.emissiveColor.setValue(*(0.2 * v for v in rgb))
    material.transparency.setValue(0.38)
    coords = coin.SoCoordinate3()
    coords.point.setValues(0, len(points), points)
    faces = coin.SoIndexedFaceSet()
    faces.coordIndex.setValues(0, len(indices), indices)
    for child in (material, coords, faces):
        group.addChild(child)
    return group


def _scene(state):
    import FreeCAD
    import FreeCADGui

    doc = FreeCAD.ActiveDocument
    name, _, key = state["target"].partition(".")
    obj = doc.getObject(key) if doc and doc.Name == name else None
    if (obj is None or f"{doc.Uid}:{obj.ID}" != state["identity"]
            or getattr(obj, "CadAgentPlan", None) != state["record"]):
        raise ValueError(t("feature_preview_stale"))
    gui_doc = FreeCADGui.getDocument(name)
    view = gui_doc.activeView() if gui_doc else None
    graph = view.getSceneGraph() if hasattr(view, "getSceneGraph") else None
    if graph is None:
        raise ValueError(t("feature_preview_no_view"))
    return graph, obj.Shape.hashCode()


class FeaturePreview:
    """Own just one overlay and its exact parent, even if focus moves to a new view."""

    def __init__(self, state):
        self.state = state
        self.graph = self.node = self.stamp = None
        self._observing = False

    def show(self, result):
        self.clear()
        import FreeCAD
        from pivy import coin

        graph, stamp = _scene(self.state)
        node = coin.SoSeparator()
        picks = coin.SoPickStyle()
        picks.style.setValue(coin.SoPickStyle.UNPICKABLE)
        node.addChild(picks)
        # Removed material would otherwise be hidden behind the original faces.
        depth = coin.SoDepthBuffer()
        depth.test.setValue(False)
        # The SWIG wrapper exposes SoNode.write() under the same name.
        depth.getField("write").setValue(False)
        node.addChild(depth)
        for key, color in (("added", ADDED), ("removed", REMOVED)):
            if result[key] is not None:
                node.addChild(_surface(coin, result[key], color))
        # Keep the scene alive through document close until we detach our node.
        graph.ref()
        self.graph, self.node, self.stamp = graph, node, stamp
        try:
            graph.addChild(node)
            FreeCAD.addDocumentObserver(self)
            self._observing = True
        except Exception:
            self.clear()
            raise

    def current(self):
        if self.node is None:
            return False
        try:
            graph, stamp = _scene(self.state)
            return stamp == self.stamp and graph.findChild(self.node) >= 0
        except (ValueError, RuntimeError, ReferenceError, AttributeError):
            return False

    def slotActivateDocument(self, doc):
        # The dialog timer handles a changed view and unregisters observers
        # outside FreeCAD's notification. Detach now even on a brief switch.
        if not doc or doc.Name != self.state["target"].partition(".")[0]:
            self._detach()

    def slotDeletedDocument(self, doc):
        if doc.Name == self.state["target"].partition(".")[0]:
            self._detach()

    def clear(self):
        try:
            self._detach()
        finally:
            if self._observing:
                import FreeCAD
                FreeCAD.removeDocumentObserver(self)
                self._observing = False

    def _detach(self):
        graph, node = self.graph, self.node
        self.graph = self.node = self.stamp = None
        if graph is not None:
            try:
                if graph.findChild(node) >= 0:
                    graph.removeChild(node)
            finally:
                graph.unref()
