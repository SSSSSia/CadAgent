"""Replay a bounded modelling language for benchmarks, without running Python.

The caller owns the time/memory limit on the isolated kernel process. Variables
are a fresh dict or the candidate state returned by an earlier successful turn.
No document is opened or updated. Display and validation are terminal statements.
"""

from __future__ import annotations

import ast
import math
import operator
import warnings


class Unsupported(ValueError):
    """The response cannot be interpreted in the benchmark language."""


_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv, ast.Pow: operator.pow}
_METHODS = {
    "box": "L W H centered?", "cylinder": "height radius centered?",
    "circle": "radius", "rect": "L W centered?", "extrude": "height both?",
    "moveTo": "x y", "workplane": "offset? origin?", "translate": "vec",
    "rotate": "center axis angle_degrees", "hole": "diameter depth?",
    "polarArray": "radius startAngle angle count fill? rotate?",
    "rarray": "xSpacing ySpacing xCount yCount center?",
    "cut": "other", "union": "other", "intersect": "other", "cutThruAll": "",
    "val": "", "solid": "",
}
_RESERVED = {"cq", "Part", "FreeCAD", "math", "Workplane", "cq_show", "check_geometry"}
_HOLE_KEYS = {"center", "diameter", "depth", "through", "axis"}
_MAX_POINTS = 16


def _require(condition):
    if not condition:
        raise Unsupported("Outside benchmark subset")


def _number(x):
    _require(type(x) in (int, float) and abs(x) <= 10_000_000 and math.isfinite(x))
    return x


def _bind(signature, args, kwargs):
    fields = signature.split()
    names = [f.rstrip("?") for f in fields]
    _require(len(args) <= len(names) and kwargs.keys() <= set(names[len(args):]))
    values = dict(zip(names, args))
    values.update(kwargs)
    _require(all(f.endswith("?") or f in values for f in fields))
    return values


def _point(value, sizes=(3,)):
    _require(type(value) in (tuple, list) and len(value) in sizes)
    for coordinate in value:
        _number(coordinate)


