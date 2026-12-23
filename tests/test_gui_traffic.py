import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from netsim.gui import handler
from netsim.runner import Runner

ID = "a" * 32


class TrafficSummaryEndpoint(unittest.TestCase):
    def get(self, directory, runner, path):
        output = io.BytesIO()

        class Harness(handler(runner, Path(directory))):
            def setup(self):
                self.rfile = io.BytesIO(f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:1\r\n\r\n".encode())
                self.wfile = output

            def finish(self):
                pass

            def log_message(self, *_):
                pass

        Harness(None, ("127.0.0.1", 1), SimpleNamespace(server_port=1))
        head, body = output.getvalue().split(b"\r\n\r\n", 1)
        return int(head.split()[1]), json.loads(body)

    def test_summary_served_only_when_present_and_succeeded(self):
        with tempfile.TemporaryDirectory() as directory, Runner(directory, "missing.json") as runner:
            run = runner.root / ID
            run.mkdir(parents=True)
            (run / "status.json").write_text(json.dumps({"run_id": ID, "state": "succeeded"}))
            path = f"/api/runs/{ID}/traffic_summary"
            self.assertEqual(self.get(directory, runner, path), (200, None))
            (run / "traffic_summary.json").write_text(json.dumps({"n_seeds": 3, "classes": []}))
            self.assertEqual(self.get(directory, runner, path), (200, {"n_seeds": 3, "classes": []}))


if __name__ == "__main__":
    unittest.main()
