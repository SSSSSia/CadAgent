"""Collect kernel evidence separately from generated Python and its stdout."""

from __future__ import annotations

from copy import deepcopy
import json

from core.geometry_checks import GeometryMismatch, check_geometry

FIELDS = frozenset(("size", "center", "solid_count", "holes", "volume"))


class GeometryResult(str):
    """Ordinary tool message on the wire, trusted metadata inside the current turn.

    Never derive these fields from a description, generated stdout or a model reply.
    """

    def __new__(
        cls, text, *, edited=False, checked=(), failed=False, target="", attempted=(), mismatch=None,
        warnings=False,
    ):
        result = super().__new__(cls, text)
        result.edited = edited
        result.reviewed = False
        result.checked = tuple(checked)
        result.failed = failed
        result.target = target
        result.attempted = tuple(attempted)
        result.mismatch = mismatch
        result.warnings = warnings
        return result

    @classmethod
    def protected_rejection(cls, rows, restoration_failed):
        """Classify trusted comparison rows without parsing model output or translated strings."""
        issues = [r for r in rows if r["status"] != "pass"]
        if restoration_failed:
            code = "rollback_failed"
        elif any(r["status"] == "fail" and r["kind"] == "preserve" for r in issues):
            code = "protected_change"
        elif any(r["status"] == "fail" for r in issues):
            code = "protected_target_mismatch"
        elif any(r["kind"] == "unknown" for r in issues):
            code = "unresolved_requirement"
        elif any(r["kind"] == "preserve" for r in issues):
            code = "preservation_unknown"
        else:
            code = "measurement_unavailable"
        details = " | ".join(f"{r['kind']}: {r['measured']}" for r in issues)
        note = ("Rollback not confirmed. Inspect the document." if restoration_failed
                else "Edit rolled back. Use only previously accepted variables.")
        result = cls(f"FAIL: Protected change rejected. [{code}] {note}\n{details}")
        result.diagnostic = dict(code=code, operation="", path="output", node="")
        return result

    def covers(self, mismatch):
        """Changing a failed expectation or measuring a different object is not a retry."""
        target, key, value = mismatch
        if target and target != self.target:
            return False
        return any(key in spec and _value(key, spec[key]) == value for spec in self.checked)


def _value(key, value):
    if key == "holes":
        # Normalize tuple/list coordinates and ignore the order of bore specifications.
        return sorted((tuple(sorted((k, _value(k, v)) for k, v in bore.items())) for bore in value))
    return tuple(value) if key in ("size", "center") else value


def comparison_fields(specs):
    """An empty bore specification only checks count, never position or passage."""
    fields = set()
    for spec in specs:
        fields.update(FIELDS.intersection(spec))
        if isinstance(spec.get("holes"), list):
            for bore in spec["holes"]:
                if isinstance(bore, dict):
                    fields.update(
                        f"holes.{k}"
                        for k in bore
                        if k in {"axis", "diameter", "depth", "center", "through"}
                    )
    return fields


def _output(doc, name):
    if doc is None:
        raise ValueError("No document to measure.")
    if name:
        obj = doc.getObject(name)
        if obj is None:
            raise ValueError(f"No object named {name!r} in {doc.Name}. Use its internal Name.")
    else:
        # The intermediate pads and pockets of a PartDesign body are history,
        # not separate output solids. Keep other bodies and independent solids
        # in the candidate set, even when hidden.
        children = {child.Name for body in doc.Objects
                    if getattr(body, "TypeId", "") == "PartDesign::Body"
                    for child in body.Group}
        objects = [
            o
            for o in doc.Objects
            if o.Name not in children and getattr(o, "Shape", None) is not None
            and not o.Shape.isNull() and o.Shape.Solids
        ]
        if len(objects) != 1:
            names = ", ".join(o.Name for o in objects[:12])
            raise ValueError(f"Found {len(objects)} solid objects. Specify object by Name: {names}")
        obj = objects[0]
    if any(state in ("Invalid", "Touched") for state in getattr(obj, "State", ())):
        raise ValueError(f"{obj.Name} needs recompute or repair before verification.")
    shape = getattr(obj, "Shape", None)
    if shape is None or shape.isNull() or not shape.Solids or not shape.isValid():
        raise ValueError(f"{obj.Name} has no valid solid geometry.")
    # Parent App::Part placements are absent from the Shape's local placement.
    # Transform a private copy, never the document object.
    if hasattr(obj, "getGlobalPlacement"):
        parent = obj.getGlobalPlacement().multiply(obj.Placement.inverse())
        if not parent.isIdentity():
            shape = shape.copy()
            shape.Placement = parent.multiply(shape.Placement)
    return f"{doc.Name}.{obj.Name}", shape


