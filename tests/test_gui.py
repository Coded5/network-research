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
            status, checked = request("/api/validate", scenario)
            self.assertEqual((status, checked["valid"]), (200, True))
            self.assertEqual(checked["traffic"], scenario["traffic"])
            self.assertIn("mmtc", reference["traffic_profiles"])
            self.assertEqual(request("/api/runs", scenario)[0], 400)
            self.assertEqual(request("/api/runs", scenario, "https://example.org")[0], 403)
            self.assertEqual(request("/api/runs/../../etc/passwd")[0], 404)
            scenario["channel"] = {"type": "trace", "csv": "../gain.csv", "manifest": "trace.json"}
            self.assertIn("inside the workspace", request("/api/validate", scenario)[1]["error"])
