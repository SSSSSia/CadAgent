"""Compare independently measured features before and after a scoped edit.

The snapshot contains only plain JSON data. No live document objects, generated
code or model-supplied measurements survive the document edit.
"""

from __future__ import annotations

import math

from core.design_checks import (
    _AXES,
    _Measurements,
    _assign_distinct,
    _axis,
    _close,
    _fmt,
    _groups,
    _layout,
    _position_candidates,
)
from core.geometry_analyzer import HoleInfo


def snapshot_shape(shape) -> dict:
    """Read a world-space Shape. Store axial steps from low to high coordinate."""
    m = _Measurements(shape)

    # An OCC save/reload can change the last bits of otherwise identical
    # properties. Keep the snapshot stable well below the comparison tolerance.
    def lengths(values):
        return [round(v, 10) for v in values]

    snapshot = {
        "bounds": dict(zip(_AXES, map(lengths, m.bounds))),
        "solid_count": len(shape.Solids),
        "volume": round(float(shape.Volume), 6),
        "holes": [],
        "outer": [],
        "full_cylinder_axis": None,
        "unsupported": [],
    }
    try:
        snapshot["outer"] = [{"axis": axis, "diameter": d} for axis, d in sorted(m.outer_cylinders)]
        outer = [f for f in m.cylinders if f.cylinder_side == "outer"]
        if len(outer) == len(snapshot["outer"]) == 1:
            axis = snapshot["outer"][0]["axis"]
            lo, hi = snapshot["bounds"][axis]
            # A short flange on a stepped shaft does not certify the whole
            # envelope. Require a complete lateral face over the full span.
            if _close(outer[0].area, math.tau * outer[0].radius * (hi - lo)):
                snapshot["full_cylinder_axis"] = axis
        snapshot["holes"] = [
            {
                "axis": _axis(h.axis),
                "center": lengths(h.center),
                "radius": round(h.radius, 10),
                "depth": round(h.depth, 10),
                "through": h.through,
                "steps": list(map(lengths, h.steps)),
            }
            for h in m.holes
        ]
        snapshot["holes"].sort(key=lambda h: (h["axis"], h["center"], h["radius"], h["depth"]))
        if m.bore_uncertainty:
            snapshot["unsupported"].append(m.bore_uncertainty)
        if any(h.through is None for h in m.holes):
            snapshot["unsupported"].append("部分孔的贯穿状态未知")
    except Exception as exc:
        snapshot["unsupported"].append(f"孔特征测量失败（{type(exc).__name__}）")
    snapshot["hole_count"] = len(snapshot["holes"])
    return snapshot


def _row(source, ok, measured):
    status = "unknown" if ok is None else ("pass" if ok else "fail")
    return {"kind": "preserve", "source": source, "status": status, "measured": measured}


def _mid(bounds):
    return sum(bounds) / 2


def _boundary(axis, old, new, changes):
    lo, hi = (_close(a, b) for a, b in zip(old, new))
    same_center = _close(_mid(old), _mid(new))
    if len(changes) > 1:
        return None  # Two independent dimensions already determine the interval.
    if "center" in changes:
        label = "尺寸"
        ok = _close(old[1] - old[0], new[1] - new[0])
    elif "extent" in changes:
        label, ok = "端面或中心位置", lo or hi or same_center
    elif "diameter" in changes:
        label, ok = "轴心位置", same_center
    elif "min" in changes:
        label, ok = "上界", hi
    elif "max" in changes:
        label, ok = "下界", lo
    else:
        label, ok = "范围", lo and hi
    return _row(
        f"保持 {axis} 方向{label}",
        ok,
        f"[{_fmt(old[0])}, {_fmt(old[1])}] → [{_fmt(new[0])}, {_fmt(new[1])}] mm",
    )


def _hole_info(h):
    return HoleInfo(
        tuple(h["center"]),
        tuple(float(a == h["axis"]) for a in _AXES),
        h["radius"],
        h["depth"],
        h["through"],
        tuple(map(tuple, h["steps"])),
    )


