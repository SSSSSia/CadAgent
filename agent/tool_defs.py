"""
Tool definitions — JSON Schema for LLM tool calling.

定义 Agent 可用的工具列表，作为 OpenAI-compatible API 的 tools 参数传入。
"""
import json

from agent.view_tool import VIEW_ORIENTATIONS

GEOMETRY_EDIT_TOOLS = frozenset({"apply_features", "execute_code"})


def edit_description(name: str, arguments: str) -> str:
    """Use the same optional description in the live panel and replayed calls."""
    if name not in GEOMETRY_EDIT_TOOLS:
        return ""
    try:
        data = json.loads(arguments)
    except (TypeError, ValueError):
        return ""
    desc = data.get("description") if isinstance(data, dict) else None
    return desc if isinstance(desc, str) else ""


_XYZ = {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3}
_ID = {"type": "string", "minLength": 1}
_PARAMS = {"type": "object", "additionalProperties": {"type": "number"}, "maxProperties": 128}
_PARAMETER_VALUES = [
    {"type": "string", "pattern": r"^\$.+$"},
    # The shared numeric grammar is described once on _PLAN. Avoid repeating
    # the complete weighted-expression schema in every coordinate and angle.
    # compile_plan checks exact keys, finite coefficients and references.
    {"type": "object", "required": ["terms"]},
]
_ANGLE = {"anyOf": [{"type": "number"}, *_PARAMETER_VALUES]}
_SCALAR = {"anyOf": [{"type": "number"}, {"type": "string", "pattern": r"^[$@].+$"}, _PARAMETER_VALUES[1]]}
_VECTOR = {**_XYZ, "items": _SCALAR}
_SELECTOR = {
    "kind": {"type": "string", "enum": ["plane", "cylinder", "line", "circle"]},
    "direction": {"type": "string", "enum": ["X", "Y", "Z", "-X", "-Y", "-Z"]},
    "radius": _SCALAR,
}
_SOURCE = {
    "type": "object", "required": ["kind"], "additionalProperties": False,
    "properties": {
        **_SELECTOR, "kind": {"type": "string", "enum": [*_SELECTOR["kind"]["enum"], "bounds"]},
        "at": {"type": "array", "items": {"type": "string", "enum": ["min", "center", "max"]},
               "minItems": 3, "maxItems": 3, "description": "Only for bounds. Anchors in world XYZ order."},
        "position": _VECTOR, "distance": _SCALAR,
        "adjacent": {"type": "object", "properties": _SELECTOR,
                     "required": ["kind"], "additionalProperties": False},
    },
}
_REFERENCE = {**_SOURCE, "required": ["kind", "node"], "properties": {**_SOURCE["properties"], "node": _ID}}
_SIGNED_AXIS = {"type": "string", "enum": ["X", "Y", "Z", "-X", "-Y", "-Z"], "default": "Z"}
_PATTERN = {
    "input": {**_ID, "description": "One solid seed. Members must stay separate, without touching or overlapping."},
    "count": {
        "anyOf": [{"type": "integer", "minimum": 2, "maximum": 64}, *_PARAMETER_VALUES],
        "description": "Total members including the seed. Must resolve to an integer from 2 to 64.",
    },
}
_PROFILE = {
    "type": "array", "minItems": 3, "maxItems": 129,
    "items": {"type": "array", "minItems": 2, "maxItems": 2, "items": _SCALAR},
    "description": (
        "One simple polygon of 3 to 128 distinct local [u,v] vertices relative to origin. "
        "List vertices in boundary order. Closure is automatic. Only the final point may repeat the first."
    ),
}


def parameter_only(tool):
    """Do not advertise the complete graph grammar for a bounded patch."""
    fn = tool["function"]
    if fn["name"] != "apply_features":
        return tool
    params = fn["parameters"]
    properties = {k: params["properties"][k] for k in ("changes", "description")}
    return {**tool, "function": {
        **fn, "description": "Update named parameters of the active plan inside the user's bounds.",
        "parameters": {**params, "properties": properties, "required": ["changes"]},
    }}


def _node(ops, fields, required):
    return {
        "type": "object",
        "properties": {"id": _ID, "op": {"type": "string", "enum": ops}, **fields},
        "required": ["id", "op", *required],
        "additionalProperties": False,
    }


