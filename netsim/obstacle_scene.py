"""Build temporary Mitsuba scenes from scenario obstacle polygons."""

from contextlib import contextmanager
import math
from pathlib import Path
import tempfile
import xml.etree.ElementTree as ET

from .obstacles import MATERIALS, polygons

_ITU = {"concrete", "glass", "brick", "metal", "wood", "plasterboard"}


def itu_material(obstacle):
    material = obstacle.get("material", "concrete")
    if material == "custom" or any(obstacle.get(key, value) != value
                                   for key, value in MATERIALS.get(material, {}).items()):
        raise ValueError("Custom coefficients are not converted to ITU properties. Use the obstacle-aware model.")
    if material == "drywall":
        material = "plasterboard"
    if material not in _ITU:
        raise ValueError(f"Unsupported ITU obstacle material: {material!r}")
    return material


def _triangulate(points):
    """Ear-clip a simple polygon; returned triangles preserve its winding."""
    area = sum(points[i][0] * points[(i + 1) % len(points)][1]
               - points[(i + 1) % len(points)][0] * points[i][1]
               for i in range(len(points)))
    if len(points) < 3 or abs(area) < 1e-10:
        raise ValueError("Obstacle polygon must have nonzero area")
    sign = 1 if area > 0 else -1
    remaining = list(range(len(points)))
    triangles = []

    def cross(a, b, c):
        return (points[b][0] - points[a][0]) * (points[c][1] - points[a][1]) - (
            points[b][1] - points[a][1]) * (points[c][0] - points[a][0])

    def inside(p, a, b, c):
        return all(sign * cross(x, y, p) >= -1e-10
                   for x, y in ((a, b), (b, c), (c, a)))

    while len(remaining) > 3:
        for j, b in enumerate(remaining):
            a, c = remaining[j - 1], remaining[(j + 1) % len(remaining)]
            if sign * cross(a, b, c) <= 1e-10:
                continue
            if any(inside(p, a, b, c) for p in remaining if p not in (a, b, c)):
                continue
            triangles.append((a, b, c))
            del remaining[j]
            break
        else:
            raise ValueError("Obstacle polygon must be simple and non-self-intersecting")
    triangles.append(tuple(remaining))
    return triangles


def _write_obj(path, polygon, height):
    triangles = _triangulate(polygon)
    n = len(polygon)
    with path.open("w") as out:
        for z in (0.0, height):
            for x, y in polygon:
                out.write(f"v {x:.12g} {y:.12g} {z:.12g}\n")
        # CCW base points down, top points up; side winding faces out.
        for a, b, c in triangles:
            out.write(f"f {c + 1} {b + 1} {a + 1}\n")
            out.write(f"f {a + n + 1} {b + n + 1} {c + n + 1}\n")
        for i in range(n):
            j = (i + 1) % n
            out.write(f"f {i + 1} {j + 1} {j + n + 1} {i + n + 1}\n")


@contextmanager
def scene_file(scenario):
    """Yield a temporary XML scene; its referenced OBJ meshes live until exit."""
    with tempfile.TemporaryDirectory(prefix="netsim-scene-") as directory:
        root = Path(directory)
        scene = ET.Element("scene", version="3.0.0")
        resolution = scenario.get("channel", {}).get("resolution", 32)
        for index, obstacle in enumerate(scenario.get("obstacles", [])):
            material = itu_material(obstacle)
            material_id = f"material_{index}"
            bsdf = ET.SubElement(scene, "bsdf", type="itu-radio-material", id=material_id)
            ET.SubElement(bsdf, "string", name="type", value=material)
            thickness = obstacle["thickness_m"] if obstacle["shape"] in ("wall", "polyline") else .15
            ET.SubElement(bsdf, "float", name="thickness", value=str(thickness))
            for part, polygon in enumerate(polygons(obstacle, resolution)):
                height = obstacle["height_m"]
                if not math.isfinite(height) or height <= 0:
                    raise ValueError("Obstacle height_m must be finite and positive")
                mesh_name = f"obstacle_{index}_{part}.obj"
                _write_obj(root / mesh_name, polygon, height)
                shape = ET.SubElement(scene, "shape", type="obj", id=f"shape_{index}_{part}")
                ET.SubElement(shape, "string", name="filename", value=mesh_name)
                ET.SubElement(shape, "ref", id=material_id, name="bsdf")
        xml = root / "scene.xml"
        ET.ElementTree(scene).write(xml, encoding="unicode", xml_declaration=True)
        yield xml