def _target_ids(after, spec):
    """Limit a bore change to the post-edit group satisfying the explicit target."""
    pool = {
        i: _hole_info(h)
        for i, h in enumerate(after["holes"])
        if ("axis" not in spec or spec["axis"] == h["axis"])
        and ("diameter" not in spec or _close(spec["diameter"], 2 * h["radius"]))
        and ("depth" not in spec or _close(spec["depth"], h["depth"]))
        and ("through" not in spec or spec["through"] is h["through"])
    }
    if "positions" in spec:
        candidates = _position_candidates(pool, spec)
        if any(len(ids) != 1 for ids in candidates):
            return set()
        ids = {group[0] for group in candidates}
        return ids if len(ids) == len(candidates) else set()
    if not spec.keys() & {"pcd", "uniform", "center", "centered"}:
        return set(pool)
    origin = tuple(_mid(after["bounds"][a]) for a in _AXES)
    matches = [
        g
        for g in _groups(pool, spec, origin)
        if _layout([pool[i] for i in g], spec, origin)["status"] == "pass"
    ]
    if not spec.keys() & {"pcd", "uniform", "count"}:
        matches = [g for g in matches if len(g) == 1]
    return set(matches[0]) if len(matches) == 1 else set()


def _compatible(a, b, bounds, translation, allowed):
    if a["axis"] != b["axis"]:
        return False
    axis = a["axis"]
    k = _AXES.index(axis)
    # A position supplied alongside a size identifies the bore to resize.
    # A position-only change may move it, never resize it at the same time.
    move = "positions" in allowed and not allowed & {"diameter", "depth"}
    if not move and not allowed & {"center", "pcd", "uniform"}:
        if any(
            not _close(a["center"][i] + translation[i], b["center"][i]) for i in range(3) if i != k
        ):
            return False
    if "diameter" not in allowed and not _close(a["radius"], b["radius"]):
        return False
    if a["through"] != b["through"] and ("through" not in allowed or allowed & {"depth", "diameter"}):
        return False
    old, new = bounds
    if a["through"] and b["through"]:
        # Through bores follow both faces when stock thickness changes.
        if not _close(
            b["depth"] - a["depth"], (new[axis][1] - new[axis][0]) - (old[axis][1] - old[axis][0])
        ):
            return False
    elif not a["through"] and not b["through"]:
        if "depth" not in allowed and not _close(a["depth"], b["depth"]):
            return False
        # A depth edit moves the midpoint but must retain the opening face.
        if not any(
            _close(a["center"][k] + sign * a["depth"] / 2, old[axis][i])
            and _close(b["center"][k] + sign * b["depth"] / 2, new[axis][i])
            for i, sign in enumerate((-1, 1))
        ):
            return False
    if len(a["steps"]) != len(b["steps"]):
        return False
    for (r1, d1), (r2, d2) in zip(a["steps"], b["steps"]):
        if not _close(r1, r2) and not (
            "diameter" in allowed and _close(r1, a["radius"]) and _close(r2, b["radius"])
        ):
            return False
        if not _close(d1, d2) and not _close(r1, a["radius"]):
            return False  # Protect counterbore shoulders from changes to the pilot.
    return True


def _inventory_change(before, after, targets, operation):
    """Check the exact inventory delta plus every bore outside it."""
    source, dest = (before, after) if operation == "insert" else (after, before)
    label = "仅新增指定孔" if operation == "insert" else "仅移除指定孔"
    change = f"{before['hole_count']} → {after['hole_count']} 孔"
    if dest["hole_count"] <= source["hole_count"]:
        return _row(label, False, change + "，孔数变化方向不符")
    # Every old bore must pair with one physically unchanged bore. Every
    # unmatched bore must be accounted for by exactly one explicit change.
    claims = [
        ([i for i, b in enumerate(dest["holes"]) if a == b], 1)
        for a in source["holes"]
    ]
    for target in targets:
        matching = _target_ids(dest, target)
        if not matching:
            return _row(label, False, change + "，未找到指定孔")
        if not target.keys() & {"count", "positions"} and len(matching) != 1:
            return _row(label, None, change + "，无法确定改动范围")
        claims.append((sorted(matching), target.get("count", len(target.get("positions", [])) or 1)))
    required = sum(n for _, n in claims)
    ok = required == dest["hole_count"] and len(_assign_distinct(claims)) == required
    return _row(label, ok, change + ("，其余孔逐一对应" if ok else "，改动范围不符"))


