"""Exercise the real Sketcher solver, PartDesign and FCStd persistence in isolation."""
from __future__ import annotations

from copy import deepcopy
import math
from itertools import product
from pathlib import Path


def _plans():
    yield "oblique", {}, dict(op="cylinder", start=[0, 2, 4], end=[12, 16, -5], radius=4)
    yield "axial", {"dy": 18, "r": 3}, dict(op="cylinder", start=[0, 2, 4],
                                             end=[0, {"terms": {"dy": -1}, "offset": 2}, 4], radius="$r")
    yield "center", {"d": 12}, dict(op="cylinder", origin=[2, 1, 6], height="$d", radius=4,
                                     anchor="center", axis="-Y")
    for plane in ("XY", "XZ", "YZ"):
        yield f"extrude {plane}", {"u": 14, "h": -8}, dict(
            op="extrude", origin=[-1, 4, 3], plane=plane, distance="$h",
            profile=[[0, 0], ["$u", 0], ["$u", 2], [3, 6], [0, 6], [0, 0]])
        for angle in (-270, 90, 360):
            yield f"revolve {plane} {angle}", {"r": 4, "a": angle}, dict(
                op="revolve", origin=[2, 3, -4], axis="V", plane=plane, angle="$a",
                profile=[[2, 0], ["$r", 0], ["$r", 5], [2, 5]])


def _examples():
    for name, params, shape in _plans():
        yield name, dict(params=params, nodes=[dict(id="solid", **shape)], output="solid")
    for op in ("linear_pattern", "polar_pattern"):
        options = dict(step=[-6, 1, 0]) if op == "linear_pattern" else dict(axis="Z", origin=[0, 0, 0], angle=-270)
        yield op, dict(params={"r": 2, "p": 9}, nodes=[
            dict(id="a", op="box", size=[40, 40, 8], anchor="center"),
            dict(id="b", op="cylinder", radius="$r", origin=["$p", 0, -5], height=10),
            dict(id="p", op=op, count=4, input="b", **options),
            dict(id="r", op="cut", left="a", right="p")], output="r")
    yield "union", dict(params={"u": 9}, nodes=[
        dict(id="a", op="box", size=[20, 20, 8], anchor="base"),
        dict(id="b", op="cylinder", radius=3, height=5, origin=[0, 0, 7]),
        dict(id="t", op="translate", input="b", offset=[{"terms": {"u": 1}, "offset": -10}, 0, 0]),
        dict(id="r", op="union", left="a", right="t")], output="r")
    yield "groove", dict(nodes=[
        dict(id="a", op="box", size=[20, 20, 8], anchor="base"),
        dict(id="b", op="revolve", plane="XZ", angle=-135, axis="V",
             profile=[[3, 4], [4, 4], [4, 9], [3, 9]]),
        dict(id="r", op="cut", left="a", right="b")], output="r")


