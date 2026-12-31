"""A circular section swept along an oriented 3-point arc in any world plane.

Only analytic construction, bounds and candidate sampling live here. The
independent FreeCAD evaluator revolves a disk and checks the resulting solid.
"""
from __future__ import annotations

from dataclasses import dataclass
import math


def _sub(p, q):
    return tuple(x-y for x, y in zip(p, q, strict=True))


def _dot(p, q):
    return math.fsum(x*y for x, y in zip(p, q, strict=True))


def _cross(p, q):
    x, y, z = p
    u, v, w = q
    return y*w-z*v, z*u-x*w, x*v-y*u


def _unit(p):
    length = math.hypot(*p)
    return tuple(x/length for x in p)


@dataclass(frozen=True)
class Arc:
    center: tuple
    radial: tuple
    tangent: tuple
    normal: tuple
    bend: float
    radius: float
    angle: float  # Positive radians about normal, includes the via point.

    @classmethod
    def from_node(cls, node):
        start, via, end = (node[key] for key in ("start", "via", "end"))
        r = node["radius"]
        a, b = _sub(via, start), _sub(end, start)
        if (not 1e-5 <= r <= 1e6 or any(abs(v) > 1e6 for p in (start, via, end) for v in p)
                or min(math.hypot(*a), math.hypot(*b), math.dist(via, end)) < 1e-5):
            raise ValueError("Use three distinct world points within ±1e6 mm and radius 1e-5 to 1e6 mm.")
        cross = _cross(a, b)
        area = math.hypot(*cross)
        if area < 1e-7 * max(_dot(a, a), _dot(b, b)):
            raise ValueError("Use three non-collinear points. For a straight segment use cylinder.")
        n = _unit(cross)
        # Circumcenter relative to the start. Its dot products with the
        # two chords must be half the respective squared chord lengths.
        offset = tuple((_dot(a, a)*x + _dot(b, b)*y)/(2*area)
                       for x, y in zip(_cross(b, n), _cross(n, a), strict=True))
        bend = math.hypot(*offset)
        if not r + 1e-5 < bend <= 1e7:
            raise ValueError("Section radius must be smaller than the arc bend radius "
                             f"({bend:.8g} mm). Avoid self-intersection and near-straight arcs.")
        center = tuple(x+y for x, y in zip(start, offset, strict=True))
        u = _unit(_sub(start, center))
        v = _unit(_cross(n, u))

        def angle(point):
            d = _sub(point, center)
            return math.atan2(_dot(d, v), _dot(d, u)) % math.tau

        turn = angle(end)
        if not 0 < angle(via) < turn < math.tau:
            raise ValueError("Cannot resolve the ordered arc. Separate the centerline points.")
        return cls(center, u, v, n, bend, r, turn)

    def point(self, fraction):
        c, s = math.cos(self.angle*fraction), math.sin(self.angle*fraction)
        return tuple(x+self.bend*(c*u+s*v)
                     for x, u, v in zip(self.center, self.radial, self.tangent, strict=True))

    def bounds(self):
        """Exact extrema of the moving disk, including partial end sections."""
        lo, hi = [], []
        for x, u, v, n in zip(self.center, self.radial, self.tangent, self.normal, strict=True):
            # The radial projection a(t) = u cos t + v sin t. The lower
            # and upper disk supports R*a ± r*hypot(a,n) both increase
            # with a because R > r. Inspect only endpoints and extrema.
            phase = math.atan2(v, u)
            stops = (0., self.angle, phase % math.tau, (phase+math.pi) % math.tau)
            values = [u*math.cos(t) + v*math.sin(t) for t in stops if t <= self.angle]
            low, high = min(values), max(values)
            lo.append(x + self.bend*low - self.radius*math.hypot(low, n))
            hi.append(x + self.bend*high + self.radius*math.hypot(high, n))
        return tuple(lo), tuple(hi)

    def margin(self, point):
        """1-Lipschitz signed lower bound. No angular wrap around the start cap."""
        delta = _sub(point, self.center)
        x, y, z = (_dot(delta, axis) for axis in (self.radial, self.tangent, self.normal))
        tube = self.radius - math.hypot(math.hypot(x, y)-self.bend, z)
        cap = math.sin(self.angle)*x - math.cos(self.angle)*y
        wedge = min(y, cap) if self.angle <= math.pi else max(y, cap)
        return min(tube, wedge)