def _bore_row(before, after, targets, translation, operation, bore_resize):
    label = "保持未指定变更的孔数、孔位和孔形"
    unsupported = before["unsupported"] or after["unsupported"]
    if unsupported:
        return _row(label, None, unsupported[0])
    if targets and operation in ("insert", "remove"):
        return _inventory_change(before, after, targets, operation)
    old, new = before["holes"], after["holes"]
    summary = f"{len(old)} → {len(new)} 孔"
    if len(old) != len(new):
        if any("count" in spec for spec in targets):
            return _row(label, None, summary + "，孔数调整后无法唯一对应原孔组")
        return _row(label, False, summary + "，孔数变化")
    if not old:
        return _row(label, True, "均未检测到圆柱孔")
    bounds = before["bounds"], after["bounds"]
    if bore_resize is not None:
        # A request such as "only change the blind bore diameter" authorises
        # one field on an identified *original* bore. Recheck its value in
        # the normal target measurement, independently of preservation.
        selected, field = bore_resize
        claims = []
        for index, original in enumerate(old):
            allowed = {field} if index == selected else set()
            ids = [i for i, h in enumerate(new) if _compatible(original, h, bounds, translation, allowed)]
            claims.append((ids, 1))
        ok = len(_assign_distinct(claims)) == len(old)
        return _row(label, ok, summary + ("，未改项逐一对应" if ok else "，存在未授权的孔位或孔形变化"))
    unchanged = [
        [i for i, h in enumerate(new) if _compatible(original, h, bounds, translation, set())]
        for original in old
    ]
    same = _assign_distinct([(ids, 1) for ids in unchanged])
    if len(same) == len(old):
        return _row(label, True, summary + "，孔位和孔形保持")

    permissions = [[] for _ in new]
    ambiguous = False
    for spec in targets:
        affected = _target_ids(after, spec) - same.keys()
        if "count" in spec and len(affected) > spec["count"]:
            return _row(label, False, summary + "，改动孔数超出指定数量")
        if len(affected) > 1 and not (spec.keys() & {"count", "pcd", "uniform", "positions"}):
            ambiguous = True
        for i in affected:
            permissions[i].append(spec.keys())
    candidates = []
    for original, ids in zip(old, unchanged):
        ids.extend(
            i
            for i, h in enumerate(new)
            if i not in same
            and any(
                _compatible(original, h, bounds, translation, fields) for fields in permissions[i]
            )
        )
        if not ids:
            point = ", ".join(map(_fmt, original["center"]))
            return _row(
                label,
                False,
                summary + f"，原孔 Ø{_fmt(2 * original['radius'])} mm"
                f"（{point}）位置或形状发生额外变化",
            )
        candidates.append((ids, 1))
    if len(_assign_distinct(candidates)) != len(old):
        return _row(label, False, summary + "，原孔无法逐一对应")
    if ambiguous:
        return _row(label, None, summary + "，多个孔被修改，未指明适用范围")
    return _row(label, True, summary + "，未改项逐一对应")


def _filled_volume(snapshot):
    """Add back measured cylindrical cuts, including counterbore stages."""
    return snapshot["volume"] + math.pi * math.fsum(
        r * r * d for h in snapshot["holes"] for r, d in h["steps"]
    )