def run_native_checks(report, workdir):
    import FreeCAD as app
    import Part

    from agent.feature_model import _build, _confirm_geometry, editor_state
    from agent.native_features import native_model, to_graph, to_native
    from agent.verification import _output
    from core.coordinates import AXES
    from core.feature_plan import FeatureError, decode
    from core.native_plan import parameter_names

    if app.listDocuments():
        raise RuntimeError("Use a fresh interpreter with no open documents.")

    def reopen(doc, name):
        path = str(Path(workdir) / f"Native{name}.FCStd")
        doc.saveAs(path)
        app.closeDocument(doc.Name)
        restored = app.openDocument(path)
        restored.recompute()
        return restored

    def rejects(call, doc):
        before = set(app.listDocuments())
        try:
            call(doc)
        except (FeatureError, ValueError):
            pass
        else:
            raise AssertionError("A conflicting conversion should have been rejected")
        assert app.ActiveDocument is doc and set(app.listDocuments()) == before

    try:
        for i, (name, plan) in enumerate(_examples()):
            src = app.newDocument("Original")
            obj = _build(plan).publish(src)
            record, shape = obj.CadAgentPlan, obj.Shape.copy()
            native = reopen(to_native(src), str(i))
            assert all(s.FullyConstrained for s in native.CadBody.Group[::2])
            assert _output(native, "")[0].endswith(".CadBody")
            _confirm_geometry(native.CadBody.Shape, shape)
            out = to_graph(native)
            assert editor_state(out)["plan"] == plan and obj.CadAgentPlan == record
            _confirm_geometry(_output(out, "")[1], shape)
            app.closeDocument(out.Name)
            app.setActiveDocument(native.Name)
            if name.endswith("_pattern"):
                native.CadInputs.Value002_p = 11
                native.recompute()
                changed = native_model(native)
                assert decode(changed.record)["params"]["p"] == 11
                # The change preserves total volume but moves material.
                assert math.isclose(changed.shape.Volume, shape.Volume) and shape.cut(changed.shape).Volume > 1
            elif name == "extrude XZ":
                sketch = native.CadBody.Group[0]
                index = next(k for k, c in enumerate(sketch.Constraints) if c.Name == "VertexV0")
                sketch.setDatum(index, app.Units.Quantity("-1 mm"))
                native.recompute()
                points = decode(native_model(native).record)["nodes"][0]["profile"]
                assert points[0] == points[-1] == [0, -1]
            app.closeDocument(native.Name)
            app.closeDocument(src.Name)
            report(True, "Native constrained FCStd round trip " + name)

        # A translated pattern must still rotate around the original axis.
        # Compute every expected cutter center outside the graph evaluator.
        for index, (axis, sweep) in enumerate(product(AXES, (-219, 360))):
            origin = [4, -2, 7]
            k = "XYZ".index(axis[-1])
            a, b = (k+1) % 3, (k+2) % 3
            seed = [0, 0, 0]
            seed[k], seed[a] = -26*AXES[axis][k], "$pitch"
            plan = dict(params={"pitch": 10, "diameter": 3.5}, nodes=[
                dict(id="stock", op="box", anchor="center", origin=origin, size=[44]*3),
                dict(id="seed", op="cylinder", axis=axis, height=52, origin=seed,
                     radius={"terms": {"diameter": 0.5}}),
                dict(id="pattern", op="polar_pattern", axis=axis, origin=[0, 0, 0],
                     input="seed", count=4, angle=sweep),
                dict(id="moved", op="translate", input="pattern", offset=origin),
                dict(id="solid", op="cut", left="stock", right="moved")], output="solid")
            src = app.newDocument("Graph")
            _build(plan).publish(src)
            native = to_native(src)
            plan["params"].update(diameter=5, pitch=14)
            for key, prop in parameter_names(plan).items():
                setattr(native.CadInputs, prop, plan["params"][key])
            native.recompute()
            native = reopen(native, f"Pattern{index}")
            expected = Part.makeBox(44, 44, 44, app.Vector(*[x-22 for x in origin]))
            for j in range(4):
                angle = math.radians(j*sweep*(-1 if axis.startswith("-") else 1)/(4 if sweep == 360 else 3))
                p = origin.copy()
                p[k] -= 25
                p[a] += 14*math.cos(angle)
                p[b] += 14*math.sin(angle)
                expected = expected.cut(Part.makeCylinder(2.5, 50, app.Vector(*p), app.Vector(*AXES[axis[-1]])))
            _confirm_geometry(native.CadBody.Shape, expected)
            assert math.isclose(native.CadBody.Shape.Volume, 44**3-4*math.pi*2.5**2*44, abs_tol=1e-6, rel_tol=0)
            graph = to_graph(native)
            assert editor_state(graph)["plan"] == plan
            _confirm_geometry(graph.Objects[0].Shape, expected)
            for doc in (graph, native, src):
                app.closeDocument(doc.Name)
            report(True, f"Native translated pattern round trip, new pitch and diameter, axis {axis}, sweep {sweep}")

        plan = dict(params={"宽度": 36, "diameter": 8}, nodes=[
            dict(id="body", op="box", origin=[1, 2, -4], anchor="center", size=["$宽度", 24, 12]),
            dict(id="tool", op="cylinder", origin=[-2, 0, 7], axis="-Z", height=18,
                 radius={"terms": {"diameter": 0.5}}),
            dict(id="end", op="cut", left="body", right="tool")], output="end")
        original = deepcopy(plan)
        src = app.newDocument("Input")
        _build(plan).publish(src)
        src = reopen(src, "Source")
        native = to_native(src)
        names = parameter_names(plan)
        setattr(native.CadInputs, names["宽度"], 42)
        setattr(native.CadInputs, names["diameter"], 6)
        sketch, pad = native.CadBody.Group[:2]
        index = next(k for k, c in enumerate(sketch.Constraints) if c.Name == "WidthY")
        sketch.setDatum(index, app.Units.Quantity("30 mm"))
        pad.Length = 14
        native.CadBody.Label = "Edited"
        native.recompute()
        native = reopen(native, "Edited")
        expected = Part.makeBox(42, 30, 14, app.Vector(-20, -13, -11)).cut(
            Part.makeCylinder(3, 18, app.Vector(-2, 0, -11)))
        _confirm_geometry(native.CadBody.Shape, expected)
        graph = reopen(to_graph(native), "Graph")
        assert editor_state(src)["plan"] == original
        plan["params"].update(宽度=42, diameter=6)
        plan["nodes"][0]["size"][1:] = [30, 14]
        assert editor_state(graph)["plan"] == plan
        _confirm_geometry(_output(graph, "")[1], expected)
        report(True, "Native variable set, direct dimension and pad length reconstructed and independently measured")
        app.setActiveDocument(native.Name)
        extra = native.addObject("Part::Feature", "Added")
        extra.Shape = Part.makeBox(2, 3, 4)
        extra.Visibility = False
        native.recompute()
        rejects(to_graph, native)
        native.removeObject(extra.Name)
        native.recompute()
        first = native.CadBody.Group[0]
        first.Placement = app.Placement(app.Vector(2, 2, -4), app.Rotation())
        native.recompute()
        rejects(to_graph, native)
        first.Placement = app.Placement(app.Vector(1, 2, -4), app.Rotation())
        native.recompute()
        native_model(native)
        first.setExpression(first.ExpressionEngine[0][0], None)
        native.recompute()
        rejects(to_graph, native)
        _confirm_geometry(native.CadBody.Shape, expected)
        assert editor_state(src)["plan"] == original
        app.setActiveDocument(src.Name)
        solid = src.Objects[0].Shape.copy()
        wire = Part.makeLine(app.Vector(3, 2, 1), app.Vector(6, 2, 1))
        src.Objects[0].Shape = Part.makeCompound([solid, wire])
        src.recompute()
        rejects(to_native, src)
        assert len(src.Objects[0].Shape.Edges) == len(solid.Edges) + 1
        src.Objects[0].Shape = solid
        src.Objects[0].Placement.Base.x += 2
        src.recompute()
        rejects(to_native, src)
        assert src.Objects[0].Placement.Base.x == 2
        report(True, "Native and graph conflict checks preserve source, extra solids, placement and detached expressions")
        separate = app.newDocument("Unmappable")
        many = dict(nodes=[
            dict(id="first", op="box", size=[8, 6, 4]),
            dict(id="second", op="box", size=[4, 6, 2], origin=[18, 0, 0]),
            dict(id="pair", op="union", left="first", right="second")], output="pair")
        _build(many).publish(separate)
        rejects(to_native, separate)
        assert len(separate.Objects[0].Shape.Solids) == 2 and editor_state(separate)["plan"] == many
        report(True, "Failed multi-solid conversion discards the scratch body and reactivates the original")
    finally:
        for name in list(app.listDocuments()):
            app.closeDocument(name)
