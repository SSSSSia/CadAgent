"""Reversible native copies of supported single-body CadAgent plans in FreeCAD.

The original document is never the write target. Only input values are
read back. Rebuilding the original graph independently, including every
intermediate boolean, is mandatory before accepting a conversion.
"""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
import hashlib
import json
import math

from agent.feature_model import _build, _confirm_geometry, editor_state
from agent.verification import _output
from core.coordinates import AXES, PLANE_ROTATE
from core.feature_plan import FeatureError, compile_plan, decode
from core.native_plan import native_steps, parameter_names, scalar

_RECORD = "CadAgentNativePlan"
_SIGNATURE = "CadAgentStructure"


def _refuse(message):
    raise FeatureError("native_conflict", message, "document")


@contextmanager
def _destination(source, name):
    import FreeCAD as app

    if app.ActiveDocument is not source or isinstance(app.getActiveTransaction(), tuple):
        _refuse("Finish the current edit and activate the source document first.")
    dest = app.newDocument(name)
    try:
        yield dest
    except BaseException:
        # Close only the scratch document created by this call.
        if app.listDocuments().get(dest.Name) is dest:
            app.closeDocument(dest.Name)
        if app.listDocuments().get(source.Name) is source:
            app.setActiveDocument(source.Name)
        raise


def _variables(doc, plan):
    props = parameter_names(plan)
    if props:
        variables = doc.addObject("App::VarSet", "CadInputs")
        variables.Label = "CadAgent · Parameters"
        for key, prop in props.items():
            variables.addProperty("App::PropertyFloat", prop, "Parameters", key)
            setattr(variables, prop, plan["params"][key])
    return props


def _rotation(step):
    import FreeCAD as app

    node = step.numeric
    if node["op"] == "cylinder":
        direction = node.get("direction") or AXES[node["axis"]]
        rotation = app.Rotation(app.Vector(0, 0, 1), app.Vector(*direction))
    else:
        data = PLANE_ROTATE[node.get("plane", "XY")]
        rotation = app.Rotation(app.Vector(*data[0]), data[1]) if data else app.Rotation()
    for axis, angle in step.rotations:
        rotation = app.Rotation(app.Vector(*AXES[axis]), angle).multiply(rotation)
    return rotation


def _placement(step, params):
    from FreeCAD import Placement, Vector
    return Placement(Vector(*(c.value(params) for c in step.center)), _rotation(step))


def _sketch(sketch, step, params, props):
    import Part
    from FreeCAD import Vector
    from Sketcher import Constraint

    src, node = step.source, step.numeric
    geometry, constraints, lengths = [], [], {}

    def dimension(name, raw, *args):
        lengths[name] = (len(constraints), scalar(raw))
        constraints.append(Constraint(*args, scalar(raw).value(params)))

    if node["op"] == "cylinder":
        geometry.append(Part.Circle(Vector(), Vector(0, 0, 1), node["radius"]))
        constraints.append(Constraint("Coincident", 0, 3, -1, 1))
        dimension("Radial", src["radius"], "Radius", 0)
    else:
        rectangular = node["op"] == "box"
        if rectangular:
            width, depth = node["size"][:2]
            centered = src.get("anchor", "min") != "min"
            x, y = (-width/2, -depth/2) if centered else (0, 0)
            points = [(x, y), (x+width, y), (x+width, y+depth), (x, y+depth)]
        else:
            points = node["profile"]
        for i, (u, v) in enumerate(points):
            j = (i+1) % len(points)
            geometry.append(Part.LineSegment(Vector(u, v, 0), Vector(*points[j], 0)))
            constraints.append(Constraint("Coincident", i, 2, j, 1))
            if rectangular:
                constraints.append(Constraint("Vertical" if i % 2 else "Horizontal", i))
            else:
                dimension(f"VertexU{i}", src["profile"][i][0], "DistanceX", i, 1)
                dimension(f"VertexV{i}", src["profile"][i][1], "DistanceY", i, 1)
        if rectangular:
            constraints.append(Constraint("Symmetric", 0, 1, 2, 1, -1, 1) if centered else
                               Constraint("Coincident", 0, 1, -1, 1))
            dimension("WidthX", src["size"][0], "Distance", 0)
            dimension("WidthY", src["size"][1], "Distance", 1)

    sketch.Placement = _placement(step, params)
    for axis, c in zip("xyz", step.center):
        if expression := c.expression(props, "mm"):
            sketch.setExpression("Placement.Base." + axis, expression)
    sketch.addGeometry(geometry, False)
    sketch.addConstraint(constraints)
    for label, (index, dim) in lengths.items():
        sketch.renameConstraint(index, label)
        if expression := dim.expression(props, "mm"):
            sketch.setExpression(f"Constraints[{index}]", expression)
    if sketch.solve() or not sketch.FullyConstrained:
        _refuse(f"The native sketch for {src['id']} is not fully constrained.")