class _Replay:
    def __init__(self, variables):
        import FreeCAD
        import Part
        from agent.cq import Workplane

        self.part, self.vector, self.wp = Part, FreeCAD.Vector, Workplane
        self.env = {}
        self.shown = None
        self.budget = 80
        self.items = 2048
        _require(type(variables) is dict and len(variables) <= 64)
        for key, value in variables.items():
            self.store(key, value)

    def geometry(self, obj):
        return type(obj) is self.wp or issubclass(type(obj), self.part.Shape)

    def store(self, name, value):
        _require(type(name) is str and name.isidentifier() and len(name) <= 64)
        _require(not name.startswith("_") and name not in _RESERVED)
        self.validate_value(value)
        self.env[name] = value
        _require(len(self.env) <= 64)

    def validate_value(self, value, depth=0):
        """Bound expanded values too, including lists sharing earlier lists."""
        self.items -= 1
        _require(self.items >= 0 and depth <= 4)
        if type(value) in (list, tuple, dict):
            _require(len(value) <= _MAX_POINTS)
            if type(value) is dict:
                _require(value.keys() <= _HOLE_KEYS)
                value = value.values()
            for item in value:
                self.validate_value(item, depth + 1)
        elif type(value) in (int, float):
            _number(value)
        elif type(value) is str:
            _require(len(value) <= 80)
        elif value is not None and type(value) not in (bool, self.vector):
            _require(self.geometry(value))

    def spend(self, amount):
        self.budget -= amount
        _require(self.budget >= 0)

    def expr(self, node):
        if isinstance(node, ast.Name):
            _require(node.id in self.env)
            return self.env[node.id]
        if isinstance(node, ast.Constant):
            value = node.value
            if value is None or type(value) is bool:
                return value
            if type(value) is str:
                _require(len(value) <= 80)
                return value
            return _number(value)
        if isinstance(node, (ast.Tuple, ast.List)):
            _require(len(node.elts) <= _MAX_POINTS)
            values = [self.expr(item) for item in node.elts]
            return tuple(values) if isinstance(node, ast.Tuple) else values
        if isinstance(node, ast.Dict):
            # Only the data format accepted by check_geometry(holes=...) exists.
            keys = [k.value for k in node.keys if isinstance(k, ast.Constant) and type(k.value) is str]
            _require(len(set(keys)) == len(node.keys) and set(keys) <= _HOLE_KEYS)
            return {k: self.expr(v) for k, v in zip(keys, node.values)}
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            n = _number(self.expr(node.operand))
            return -n if isinstance(node.op, ast.USub) else n
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            a, b = _number(self.expr(node.left)), _number(self.expr(node.right))
            if isinstance(node.op, ast.Pow):
                _require(type(b) is int and -4 <= b <= 4)
            return _number(_OPS[type(node.op)](a, b))
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            _require(node.value.id == "math" and node.attr == "pi")
            return math.pi
        if isinstance(node, ast.Call):
            return self.call(node)
        raise Unsupported("Unsupported expression")

    def call(self, node, statement=False):
        self.spend(1)
        fn = node.func
        _require(len(node.args) + len(node.keywords) <= 8)
        names = [kw.arg for kw in node.keywords]
        _require(None not in names and len(set(names)) == len(names))
        args = [self.expr(arg) for arg in node.args]
        kwargs = {kw.arg: self.expr(kw.value) for kw in node.keywords}
        if isinstance(fn, ast.Name) and fn.id in ("cq_show", "check_geometry"):
            _require(statement)
            if fn.id == "cq_show":
                values = _bind("result label?", args, kwargs)
                _require(self.shown is None and type(values.get("label", "")) is str)
                _require(self.geometry(values["result"]))
                self.shown = values["result"]
            else:
                from core.geometry_checks import check_geometry

                _require(len(args) == 1 and self.geometry(args[0]))
                _require(kwargs.keys() <= {"size", "center", "solid_count", "volume", "holes"})
                for value in kwargs.values():
                    self.validate_value(value)
                check_geometry(args[0], **kwargs)
            return
        _require(isinstance(fn, ast.Attribute) or isinstance(fn, ast.Name) and fn.id == "Workplane")
        if isinstance(fn, ast.Name):
            owner, name = "cq", "Workplane"
        else:
            owner, name = fn.value.id if isinstance(fn.value, ast.Name) else "", fn.attr
        if owner == "FreeCAD" and name == "Vector":
            _require(not kwargs)
            _point(args)
            return self.vector(*args)
        if owner == "Part" and name in ("makeBox", "makeCylinder"):
            dimensions = 3 if name == "makeBox" else 2
            _require(not kwargs and dimensions <= len(args) <= dimensions + 2)
            _require(all(_number(v) > 0 for v in args[:dimensions]))
            _require(all(type(v) is self.vector for v in args[dimensions:]))
            factory = self.part.makeBox if name == "makeBox" else self.part.makeCylinder
            return factory(*args)
        if owner == "cq" and name == "Workplane":
            options = _bind("plane? origin?", args, kwargs)
            plane = options.get("plane", "XY")
            _require(type(plane) is str and plane.upper() in ("XY", "XZ", "YZ"))
            _point(options.get("origin", (0, 0, 0)))
            return self.wp(**options)
        _require(isinstance(fn, ast.Attribute) and name in _METHODS.keys() | {"fuse", "common"})
        obj = self.expr(fn.value)
        _require(self.geometry(obj))
        if type(obj) is not self.wp:
            _require(name in ("cut", "fuse", "common") and not kwargs and len(args) == 1)
            _require(issubclass(type(args[0]), self.part.Shape))
            self.spend(4)
            result = getattr(self.part.Shape, name)(obj, args[0])
        else:
            _require(name in _METHODS)
            values = _bind(_METHODS[name], args, kwargs)
            self.validate_method(obj, name, values)
            result = getattr(self.wp, name)(obj, **values)
        shape = result.val() if type(result) is self.wp and result._shapes else result
        if type(shape) is not self.wp:
            _require(self.geometry(shape) and len(shape.Faces) <= 128 and len(shape.Edges) <= 384)
        return result

    def validate_method(self, obj, name, values):
        points = max(1, len(obj._locations))
        _require(points <= _MAX_POINTS and len(obj._pending) <= _MAX_POINTS)
        for key, value in values.items():
            if key == "other":
                _require(self.geometry(value))
                self.spend(4)
            elif key == "origin":
                _point(value, (2, 3))
            elif key in ("vec", "axis") or key == "center" and name == "rotate":
                _point(value)
            elif key in ("center", "centered") and type(value) is tuple:
                axes = 2 if name in ("rect", "rarray") else 3
                _require(len(value) == axes and all(type(x) is bool for x in value))
            elif key in ("center", "centered", "both", "fill", "rotate"):
                _require(type(value) is bool)
            elif key in ("count", "xCount", "yCount"):
                _require(type(value) is int and 1 <= value <= _MAX_POINTS)
            elif key != "depth" or value is not None:
                _number(value)
        if name in ("rarray", "polarArray"):
            count = values.get("count", 1) * values.get("xCount", 1) * values.get("yCount", 1)
            _require(count <= _MAX_POINTS)
            self.spend(count)
        elif name in ("rect", "circle"):
            _require(len(obj._pending) + points <= _MAX_POINTS)
        elif name == "hole":
            self.spend(2 * points)
        elif name in ("extrude", "cutThruAll"):
            self.spend(2 * len(obj._pending))

    def run(self, tree):
        for node in tree.body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1:
                target = node.targets[0]
                value = self.expr(node.value)
                if isinstance(target, ast.Name):
                    self.store(target.id, value)
                elif isinstance(target, (ast.Tuple, ast.List)):
                    _require(type(value) in (tuple, list) and len(target.elts) == len(value))
                    for key, item in zip(target.elts, value):
                        _require(isinstance(key, ast.Name))
                        self.store(key.id, item)
                else:
                    raise Unsupported("Unsupported assignment")
            elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
                self.call(node.value, statement=True)
            else:
                raise Unsupported("Unsupported statement")
        return self.shown, self.env


def replay(code: str, variables: dict) -> tuple[object | None, dict]:
    """Return the single displayed result and candidate state. Never dispatch tools."""
    _require(type(code) is str and len(code) <= 8192)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(code)
        _require(len(tree.body) <= 64 and sum(1 for _ in ast.walk(tree)) <= 600)
        return _Replay(variables).run(tree)
    except Unsupported:
        raise
    except Exception:
        # Parser and kernel exceptions may contain the original model output.
        pass
    raise Unsupported("Invalid syntax, arguments or geometry")