def measure_design(target, specs):
    """Read just the host-selected output on the FreeCAD GUI thread."""
    import FreeCAD
    from core.design_checks import measure_requirements

    doc_name, _, obj_name = target.partition(".")
    doc = FreeCAD.listDocuments().get(doc_name)
    name, shape = _output(doc, obj_name)
    return name, measure_requirements(shape, specs)


def _measure(shape):
    from core.doc_analyzer import _extract_shape_info
    from core.geometry_analyzer import describe_shape_concise

    box = shape.optimalBoundingBox(False, False)
    lo = tuple(getattr(box, a + "Min") for a in "XYZ")
    hi = tuple(getattr(box, a + "Max") for a in "XYZ")
    size = tuple(b - a for a, b in zip(lo, hi))
    center = tuple((a + b) / 2 for a, b in zip(lo, hi))

    def xyz(values):
        return "(" + ", ".join(f"{v:.9g}" for v in values) + ")"

    return (
        f"FreeCAD BREP measurements (mm): min={xyz(lo)}, max={xyz(hi)}, "
        f"size={xyz(size)}, center={xyz(center)}, volume={shape.Volume:.9f} mm3\n"
        + describe_shape_concise(_extract_shape_info(shape))
    )


class GeometryChecks:
    """One execute_code call. Recheck submitted expectations on the final document.

    A Workplane can be a temporary, a stale variable or a different part. A
    successful check of that value alone cannot certify the displayed output.
    """

    def __init__(self):
        self.specs = []
        self.attempted = set()
        self.error = ""
        self.output = ""
        self.mismatch = None

    def _compare(self, shape, spec, target=""):
        try:
            return check_geometry(shape, **spec)
        except GeometryMismatch as exc:
            if self.mismatch is None:
                self.mismatch = (target, exc.field, _value(exc.field, exc.expected))
            raise ValueError(str(exc)) from exc

    def check(self, result, **kwargs):
        try:
            spec = {k: v for k, v in kwargs.items() if v is not None}
            self.attempted.update(comparison_fields([spec]))
            report = self._compare(result, kwargs)
            if spec:
                self.specs.append(deepcopy(spec))
            return report
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__
            raise

    def verify(self, doc):
        if self.error:
            raise ValueError(self.error)
        target, shape = _output(doc, self.output)
        reports = [self._compare(shape, s, target) for s in self.specs]
        status = (
            "Compared only the supplied constraints on " + target + "\n" + "\n".join(reports)
            if reports
            else f"Measured {target}. No target values were compared."
        )
        return GeometryResult("OK: " + status + "\n" + _measure(shape), checked=self.specs, target=target)


def verify_geometry(args_json, resolve_doc):
    """Read-only tool. Only literal constraints enter the comparison."""
    checks = GeometryChecks()
    try:
        args = json.loads(args_json)
        if not isinstance(args, dict) or args.keys() - FIELDS - {"object", "document"}:
            raise ValueError("Use document, object, size, center, volume, solid_count and holes only.")
        name = args.pop("document", "")
        checks.output = args.pop("object", "")
        if not isinstance(name, str) or not isinstance(checks.output, str):
            raise ValueError("document and object must be internal names.")
        if any(v is None for v in args.values()):
            raise ValueError("Omit unspecified constraints. Null is not a measurement.")
        if args:
            checks.specs.append(args)
        return checks.verify(resolve_doc(name))
    except Exception as exc:
        return GeometryResult(
            f"ERROR: Geometry unverified. {exc}",
            failed=True,
            attempted=comparison_fields(checks.specs),
            mismatch=checks.mismatch,
        )
