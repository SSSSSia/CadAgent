"""Live design identity and explicit transitions between accepted revisions."""
from __future__ import annotations

import json
import math
import re

from core.bore_edit import single_bore_edit
from core.design_requirements import DesignRequirements, active_instruction, supported_requirement


def current_shape(target):
    import FreeCAD
    from agent.verification import _output

    doc = FreeCAD.ActiveDocument
    doc_name, _, name = target.partition(".")
    if not doc or (doc_name and doc_name != doc.Name):
        raise ValueError("Target document is not active.")
    return doc, *_output(doc, name)


def capture_design(target: str) -> dict:
    """Resolve the current document only. Never inherit by object name alone."""
    from core.design_preservation import snapshot_shape

    doc, label, shape = current_shape(target)
    obj = doc.getObject(label.partition(".")[2])
    snapshot = snapshot_shape(shape)
    # Supplement dimensions with mass properties and topology. Renderer
    # tessellation changes the serialized BREP, even after shape.cleaned().
    # Part boolean results may be Compounds, which do not expose these
    # mass properties. Sort per-solid data independently of OCC enumeration.
    mass = sorted((s.Volume, *s.CenterOfMass, *s.MatrixOfInertia.A) for s in shape.Solids)
    snapshot["signature"] = [
        len(shape.Faces), len(shape.Edges), len(shape.Vertexes), shape.Area,
        *(v for properties in mass for v in properties),
    ]
    # Normalize tuple/list representation at the persistence boundary.
    return {
        "target": label, "identity": f"{doc.Uid}:{obj.ID}",
        "snapshot": json.loads(json.dumps(snapshot, allow_nan=False)),
    }


def same_output(previous, current):
    if not previous or not current or not previous.get("identity") or previous["identity"] != current["identity"]:
        return False
    a, b = dict(previous["snapshot"]), dict(current["snapshot"])
    old, new = a.pop("signature", []), b.pop("signature", [])
    return a == b and len(old) == len(new) and all(
        math.isclose(x, y, rel_tol=1e-12, abs_tol=1e-7) for x, y in zip(old, new)
    )


def previous_constraints(state):
    """Treat disk values as untrusted data, including the specification type."""
    items = state["constraints"]
    if not isinstance(items, list) or len(items) > 128:
        raise ValueError("Invalid saved targets")
    rows = []
    for row in items:
        source = row["source"]
        data = {k: v for k, v in row.items() if k != "source"}
        if not isinstance(source, str) or not source or not supported_requirement(data):
            raise ValueError("Invalid saved constraint")
        rows.append(dict(row, inherited=True))
    return rows


def bare(row):
    return {k: v for k, v in row.items() if k not in ("source", "inherited")}


_ADD = re.compile(r"新增|增加|再加|添加|另[加开]|再[打开钻]|开孔|钻孔|打孔|\b(?:add|another|additional|drill)\b", re.I)
_REMOVE = re.compile(
    r"^(?:请|帮我|只|仅|仅需|只需|把|将|please\s+|only\s+|\s)*(?:删除|去掉|移除|填平|remove\s+|delete\s+)"
    r"(?P<reference>[^，。；,;!]+?)(?:[，。；,;!]\s*(?:其他(?:保持)?不变|其余(?:保持)?不变|"
    r"其他保持原样|keep (?:everything|all) else unchanged)?[。.]?)?$", re.I,
)


def remove_targets(text, old):
    """Resolve explicit removal only against a uniquely identifiable saved feature.

    The original specification is a selector for the *old* shape, never a
    new requirement for the result. Reject unsupported or ambiguous selectors.
    """
    match = _REMOVE.fullmatch(text.strip())
    if not match:
        return None
    ref = match["reference"].strip().removeprefix("the ").strip()
    candidates = [r for r in old if r["kind"] == "bore_group"]
    selected = [r for r in candidates if r["source"].casefold() == ref.casefold()]
    if not selected and re.fullmatch(
            r"(?:中心|居中|正中)(?:贯穿|通|盲)?孔|(?:central|centered|centred) "
            r"(?:(?:through|blind)[ -])?(?:bore|hole)", ref, re.I):
        selected = [r for r in candidates if r.get("centered") and r.get("count", 1) == 1
                    and "pcd" not in r and "uniform" not in r]
        if re.search(r"通孔|贯穿|through", ref, re.I):
            selected = [s for s in selected if s.get("through") is True]
        if re.search(r"盲孔|blind", ref, re.I):
            selected = [s for s in selected if s.get("through") is False]
    if len(selected) != 1:
        return None
    return [s for s in old if s not in selected], bare(selected[0])


def adding_features(text):
    return bool(_ADD.search(active_instruction(text)))


def merge_targets(old, new, text):
    """Replace scalar slots. Do not guess between indistinguishable bore groups."""
    changed = {(s["kind"], s.get("axis")) for s in new
               if "value" in s or s["kind"] in ("end_centers", "face_span", "material")}
    retained = [s for s in old if (s["kind"], s.get("axis")) not in changed]
    if not adding_features(text):
        from core.section_requirements import retain_sections
        retained = retain_sections(retained, new, text)
        if retained is None:
            return DesignRequirements(json.dumps([*old, {"kind": "unknown", "source": text}]))
    for item in new:
        if item["kind"] != "bore_group" or adding_features(text):
            continue
        groups = [s for s in retained if s["kind"] == "bore_group"]
        if "through" in item and single_bore_edit(text):
            # Unrelated groups may be the only ones with saved requirements.
            groups = [s for s in groups if s.get("through", item["through"]) is item["through"]]
        if not groups:
            continue
        matches = groups
        # Only identifiers that distinguish an existing group may narrow
        # the match. The new diameter is not evidence of its old diameter.
        for key in ("positions", "centered", "center", "axis", "pcd", "count", "through"):
            if key not in item or len(matches) == 1:
                continue
            narrowed = [s for s in matches if s.get(key) == item[key]]
            if narrowed:
                matches = narrowed
        if len(matches) != 1:
            return DesignRequirements(json.dumps([*old, {"kind": "unknown", "source": text}]))
        match = matches[0]
        retained.remove(match)
        for key, value in bare(match).items():
            item.setdefault(key, value)
        if not supported_requirement(bare(item)):
            return DesignRequirements(json.dumps([*old, {"kind": "unknown", "source": text}]))
    return DesignRequirements(json.dumps(retained + new, ensure_ascii=False))


def to_state(revision, rows, observed):
    return {
        **observed, "revision": revision,
        "constraints": [{k: v for k, v in row.items() if k != "inherited"} for row in rows],
    }
