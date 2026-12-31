"""A round-section bridge in the local frame of a support's planned envelope.

The two feet are normal to a side, even for a shallow arch. The crown and
legs are tangent to quarter circles. Only the kernel can verify that the
feet actually enter the support and that the resulting passage stays open.
"""
from __future__ import annotations

from dataclasses import dataclass
import math


def place_arch(node, box):
    """Resolve the datum before evaluating any shapes, also on parameter edits."""
    from core.feature_plan import FeatureError

    def reject(field, reason, **details):
        error = FeatureError("invalid_value", reason, f"{node['id']}.{field}")
        error.diagnostic.update(stage="preflight", **details)
        raise error

    if not box:
        reject("input", "No analytic support bounds. Use arc_sweep with literal points and a union.")
    s = "XYZ".index(node["side"][-1])
    a = "XYZ".index(node["axis"])
    if s == a:
        reject("axis", "Choose a span axis perpendicular to the outward side.")
    if node["offset"][s]:
        reject("offset", "Offset only along the mounting plane. The seat depth is automatic.")
    if min(node["radius"], node["gap"]) < .001 or max(node["span"], node["gap"]) > 1e6:
        reject("radius", "Use radius and gap >= 0.001 mm and dimensions <= 1e6 mm.")
    if node["span"]/2 <= node["radius"] + 1e-4:
        reject("radius", "Leave room for the passage. Use span > 2*radius.")
    center = [box.midpoint(i) + v for i, v in enumerate(node["offset"])]
    center[s] = (box.hi if node["side"][0] == "+" else box.lo)[s]
    if any(abs(v) > 1e6 for v in center):
        reject("offset", "Place the mounting datum within ±1e6 mm.")
    for i in range(3):
        if i != s and not box.lo[i] < center[i] < box.hi[i]:
            reject("offset", f"Mount center outside the planned support on {'XYZ'[i]}. "
                   f"Move it inside {box.intervals()} mm.", conflict="placement")
    limit = 2 * min(center[a] - box.lo[a], box.hi[a] - center[a])
    if node["span"] >= limit:
        minimum = 2 * (node["radius"] + 1e-4)
        remedy = (f"Require {minimum:.9g} < span < {limit:.9g} mm at this offset."
                  if minimum < limit else "No span fits here at this radius.")
        reject("span", f"Requested {node['axis']} span {node['span']:.9g} mm. {remedy} "
               f"Planned support {node['input']} bounds: {box.intervals()} mm. "
               "Check the support, axis and mounting position. Bounds alone do not prove contact.",
               conflict="span_bounds", axis=node["axis"], requested=node["span"], limit=limit)
    # The datum is a mounting surface. The caller supplies the usable gap,
    # independent of the absolute location and thickness of the support.
    depth = min(node["radius"]/4, (box.hi[s]-box.lo[s])/4, .5)
    return dict(node, origin=center, rise=node["gap"]+node["radius"], inset=depth)


@dataclass(frozen=True)
class Arch:
    origin: tuple
    along: int
    outward: int
    sign: int
    half: float
    rise: float
    radius: float
    inset: float

    @classmethod
    def from_node(cls, n):
        return cls(tuple(n["origin"]), "XYZ".index(n["axis"]), "XYZ".index(n["side"][1]),
                   1 if n["side"][0] == "+" else -1, n["span"]/2, n["rise"], n["radius"], n["inset"])

    @property
    def across(self):
        return 3 - self.along - self.outward

    @property
    def bend(self):
        # Never place the tangent seam of a bend in the support plane.
        # A cut through that seam can inflate OCC vertex tolerances by
        # three orders of magnitude on rounded supports.
        straight = min(self.radius, (self.rise-self.radius)/2)
        return min(self.half, self.rise-straight)

    def point(self, u, v, w=0):
        p = list(self.origin)
        p[self.along] += u
        p[self.outward] += self.sign*v
        p[self.across] += w
        return p

    @property
    def window(self):
        return self.point(0, (self.rise-self.radius)/2)

    def bounds(self):
        a = self.point(-self.half-self.radius, -self.inset, -self.radius)
        b = self.point(self.half+self.radius, self.rise+self.radius, self.radius)
        return tuple(map(min, a, b)), tuple(map(max, a, b))

    def margin(self, p):
        # Signed distance to the rounded rectangle with unbounded legs,
        # then thicken the centerline and clip at the two end planes.
        delta = [x-y for x, y in zip(p, self.origin, strict=True)]
        v = delta[self.outward]*self.sign
        x = abs(delta[self.along]) - (self.half-self.bend)
        y = v - (self.rise-self.bend)
        d = math.hypot(max(x, 0), max(y, 0)) + min(max(x, y), 0) - self.bend
        return min(v+self.inset, self.radius-math.hypot(d, delta[self.across]))

    def path(self):
        """Ordered two-point lines and three-point circular arcs."""
        b = self.bend
        x, y, d = self.half-b, self.rise-b, b/math.sqrt(2)
        yield self.point(-self.half, -self.inset), self.point(-self.half, y)
        yield self.point(-self.half, y), self.point(-x-d, y+d), self.point(-x, self.rise)
        if x:
            yield self.point(-x, self.rise), self.point(x, self.rise)
        yield self.point(x, self.rise), self.point(x+d, y+d), self.point(self.half, y)
        yield self.point(self.half, y), self.point(self.half, -self.inset)
