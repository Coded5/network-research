import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from netsim.obstacle_scene import _triangulate, scene_file


class ObstacleScene(unittest.TestCase):
    def test_concave_extrusion_has_closed_faces_and_safe_mesh_name(self):
        obstacle = {"id": "../../unsafe", "shape": "polygon", "center_m": [0, 0],
                    "rotation_deg": 0, "height_m": 4, "points_m": [
                        [0, 0], [3, 0], [3, 1], [1, 1], [1, 3], [0, 3]],
                    "material": "concrete"}
        with scene_file({"channel": {"resolution": 16}, "obstacles": [obstacle]}) as path:
            tree = ET.parse(path)
            meshes = list(Path(path).parent.glob("*.obj"))
            self.assertEqual(len(meshes), 1)
            self.assertEqual(meshes[0].name, "obstacle_0_0.obj")
            faces = [line for line in meshes[0].read_text().splitlines() if line.startswith("f ")]
            self.assertEqual(len(faces), 2 * (len(obstacle["points_m"]) - 2) + 6)
            self.assertEqual(tree.find(".//bsdf/string").attrib["value"], "concrete")

    def test_triangulation_preserves_concavity_and_winding(self):
        points = [(0, 0), (3, 0), (3, 1), (1, 1), (1, 3), (0, 3)]
        triangles = _triangulate(points)
        self.assertEqual(len(triangles), 4)
        self.assertTrue(all(
            (points[b][0] - points[a][0]) * (points[c][1] - points[a][1])
            - (points[b][1] - points[a][1]) * (points[c][0] - points[a][0]) > 0
            for a, b, c in triangles))

    def test_custom_material_is_not_silently_mapped(self):
        obstacle = {"id": "x", "shape": "rectangle", "center_m": [0, 0],
                    "height_m": 4, "material": "custom",
                    "reflectivity": 0.4, "absorption": 0.5}
        with self.assertRaisesRegex(ValueError, "not converted"):
            with scene_file({"obstacles": [obstacle]}):
                pass


if __name__ == "__main__":
    unittest.main()
