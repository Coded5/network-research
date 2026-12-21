import math
import unittest

from netsim.obstacles import MATERIALS, Propagation, polygons, validate


class Obstacles(unittest.TestCase):
    def test_schema_ids_defaults_and_geometry(self):
        ids = {"cell-0"}
        items = validate([{}, {"shape": "polygon", "points_m": [[0, 0], [2, 0], [0, 2]]}], ids)
        self.assertEqual(items[0]["id"], "obstacle-0")
        self.assertEqual(items[0]["material"], "concrete")
        self.assertEqual(len(polygons(items[1], 12)[0]), 3)
        self.assertEqual(set(MATERIALS), {"concrete", "brick", "glass", "wood", "metal", "drywall", "absorber", "custom"})
        for bad in ([{"id": "cell-0"}], [{"shape": "polygon", "points_m": [[0, 0], [1, 1]]}],
                    [{"reflectivity": .8, "absorption": .4}]):
            with self.assertRaises(ValueError):
                validate(bad, ids)

    def test_friis_and_transmission(self):
        f = 2.4e9
        empty = Propagation([], f)
        expected = (299792458 / (4 * math.pi * f * 10)) ** 2
        self.assertAlmostEqual(empty.link([0, 0, 1], [10, 0, 1])["gain"], expected)
        wall = validate([{"shape": "wall", "points_m": [[5, -2], [5, 2]],
                          "material": "concrete"}], set())
        result = Propagation(wall, f).link([0, 0, 1], [10, 0, 1], paths=True)
        self.assertFalse(result["los"])
        self.assertLess(result["gain"], expected)
        self.assertEqual(result["paths"][0]["kind"], "transmitted")

    def test_penetration_is_per_solid_not_per_edge(self):
        tx, rx = [0, 0, 2], [10, 0, 2]
        free = Propagation([], 3.5e9).link(tx, rx)["gain"]
        for shape in ("rectangle", "ellipse", "circle", "polygon", "wall", "polyline"):
            geometry = {"rectangle": {"width_m": 2}, "ellipse": {"width_m": 2},
                        "circle": {"radius_m": 1}, "polygon": {"points_m": [[-1, -1], [1, -1], [0, 1]]},
                        "wall": {"points_m": [[0, -2], [0, 2]]},
                        "polyline": {"points_m": [[-2, -3], [0, -2], [0, 2]]}}[shape]
            for r, a, height, through in [(0, 0, 3, 1), (.2, .3, 3, .5), (0, .9, 3, .1),
                                           (0, 1, 3, 0), (0, 1, 1, 1)]:
                item = dict(shape=shape, center_m=[5, 0], reflectivity=r, absorption=a,
                            height_m=height, **geometry)
                link = Propagation(validate([item], set()), 3.5e9, depth=0).link(tx, rx)
                self.assertAlmostEqual(link["gain"] / free, through, msg=shape)
                if not through:
                    self.assertIsNone(link["loss_db"])

    def test_bounces_obey_height_and_image_distance(self):
        wall = dict(shape="wall", points_m=[[-1, 3.1], [11, 3.1]], height_m=4,
                    reflectivity=.6, absorption=.4)
        tx, rx = [0, 0, 3], [10, 0, 1]
        model = Propagation(validate([wall], set()), 1e9)
        link = model.link(tx, rx, paths=True)
        bounce = link["paths"][1]["points_m"][1]
        for a, b in zip(bounce, [5, 3, 2]):
            self.assertAlmostEqual(a, b)
        self.assertAlmostEqual(link["reflected"] / link["direct"], .6 * 104 / 140)
        short = Propagation(validate([dict(wall, height_m=1.9)], set()), 1e9)
        self.assertEqual(short.link(tx, rx)["count"], 0)
        pair = validate([wall, dict(wall, center_m=[0, -6.2])], set())
        self.assertEqual(Propagation(pair, 1e9, depth=2).link(tx, rx)["count"], 4)

    def test_blocked_direct_and_specular_bounce(self):
        wall = validate([{"shape": "wall", "points_m": [[-3, 3], [13, 3]],
                          "height_m": 4, "reflectivity": .8, "absorption": .1}], set())
        result = Propagation(wall, 1e9, depth=1).link([0, 0, 1], [10, 0, 1])
        self.assertGreater(result["reflected"], 0)
        self.assertEqual(result["count"], 1)
        self.assertAlmostEqual(result["gain"], result["direct"] + result["reflected"])
        # Disabled transmission blocks direct power, while reflected paths remain energy bounded.
        barrier = validate([{"shape": "wall", "points_m": [[5, -3], [5, 3]],
                             "reflectivity": .8, "absorption": .1}], set())
        blocked = Propagation(barrier, 1e9, transmission=False).link([0, 0, 1], [10, 0, 1])
        self.assertEqual(blocked["direct"], 0)
        self.assertTrue(math.isfinite(blocked["gain"]))


if __name__ == "__main__":
    unittest.main()