def _feature(feature, sketch, step, params, props):
    src = step.source
    dim, sign = step.dimension()
    feature.Profile = sketch
    if src["op"] == "revolve":
        feature.ReferenceAxis = (sketch, ["H_Axis" if src["axis"] == "U" else "V_Axis"])
        feature.Reversed = sign < 0
        key, unit = "Angle", "deg"
    else:
        if src.get("anchor") == "center":
            feature.SideType = "Symmetric"
        # Pockets grow in the negative sketch normal by default.
        feature.Reversed = (sign < 0) != step.subtract
        key, unit = "Length", "mm"
    setattr(feature, key, dim.value(params))
    if expression := dim.expression(props, unit):
        feature.setExpression(key, expression)


def _check_state(obj):
    if any(s in obj.State for s in ("Invalid", "Touched", "Error")):
        _refuse(f"Resolve the native document error at {obj.Name} first.")


def _pairs(body, steps):
    objects = list(body.Group)
    if len(objects) != 2*len(steps) or not objects or body.Tip != objects[-1]:
        _refuse("Native feature list or tip changed.")
    for i, step in enumerate(steps):
        sketch, feature = objects[2*i:2*i+2]
        if (sketch.TypeId != "Sketcher::SketchObject" or feature.TypeId != "PartDesign::" + step.kind
                or not feature.Profile or feature.Profile[0] != sketch or feature.Profile[1]
                or feature.Suppressed or i and feature.BaseFeature != objects[2*i-1]):
            _refuse("A native feature, operation or profile link changed.")
        yield step, sketch, feature


def _signature(body, plan, steps):
    """Bind expressions, profile structure and driving modes, not editable datums."""
    props = parameter_names(plan)
    data = [getattr(body, _RECORD), body.ExpressionEngine]
    if props:
        variables = body.Document.getObject("CadInputs")
        if not variables or variables.TypeId != "App::VarSet" or variables.ExpressionEngine:
            _refuse("Missing variable set or indirect input values.")
        if any(name not in variables.PropertiesList or variables.getTypeIdOfProperty(name) != "App::PropertyFloat"
               for name in props.values()):
            _refuse("Native variable names or property types changed.")
    for step, sketch, feature in _pairs(body, steps):
        dims = [(c.Type, c.Name, c.First, c.FirstPos, c.Second, c.SecondPos,
                 c.Third, c.ThirdPos, c.Driving, c.IsActive) for c in sketch.Constraints]
        mode = ([feature.ReferenceAxis[0].Name, feature.ReferenceAxis[1], feature.Midplane]
                if step.kind in ("Groove", "Revolution") else
                [feature.SideType, feature.UseCustomVector, feature.TaperAngle.Value, feature.Offset.Value])
        data.append([sketch.Name, feature.Name, feature.TypeId, feature.Type, feature.Reversed, mode,
                     [(g.TypeId, sketch.getConstruction(i)) for i, g in enumerate(sketch.Geometry)],
                     dims, sorted(sketch.ExpressionEngine), sorted(feature.ExpressionEngine)])
    return hashlib.sha256(json.dumps(data, allow_nan=False, separators=(",", ":")).encode()).hexdigest()


def _validate(body, plan, model):
    steps = native_steps(plan)
    _check_state(body)
    try:
        target, _ = _output(body.Document, "")
    except ValueError as error:
        _refuse(str(error))
    if target != f"{body.Document.Name}.{body.Name}":
        _refuse("An independent solid would be omitted from the converted design.")
    if not body.getGlobalPlacement().isIdentity():
        _refuse("Native body placement changed. Keep the native document as a separate design.")
    for step, sketch, feature in _pairs(body, steps):
        _check_state(sketch)
        _check_state(feature)
        pose = _placement(step, plan.get("params", {}))
        if (not sketch.FullyConstrained or (pose.Base - sketch.Placement.Base).Length > 1e-6
                or not pose.Rotation.isSame(sketch.Placement.Rotation, 1e-8)):
            _refuse(f"Untracked sketch placement or missing constraints at {sketch.Name}.")
        shape = feature.Shape
        if shape.isNull() or not shape.isValid() or len(shape.Solids) != 1:
            _refuse(f"{feature.Name} must produce a single valid solid.")
        if step.result:
            _confirm_geometry(shape, model.shapes[step.result])
    _confirm_geometry(body.Shape, model.shape)


def native_body(doc):
    """Identify our native output without depending on translated labels."""
    if not doc:
        return None
    bodies = [obj for obj in doc.Objects if obj.TypeId == "PartDesign::Body" and _RECORD in obj.PropertiesList]
    if len(bodies) > 1:
        _refuse("Select a document with one native CadAgent model.")
    return bodies[0] if bodies else None


