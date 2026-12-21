"""Extruded obstacles and an incoherent, specular image-source channel."""

import math

from .scenario import identifier, number

MATERIALS = {
    "concrete": {"reflectivity": .4, "absorption": .5},
    "brick": {"reflectivity": .35, "absorption": .55},
    "glass": {"reflectivity": .2, "absorption": .15},
    "wood": {"reflectivity": .25, "absorption": .35},
    "metal": {"reflectivity": .8, "absorption": .15},
    "drywall": {"reflectivity": .15, "absorption": .25},
    "absorber": {"reflectivity": .02, "absorption": .95},
    "custom": {"reflectivity": .4, "absorption": .5},
}
EPS = 1e-9


def _xy(pair):
    if not isinstance(pair, list) or len(pair) != 2:
        raise ValueError("Expected an XY pair in meters")
    for v in pair:
        number(v, -1_000_000, 1_000_000)
    return pair


def _area(points):
    return sum(a[0] * b[1] - a[1] * b[0] for a, b in zip(points, points[1:] + points[:1])) / 2


def _crossing(a, b, c, d):
    """Fraction along AB at its intersection with CD, excluding endpoints of AB."""
    x, y = b[0] - a[0], b[1] - a[1]
    u, v = d[0] - c[0], d[1] - c[1]
    det = x * v - y * u
    if abs(det) < EPS:
        return None
    dx, dy = c[0] - a[0], c[1] - a[1]
    t, s = (dx * v - dy * u) / det, (dx * y - dy * x) / det
    if EPS < t < 1 - EPS and -EPS <= s <= 1 + EPS:
        return t
    return None


def validate(obstacles, ids):
    if not isinstance(obstacles, list) or len(obstacles) > 256:
        raise ValueError("Expected at most 256 obstacles")
    used = set(ids)
    result = []
    for index, raw in enumerate(obstacles):
        if not isinstance(raw, dict):
            raise ValueError("Invalid obstacle")
        shape = raw.get("shape", "rectangle")
        material = raw.get("material", "concrete")
        if shape not in ("rectangle", "circle", "ellipse", "polygon", "wall", "polyline"):
            raise ValueError("Unknown obstacle shape")
        if not isinstance(material, str) or material not in MATERIALS:
            raise ValueError("Unknown obstacle material")
        defaults = dict(id=f"obstacle-{index}", shape=shape, center_m=[0, 0], height_m=4,
                        rotation_deg=0, material=material, **MATERIALS[material])
        if shape in ("rectangle", "ellipse"):
            defaults.update(width_m=20, depth_m=10)
        elif shape == "circle":
            defaults.update(radius_m=5)
        else:
            defaults.update(points_m=[], thickness_m=.2)
        if set(raw) - defaults.keys():
            raise ValueError(f"Unexpected {shape} obstacle fields")
        o = defaults | raw
        identifier(o["id"])
        if o["id"] in used:
            raise ValueError(f"Duplicate object ID: {o['id']}")
        used.add(o["id"])
        _xy(o["center_m"])
        number(o["rotation_deg"], -360000, 360000)
        for key in ("height_m", "width_m", "depth_m", "radius_m", "thickness_m"):
            if key in o:
                number(o[key], .001, 1_000_000)
        for key in ("reflectivity", "absorption"):
            number(o[key], 0, 1)
        if o["reflectivity"] + o["absorption"] > 1:
            raise ValueError("Reflectivity plus absorption cannot exceed 100%")
        if "points_m" in o:
            pts = o["points_m"]
            minimum = 3 if shape == "polygon" else 2
            maximum = 2 if shape == "wall" else 128
            if not isinstance(pts, list) or not minimum <= len(pts) <= maximum:
                raise ValueError(f"{shape} needs {minimum}–{maximum} vertices")
            if len({tuple(_xy(p)) for p in pts}) != len(pts):
                raise ValueError("Repeated obstacle vertex")
            if shape == "polygon":
                edges = list(zip(pts, pts[1:] + pts[:1]))
                if abs(_area(pts)) < EPS or any(_crossing(a, b, c, d) is not None
                                                for a, b in edges for c, d in edges):
                    raise ValueError("Expected a simple polygon with nonzero area")
        result.append(o)
    return result


def polygons(o, resolution=24):
    """Counterclockwise footprints in world coordinates."""
    angle = math.radians(o["rotation_deg"])
    c, s = math.cos(angle), math.sin(angle)
    x, y = o["center_m"]
    shape = o["shape"]
    if shape in ("wall", "polyline"):
        pts = o["points_m"]
        parts = []
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            dx, dy = bx - ax, by - ay
            k = .5 * o["thickness_m"] / math.hypot(dx, dy)
            u, v = -dy * k, dx * k
            parts.append([(ax-u, ay-v), (bx-u, by-v), (bx+u, by+v), (ax+u, ay+v)])
    elif shape == "polygon":
        parts = [o["points_m"]]
    elif shape == "rectangle":
        a, b = .5 * o["width_m"], .5 * o["depth_m"]
        parts = [[(-a, -b), (a, -b), (a, b), (-a, b)]]
    else:
        a, b = (o["radius_m"],) * 2 if shape == "circle" else (.5 * o["width_m"], .5 * o["depth_m"])
        parts = [[(a * math.cos(i * math.tau / resolution), b * math.sin(i * math.tau / resolution))
                  for i in range(resolution)]]
    return [[[x + u*c - v*s, y + u*s + v*c] for u, v in (part if _area(part) > 0 else reversed(part))]
            for part in parts]


