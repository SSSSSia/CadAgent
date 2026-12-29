"""Verify signed extension/shrink edits directly on OCC, with no feature ids in the reference."""
from __future__ import annotations

import math


def run_projections(report):
    from FreeCAD import Vector
    import Part
    from agent.projection_edit import reference
    from core.projection_edit import ProjectionChange

    stock = Part.makeBox(20, 22, 24, Vector(-14, 2, 5))
    center = (-4, 13, 17)
    for i, axis in enumerate("XYZ"):
        for sign in (-1, 1):
            unit = Vector(*(sign if j == i else 0 for j in range(3)))
            root = Vector(*center) + unit * (10+i)

            def post(length, offset=Vector()):
                return stock.fuse(Part.makeCylinder(3, length, root+offset, unit))

            source = post(7)
            for length in (3, 11):
                proof = reference(source, ProjectionChange(axis, sign, 7, length))
                assert abs(proof.root - root[i]) < 1e-7
                candidate = post(length)
                assert proof.evidence(candidate)["status"] == "pass"
                assert math.isclose(candidate.Volume-source.Volume, (length-7)*math.pi*9, abs_tol=1e-6)
                shift = Vector(*(.02 if j == (i+1) % 3 else 0 for j in range(3)))
                moved = post(length, shift)
                assert abs(candidate.Volume-moved.Volume) < 1e-6 and abs(candidate.Area-moved.Area) < 1e-6
                assert proof.evidence(moved)["status"] == "fail"
    report(True, "Signed projection changes on six axes, circular sections shorten or grow, moved material rejected")

    def invalid(original, old=7):
        try:
            reference(original, ProjectionChange("Z", 1, old, 8))
        except (ValueError, RuntimeError):
            return
        raise AssertionError("No unique original section")

    a = Part.makeCylinder(2, 7, Vector(-6, 13, 29))
    invalid(stock.fuse(a), 6)
    invalid(stock.fuse(a).fuse(Part.makeCylinder(2, 7, Vector(1, 13, 29))))
    invalid(stock.fuse(Part.makeCone(4, 2, 7, Vector(-6, 13, 29))))
    invalid(stock.fuse(Part.makeCylinder(3, 7, Vector(5, 13, 29))))
    invalid(stock.fuse(a).fuse(Part.makeCylinder(3, 2, Vector(-6, 13, 29))))
    invalid(stock)
    # A coincident top and volume do not prove that the rest of the object is preserved.
    cut = stock.cut(Part.makeCylinder(1, 12, Vector(1, 13, 29), Vector(0, 0, -1)))
    proof = reference(cut.fuse(a), ProjectionChange("Z", 1, 7, 9))
    shifted = stock.cut(Part.makeCylinder(1, 12, Vector(2, 13, 29), Vector(0, 0, -1)))
    wrong = shifted.fuse(Part.makeCylinder(2, 9, Vector(-6, 13, 29)))
    assert abs(proof.expected.Volume-wrong.Volume) < 1e-6 and abs(proof.expected.Area-wrong.Area) < 1e-6
    assert proof.evidence(wrong)["status"] == "fail"
    report(True, "Projection rejects ambiguous, unsupported, tapered or stepped roots and a relocated blind cut")
