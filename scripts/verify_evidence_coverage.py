"""Offline FreeCAD checks using transient shapes and fixed extraction replies."""
import json
import math


def verify_evidence_coverage():
    import FreeCAD as app
    import Part
    from agent.completion import completion_coverage
    from agent.design_review import DesignReview
    from core.design_checks import measure_requirements
    from core.design_preservation import snapshot_shape

    def check(shape, text, proposal, expected, *, mismatch=False):
        assert shape.isValid() and len(shape.Solids) == 1
        review = DesignReview(
            text, lambda name, specs: (name, measure_requirements(shape, specs)),
            capture=lambda name: dict(target=name, identity="test:1", snapshot=snapshot_shape(shape)),
        )
        review.accept_proposal(json.dumps(proposal))
        review.on_edit("Test.Output")
        rows = review.report["rows"]
        assert not review.requirements.incomplete and all(r["status"] == "pass" for r in rows[:-1])
        assert rows[-1]["status"] == ("fail" if mismatch else "pass")
        result = completion_coverage(review, text)
        assert result["complete"] is expected, (text, result)
        if not expected:
            assert len(rows) - 1 in result["unconfirmed"]

    # Same volume and five passing rows. Only the centred group can close the request.
    phrase = "分布圆70上均布4个直径10通孔"
    request = f"画一个外径100、厚10、中心贯穿孔直径40、{phrase}的零件，底面Z=0"
    targets = [
        dict(source="外径100", kind="outer_diameter", value=100),
        dict(source="中心贯穿孔直径40", kind="bore_group", centered=True, through=True, diameter=40),
        dict(source=phrase, kind="bore_group", pcd=70, uniform=True, count=4, diameter=10, through=True),
    ]
    for shift in (0, .25):
        shape = Part.makeCylinder(50, 10).cut(Part.makeCylinder(20, 12, app.Vector(0, 0, -1)))
        for x, y in ((35, 0), (0, 35), (-35, 0), (0, -35)):
            shape = shape.cut(Part.makeCylinder(5, 12, app.Vector(x + shift, y, -1)))
        assert math.isclose(shape.Volume, 20000 * math.pi, rel_tol=0, abs_tol=1e-6)
        check(shape, request, targets, shift == 0)

    def layout(axis, *, box=False, shift=0, uneven=False, anchor=True, blind=False):
        k = "XYZ".index(axis)
        a, b = [j for j in range(3) if j != k]

        def point(t=0, u=0, v=0):
            p = [17, -23, 8]
            p[k] = 2 + t
            p[a] += u
            p[b] += v
            return app.Vector(*p)

        direction = point(1) - point()
        shape = (Part.makeBox(70, 70, 12, point(0, -35, -35)) if box else
                 Part.makeCylinder(35, 12, point(), direction))
        for i in range(5):
            angle = .4 + i * math.tau / 5 + (.08 if uneven and i == 2 else 0)
            at = point(-1, shift + 20 * math.cos(angle), 20 * math.sin(angle))
            shape = shape.cut(Part.makeCylinder(2, 10 if blind else 14, at, direction))
        base = "创建长70、宽70、高12的实体" if box else f"创建外径70、{'长宽厚'[k]}12"
        source = ("沿Z轴" if box else "") + "在分布圆40上均布5个直径4通孔"
        text = f"{base}，{source}的零件" + (f"，{axis}min=2" if anchor else "")
        group = dict(kind="bore_group", source=source, count=5, diameter=4, through=True, pcd=40, uniform=True)
        proposals = ([dict(group, axis="Z")] if box else
                     [dict(kind="outer_diameter", value=70, source="外径70"), group])
        check(shape, text, proposals, (box or anchor) and not (shift or uneven or blind), mismatch=uneven or blind)

    for axis in "XYZ":
        layout(axis)
    layout("Z", box=True, anchor=False)
    layout("X", shift=1)
    layout("X", uneven=True)
    layout("Y", blind=True)
    layout("Z", anchor=False)
    print("PASS 10 FreeCAD layouts including equal-volume shift, three axes and missing evidence", flush=True)