def _inside(x, y, edges):
    inside = False
    for (ax, ay), (bx, by) in edges:
        if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
            inside = not inside
    return inside


def _penetrates(a, b, height, bounds, edges):
    x, y, right, top = bounds
    if (min(a[2], b[2]) > height or max(a[2], b[2]) < 0 or
            max(a[0], b[0]) < x or min(a[0], b[0]) > right or
            max(a[1], b[1]) < y or min(a[1], b[1]) > top):
        return False
    # Test open intervals, not edge counts: a vertex touch isn't a traversal.
    cuts = [0, 1]
    for c, d in edges:
        t = _crossing(a, b, c, d)
        if t is not None:
            cuts.append(t)
    dz = b[2] - a[2]
    if dz:
        cuts.extend(t for t in (-a[2] / dz, (height - a[2]) / dz) if 0 < t < 1)
    cuts.sort()
    for start, stop in zip(cuts, cuts[1:]):
        t = (start + stop) / 2
        if stop - start > EPS and 0 <= a[2] + t * dz <= height:
            if _inside(a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]), edges):
                return True
    return False


class Propagation:
    def __init__(self, obstacles, frequency_hz, depth=1, resolution=24, transmission=True, absorption=True):
        self.factor = (299792458 / (4 * math.pi * frequency_hz)) ** 2
        self.depth = depth
        self.solids = []
        self.faces = []
        for o in obstacles:
            parts = []
            for poly in polygons(o, resolution):
                edges = list(zip(poly, poly[1:] + poly[:1]))
                xs, ys = zip(*poly)
                parts.append(((min(xs), min(ys), max(xs), max(ys)), edges))
                if depth and o["reflectivity"]:
                    for a, b in edges:
                        length = math.dist(a, b)
                        normal = ((b[1] - a[1]) / length, (a[0] - b[0]) / length)
                        self.faces.append((a, b, normal, o["height_m"], o["reflectivity"]))
            residual = 1 - (o["reflectivity"] + (o["absorption"] if absorption else 0))
            self.solids.append((o["height_m"], parts, residual if transmission else 0))

    def _through(self, a, b):
        factor, clear = 1, True
        for height, parts, transmission in self.solids:
            if any(_penetrates(a, b, height, bounds, edges) for bounds, edges in parts):
                clear = False
                factor *= transmission
                if not factor:
                    break
        return factor, clear

    def _images(self, source, chain=()):
        for face in self.faces:
            a, b, (nx, ny), _, _ = face
            distance = (source[0] - a[0]) * nx + (source[1] - a[1]) * ny
            if distance <= EPS:
                continue
            image = [source[0] - 2 * distance * nx, source[1] - 2 * distance * ny, source[2]]
            path = chain + ((image, face),)
            yield path
            if len(path) < self.depth:
                yield from self._images(image, path)

    def link(self, tx, rx, *, paths=False):
        penetration, los = self._through(tx, rx)
        direct = self.factor * penetration / max(math.dist(tx, rx), .001) ** 2
        reflected, count = 0., 0
        if paths:
            kind = "direct" if los else "transmitted" if penetration else "blocked"
            rays = [{"kind": kind, "points_m": [tx, rx]}]
        seen = set()
        for chain in self._images(tx):
            # Unfold the path, then intersect each finite vertical face in reverse order.
            points, coefficient = [rx], 1.
            for image, (a, b, _, height, reflectivity) in reversed(chain):
                target = points[-1]
                t = _crossing(image, target, a, b)
                if t is None:
                    break
                p = [u + t * (v - u) for u, v in zip(image, target)]
                if not 0 <= p[2] <= height:
                    break
                points.append(p)
                coefficient *= reflectivity
            else:
                key = tuple(round(v, 8) for p in points[1:] for v in p)
                if key in seen:
                    continue
                seen.add(key)
                points.append(tx)
                for a, b in zip(points, points[1:]):
                    coefficient *= self._through(a, b)[0]
                if coefficient:
                    reflected += coefficient * self.factor / math.dist(chain[-1][0], rx) ** 2
                    count += 1
                    if paths:
                        rays.append({"kind": "reflected", "points_m": points[::-1]})
        result = dict(gain=direct + reflected, direct=direct, reflected=reflected, los=los,
                      count=count, loss_db=-10 * math.log10(penetration) if penetration else None)
        if paths:
            result["paths"] = rays
        return result