_PLAN = {
    "type": "object",
    "description": (
        "Complete single-output graph. Use identifiers for parameter names and unique node ids. "
        "All nodes must contribute to output. Lengths are in mm. Numeric fields accept a number, "
        "'$name', or a weighted sum of parameters plus optional offset, e.g. "
        '{"terms":{"width":-0.5},"offset":0}. Lengths also accept @node.center.X (min/max/center/size, '
        'X/Y/Z) directly or in terms. Set the world XYZ origin directly to the given '
        "anchor point (default [0,0,0] for primitives). Box min=minimum corner (default), base=bottom center, "
        "center=volume center. Cylinder base=start center (default), center=midpoint. "
        "Use a signed axis and positive height or give start and end plane centers directly. "
        "Use node ids for input, left, right and output. A pattern returns a compound for "
        "output or booleans. Every member used as a cutter must remove material."
    ),
    "properties": {
        "params": _PARAMS,
        "nodes": {
            "type": "array", "minItems": 1, "maxItems": 128,
            "items": {"anyOf": [
                _node(["box"], {"size": _VECTOR, "origin": _VECTOR,
                                "anchor": {"type": "string", "enum": ["min", "base", "center"]}}, ["size"]),
                _node(["cylinder"], {
                    "radius": _SCALAR, "height": _SCALAR, "origin": _VECTOR,
                    "anchor": {"type": "string", "enum": ["base", "center"]},
                    "axis": _SIGNED_AXIS,
                }, ["radius", "height"]),
                _node(["cylinder"], {"radius": _SCALAR, "start": _VECTOR, "end": _VECTOR},
                      ["radius", "start", "end"]),
                _node(["arc_sweep"], {"radius": _SCALAR, "start": _VECTOR, "via": _VECTOR, "end": _VECTOR},
                      ["radius", "start", "via", "end"]),
                _node(["add_arch"], {
                    "input": _ID, "side": {"type": "string", "enum": ["+X", "-X", "+Y", "-Y", "+Z", "-Z"]},
                    "axis": {"type": "string", "enum": ["X", "Y", "Z"]}, "radius": _SCALAR,
                    "span": _SCALAR, "gap": _SCALAR, "offset": _VECTOR,
                }, ["input", "side", "axis", "radius", "span", "gap"]),
                _node(["extrude"], {
                    "profile": _PROFILE,
                    "distance": {**_SCALAR, "description": (
                        "Signed nonzero length along the plane normal (XY +Z, XZ -Y, YZ +X)."
                    )},
                    "plane": {"type": "string", "enum": ["XY", "XZ", "YZ"], "default": "XY"},
                    "origin": {**_VECTOR, "default": [0, 0, 0]},
                }, ["profile", "distance"]),
                _node(["revolve"], {
                    "profile": _PROFILE,
                    "axis": {"type": "string", "enum": ["U", "V"],
                             "description": "Local in-plane axis through origin. Keep the profile on one side."},
                    "angle": {**_ANGLE, "default": 360,
                              "description": "Signed right-hand rotation in degrees. 0 < abs(angle) <= 360."},
                    "plane": {"type": "string", "enum": ["XY", "XZ", "YZ"], "default": "XY"},
                    "origin": {**_VECTOR, "default": [0, 0, 0]},
                }, ["profile", "axis"]),
                _node(["translate"], {"input": _ID, "offset": _VECTOR}, ["input", "offset"]),
                _node(["rotate"], {"input": _ID, "origin": _VECTOR, "axis": _SIGNED_AXIS, "angle": _ANGLE},
                      ["input", "angle"]),
                _node(["attach"], {"input": _ID, "reference": _REFERENCE,
                                   "anchor": {"anyOf": [_VECTOR, _SOURCE["properties"]["at"]]},
                                   "source": _SOURCE, "offset": _VECTOR,
                                   "align": {"type": "string", "enum": ["mate", "coaxial"]},
                                   "gap": _SCALAR}, ["input", "reference"]),
                _node(["linear_pattern"], {
                    **_PATTERN,
                    "step": {**_VECTOR, "description": "Nonzero XYZ displacement between successive members."},
                }, ["input", "count", "step"]),
                _node(["polar_pattern"], {
                    **_PATTERN,
                    "origin": {**_VECTOR, "description": "World XYZ point on the rotation axis."},
                    "axis": _SIGNED_AXIS,
                    "angle": {**_ANGLE, "default": 360, "description": (
                        "Signed total angle, 0 < abs(angle) <= 360 degrees. Rotate the seed rigidly "
                        "by the right-hand rule. Partial turns include both ends. A full turn omits "
                        "the duplicate endpoint."
                    )},
                }, ["input", "count", "origin"]),
                _node(["cut"], {"left": _ID, "right": _ID, "keep_clear": {"type": "boolean"}}, ["left", "right"]),
                _node(["union", "intersect"], {"left": _ID, "right": _ID}, ["left", "right"]),
            ]},
        },
        "output": _ID,
    },
    "required": ["nodes", "output"],
    "additionalProperties": False,
}