def _stock_row(before, after, kinds):
    """Predict volume only where the measured stock exhausts a known envelope."""
    if before["unsupported"] or after["unsupported"] or "volume" in kinds:
        return None
    expected = _filled_volume(before)
    actual = _filled_volume(after)
    label = "保持回填圆柱孔后的体积"
    if not kinds <= {"bore_group", "center"}:
        if before["solid_count"] != 1:
            return None
        old = {a: hi - lo for a, (lo, hi) in before["bounds"].items()}
        new = {a: hi - lo for a, (lo, hi) in after["bounds"].items()}
        if _close(expected, math.prod(old.values())):
            expected = math.prod(new.values())
            label = "保持回填孔后的完整长方体"
        elif axis := before.get("full_cylinder_axis"):
            radial = [a for a in _AXES if a != axis]
            r = old[radial[0]] / 2
            if not _close(expected, math.pi * r * r * old[axis]):
                return None
            if not _close(new[radial[0]], new[radial[1]]):
                return _row("保持完整圆柱外形", False, "横截面外径不一致")
            expected = math.pi * (new[radial[0]] / 2) ** 2 * new[axis]
            label = "保持回填孔后的完整圆柱"
            if _close(expected, actual) and after.get("full_cylinder_axis") != axis:
                return _row(label, None, "未能确认完整的外圆柱侧壁")
        else:
            # An arbitrary solid need not scale with its bounding box.
            if kinds & {"extent", "min", "max"}:
                return _row("保持原有轮廓", None, "仅凭边界变化无法确认原有轮廓是否保留")
            return None
    return _row(
        label, _close(expected, actual), f"预期 {_fmt(expected)} mm³，实测 {_fmt(actual)} mm³"
    )


def compare_preserved(before: dict, after: dict, changed_specs: list[dict], *,
                      operation="modify", lock_center=False, bore_resize=None) -> list[dict]:
    """Report only preservation checks. The caller verifies new targets separately."""
    changes = {a: set() for a in _AXES}
    rows = []
    kinds = {spec["kind"] for spec in changed_specs}
    for spec in changed_specs:
        kind = spec["kind"]
        if kind in {"min", "max", "center", "extent"}:
            changes[spec["axis"]].add(kind)
        elif kind == "outer_diameter":
            axes = {spec["axis"]} if "axis" in spec else {o["axis"] for o in before["outer"]}
            if len(axes) != 1:
                return [_row("保持原外形", None, "无法确定外径变更的轴向")]
            for axis in changes.keys() - axes:
                changes[axis].add("diameter")
        elif kind not in {"volume", "solid_count", "bore_group"}:
            return [_row("保持其他特征", None, "无法确定允许变更的范围")]
    if "solid_count" not in kinds:
        a, b = before["solid_count"], after["solid_count"]
        rows.append(_row("保持实体数量", a == b, f"{a} → {b} 个实体"))
    translation = []
    for axis, allowed in changes.items():
        old, new = before["bounds"][axis], after["bounds"][axis]
        if lock_center and allowed:
            rows.append(_row(f"保持 {axis} 方向中心", _close(_mid(old), _mid(new)),
                             f"{_fmt(_mid(old))} → {_fmt(_mid(new))} mm"))
        row = _boundary(axis, old, new, allowed)
        if row:
            rows.append(row)
        translation.append(_mid(new) - _mid(old) if "center" in allowed else 0.0)
    targets = [spec for spec in changed_specs if spec["kind"] == "bore_group"]
    rows.append(_bore_row(before, after, targets, translation, operation, bore_resize))
    stock = _stock_row(before, after, kinds)
    if stock:
        rows.append(stock)
    return rows


def compare_bore_material(original, candidate, before, after):
    """Check both spatial differences. Equal net volume can hide moved material.

    Removed material has to lie in a newly measured void and added material
    in an old one. Work on independent shapes, never add document objects.
    """
    label = "孔以外的材料保持不变"

    def voids(holes, prior):
        import FreeCAD
        import Part

        for h in holes:
            if h in prior:
                continue
            k = _AXES.index(h["axis"])
            direction = FreeCAD.Vector(*(int(i == k) for i in range(3)))
            p = list(h["center"])
            p[k] -= h["depth"] / 2
            for radius, length in h["steps"]:
                yield Part.makeCylinder(radius, length, FreeCAD.Vector(*p), direction)
                p[k] += length

    try:
        from core.local_changes import residual_volume
        removed = residual_volume(original.cut(candidate), voids(after["holes"], before["holes"]))
        added = residual_volume(candidate.cut(original), voids(before["holes"], after["holes"]))
        return _row(label, _close(removed + added, 0),
                    f"范围外减少 {_fmt(removed)} mm³，增加 {_fmt(added)} mm³")
    except Exception as exc:
        return _row(label, None, f"无法确认材料差集（{type(exc).__name__}）")