def to_native(doc):
    """Create an independent native document from the active structured output."""
    # Register FreeCAD's built-in object types also in the headless interpreter.
    import PartDesign  # noqa: F401
    import Sketcher  # noqa: F401

    state = editor_state(doc)
    if not state:
        _refuse("An active CadAgent feature graph is required.")
    plan = state["plan"]
    steps = native_steps(plan)
    model = _build(plan)
    target, shape = _output(doc, "")
    if target != state["target"]:
        _refuse("Expected the feature graph to be the single output solid.")
    _confirm_geometry(shape, model.shape)
    with _destination(doc, "CadAgentNative") as dest:
        props = _variables(dest, plan)
        params = plan.get("params", {})
        body = dest.addObject("PartDesign::Body", "CadBody")
        last = None
        for i, step in enumerate(steps, 1):
            sketch = body.newObject("Sketcher::SketchObject", f"Cad{i}Sketch")
            sketch.Label = f"{i} · {step.source['id']} · Sketch"
            _sketch(sketch, step, params, props)
            feature = body.newObject("PartDesign::" + step.kind, f"Cad{i}{step.kind}")
            feature.Label = f"{i} · {step.source['id']} · {step.kind}"
            _feature(feature, sketch, step, params, props)
            dest.recompute()
            _check_state(feature)
            sketch.Visibility = False
            if last is not None:
                last.Visibility = False
            last = feature
        body.Visibility = last.Visibility = True
        for prop in (_RECORD, _SIGNATURE):
            body.addProperty("App::PropertyString", prop, "CadAgent")
            body.setEditorMode(prop, 1)
        setattr(body, _RECORD, model.record)
        setattr(body, _SIGNATURE, _signature(body, plan, steps))
        dest.recompute()
        _validate(body, plan, model)
    return dest


def _read_dimensions(body, original, steps):
    """Reconstruct named parameters and unbound numeric sketch/feature datums."""
    plan = deepcopy(original)
    variables = body.Document.getObject("CadInputs")
    for key, prop in parameter_names(original).items():
        plan["params"][key] = float(getattr(variables, prop))
    by_id = {n["id"]: n for n in plan["nodes"]}
    seen = {}

    for step, sketch, feature in _pairs(body, steps):
        src = step.source
        updated = by_id[src["id"]]
        dims = {c.Name: c.Value for c in sketch.Constraints if c.Name}

        def write(path, value):
            before, after = src, updated
            for key in path[:-1]:
                before, after = before[key], after[key]
            key = path[-1]
            source = before.get(key, 360) if isinstance(before, dict) else before[key]
            if type(source) not in (int, float):
                return  # Formula. Reconstructed via the variable set and checked below.
            previous = seen.setdefault((src["id"], path), value)
            if not math.isclose(previous, value, abs_tol=1e-8, rel_tol=0):
                _refuse("Copies no longer agree on a shared dimension.")
            if not math.isclose(value, source, abs_tol=1e-9, rel_tol=0):
                after[key] = value

        op = src["op"]
        if op == "box":
            write(("size", 0), dims["WidthX"])
            write(("size", 1), dims["WidthY"])
            write(("size", 2), feature.Length.Value)
        elif op == "cylinder":
            write(("radius",), dims["Radial"])
            if "start" in src:
                if all(type(x) in (int, float) for x in src["start"] + src["end"]):
                    for i, d in enumerate(step.numeric["direction"]):
                        write(("end", i), src["start"][i] + d*feature.Length.Value)
            else:
                write(("height",), feature.Length.Value)
        else:
            n = len(step.numeric["profile"])
            for i in range(len(src["profile"])):
                for j, axis in enumerate("UV"):
                    write(("profile", i, j), dims[f"Vertex{axis}{i % n}"])
            _, sign = step.dimension()
            if op == "extrude":
                write(("distance",), sign*feature.Length.Value)
            else:
                write(("angle",), sign*feature.Angle.Value)
    compile_plan(plan)
    return plan


def native_model(doc):
    """Check an edited document without overwriting it or trusting its stored shape."""
    body = native_body(doc)
    if not body:
        _refuse("An active CadAgent native copy is required.")
    original = decode(getattr(body, _RECORD))
    steps = native_steps(original)
    if _signature(body, original, steps) != getattr(body, _SIGNATURE, ""):
        _refuse("Graph, constraints or expressions changed outside the reversible mapping.")
    plan = _read_dimensions(body, original, steps)
    model = _build(plan)
    _validate(body, plan, model)
    return model


def to_graph(doc):
    """Export an edited, validated native model to a new, editable v1 graph."""
    model = native_model(doc)
    with _destination(doc, "CadAgentGraph") as dest:
        obj = model.publish(dest)
        _confirm_geometry(_output(dest, obj.Name)[1], model.shape)
    return dest