TOOL_DEFINITIONS = [
    {
        "type": "function",
        "function": {
            "name": "apply_features",
            "description": (
                "Preferred for supported geometry edits. Supply exactly one of plan or changes. "
                "Use changes only to update named parameters of a unique existing cqobj_ model "
                "with a CadAgentPlan. The result is displayed automatically."
            ),
            # Keep an object root for chat providers. Dispatch enforces the exclusive choice.
            "parameters": {
                "type": "object",
                "properties": {
                    "plan": _PLAN,
                    "changes": {**_PARAMS, "minProperties": 1},
                    "document": {"type": "string", "description": "Document Name, defaults to active."},
                    "description": {"type": "string"},
                },
                "required": [],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "execute_code",
            "description": (
                "Execute CadQuery-style Python for geometry beyond apply_features. "
                "The 'cq' module is pre-injected — use cq.Workplane chain API. "
                "Use cq_show(result, 'Label') to display shapes in the viewport. "
                "FreeCAD, Part, math, cq_show and check_geometry are already bound. "
                "Call the helpers directly without imports. For read-only validation use verify_geometry. "
                "Variables persist between calls — reuse them directly."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "code": {
                        "type": "string",
                        "description": (
                            "CadQuery-style Python code. "
                            "Use cq.Workplane chain API. "
                            "Use cq_show(result, 'Label') to display. "
                            "FreeCAD, Part, math also available."
                        )
                    },
                    "description": {
                        "type": "string",
                        "description": "Brief description of what this code does"
                    },
                    "document": {
                        "type": "string",
                        "description": "Optional target document name. Defaults to FreeCAD.ActiveDocument."
                    }
                },
                "required": ["code", "description"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "verify_geometry",
            "description": (
                "Read the actual FreeCAD document without Python or edits. Supply the user's "
                "expected values to compare, or omit them for measurements only. Units are mm "
                "and mm3. size and center use the world bounding box. holes must list all "
                "axis-aligned bores, each center is the world midpoint. A stepped bore counts "
                "once using its smallest diameter. Only supplied fields are compared."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "document": {"type": "string", "description": "Document Name, defaults to active."},
                    "object": {"type": "string", "description": "Internal Name, required if ambiguous."},
                    "size": _XYZ, "center": _XYZ,
                    "solid_count": {"type": "integer", "minimum": 1},
                    "volume": {"type": "number"},
                    "holes": {"type": "array", "items": {
                        "type": "object",
                        "properties": {
                            "center": _XYZ, "diameter": {"type": "number"},
                            "depth": {"type": "number"}, "through": {"type": "boolean"},
                            "axis": {"type": "string", "enum": ["X", "Y", "Z"]},
                        },
                        "additionalProperties": False,
                    }},
                },
                "required": [],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "undo_last",
            "description": (
                "Restore the previous document snapshot to undo a committed edit. "
                "Failed edits that were rolled back need no undo."
            ),
            "parameters": {
                "type": "object",
                "properties": {},
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "set_view",
            "description": (
                "Show or fit the existing model by adjusting only the active 3D camera. "
                "Use this for display requests. Geometry stays unchanged. "
                "No screenshot or vision model is involved."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "orientation": {
                        "type": "string",
                        "enum": list(VIEW_ORIENTATIONS),
                        "default": "current",
                        "description": "Choose a camera direction or keep the current one."
                    },
                    "fit": {
                        "type": "boolean",
                        "default": True,
                        "description": "Fit all visible geometry in the 3D view."
                    }
                },
                "required": [],
                "additionalProperties": False
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "capture_view",
            "description": (
                "Capture the current FreeCAD 3D viewport as a screenshot and "
                "analyze its appearance with a vision model. For dimensions, "
                "positions and through cuts use the measured geometry from "
                "verify_geometry. A screenshot cannot certify geometry."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "prompt": {
                        "type": "string",
                        "description": (
                            "What to ask about the visible features. Use geometry for measurements."
                        )
                    }
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "analyze_image",
            "description": (
                "Analyze a user-uploaded image (reference drawing, sketch, photo) "
                "using a vision AI model. Use this when the user provides an image "
                "to reference for modeling. Returns a detailed description of the "
                "image content."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "image_path": {
                        "type": "string",
                        "description": "Path to the image file to analyze."
                    },
                    "prompt": {
                        "type": "string",
                        "description": (
                            "What to ask the vision model about the image. "
                            "Examples: 'Describe the mechanical part dimensions.', "
                            "'What are the key features of this design?'"
                        )
                    }
                },
                "required": ["image_path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "export_step",
            "description": (
                "Export current FreeCAD document to STEP, IGES, STL, or OBJ file format. "
                "Use to save the final design for manufacturing or exchange with other CAD software. "
                "STEP is recommended for CAD exchange; STL/OBJ for 3D printing. "
                "A quality check runs before export — warnings are included in the result."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "filename": {
                        "type": "string",
                        "description": (
                            "Output file path. Extension should match format "
                            "(.step/.stp, .iges/.igs, .stl, .obj)."
                        )
                    },
                    "format": {
                        "type": "string",
                        "description": "Export format",
                        "enum": ["step", "iges", "stl", "obj"],
                    },
                    "document": {
                        "type": "string",
                        "description": "Optional target document name. Defaults to FreeCAD.ActiveDocument."
                    }
                },
                "required": ["filename"]
            }
        }
    },
]
