import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from netsim.gui import handler
from netsim.runner import Runner


class GuiHTTP(unittest.TestCase):
    def test_reference_validation_and_access_controls(self):
        with tempfile.TemporaryDirectory() as directory, Runner(directory, "missing.json") as runner:
            dispatch = handler(runner, Path(directory))
            def request(path, payload=None, origin="http://127.0.0.1:8765"):
                method = "GET" if payload is None else "POST"
                data = b"" if payload is None else json.dumps(payload).encode()
                headers = (f"{method} {path} HTTP/1.1\r\nHost: 127.0.0.1:8765\r\n"
                           f"Origin: {origin}\r\nContent-Type: application/json\r\n"
                           f"Content-Length: {len(data)}\r\n\r\n").encode()
                output = io.BytesIO()
                class Harness(dispatch):
                    def setup(self):
                        self.rfile = io.BytesIO(headers + data)
                        self.wfile = output

                    def finish(self):
                        pass

                    def log_message(self, *_):
                        pass

                Harness(None, ("127.0.0.1", 1), SimpleNamespace(server_port=8765))
                head, body = output.getvalue().split(b"\r\n\r\n", 1)
                return int(head.split()[1]), json.loads(body)

            status, reference = request("/api/reference")
            self.assertEqual(status, 200)
            scenario = reference["scenario"]
            scenario["ues"][0]["position_m"] = [35, 41, 2]
            self.assertEqual(request("/api/validate", scenario), (200, {"valid": True}))
            grid = {"carrier": scenario["carrier"], "cells": scenario["cells"],
                    "bounds_m": [29, 39, 31, 41], "source": "west"}
            code, free = request("/api/coverage", grid)
            self.assertEqual(code, 200)
            self.assertEqual(free["values"]["los"], [1])
            self.assertAlmostEqual(free["values"]["power"][0], 46 - 66.388, places=2)
            grid["obstacles"] = [{"shape": "wall", "points_m": [[25, 25], [25, 45]],
                                  "reflectivity": 0, "absorption": .5}]
            code, wall = request("/api/coverage", grid)
            self.assertEqual(code, 200)
            self.assertEqual(wall["values"]["los"], [0])
            self.assertAlmostEqual(wall["values"]["difference"][0], -3.0103, places=4)
            code, ray = request("/api/coverage", dict(grid, point_m=[30, 40, 1.5]))
            self.assertEqual(code, 200)
            self.assertAlmostEqual(ray["power"], wall["values"]["power"][0], places=4)
            self.assertEqual(ray["paths"][0]["kind"], "transmitted")
            self.assertEqual(request("/api/coverage", dict(grid, spacing_m=0))[0], 400)
            self.assertEqual(request("/api/runs", scenario)[0], 400)
            self.assertEqual(request("/api/runs", scenario, "https://example.org")[0], 403)
            self.assertEqual(request("/api/runs/../../etc/passwd")[0], 404)
            scenario["channel"] = {"type": "trace", "csv": "../gain.csv", "manifest": "trace.json"}
            self.assertIn("inside the workspace", request("/api/validate", scenario)[1]["error"])

            status, catalog = request("/api/templates")
            self.assertEqual(status, 200)
            ids = {item["id"] for item in catalog["templates"]}
            self.assertTrue({"triangle-3", "hex-7", "highway-roadside", "urban-street-hetnet", "indoor-office"} <= ids)
            self.assertIn("macro", catalog["cell_classes"])

            status, generated = request("/api/templates/triangle-3/generate", {"isd_m": 180, "cell_class": "micro"})
            self.assertEqual(status, 200)
            self.assertEqual(len(generated["cells"]), 3)
            custom = dict(reference["scenario"])
            custom["channel"] = {"type": "builtin"}
            custom["cells"] = generated["cells"]
            custom["x2_links"] = generated["x2_links"]
            custom["topology"] = generated["topology"]
            custom["ues"] = [dict(custom["ues"][0], serving_cell=generated["cells"][0]["id"])]
            self.assertEqual(request("/api/validate", custom), (200, {"valid": True}))
            self.assertEqual(request("/api/templates/unknown-preset/generate", {})[0], 400)
