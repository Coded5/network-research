"""Local HTTP interface for the scenario builder."""

import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from .coverage import coverage
from .obstacles import MATERIALS
from .runner import TERMINAL
from .scenario import DEFAULT_INTERFERENCE_W, DEFAULT_RICIAN_K_DB, INTERFERENCE_MODELS, METRICS
from .topology import CELL_CLASSES, generate_topology, list_templates
from .traffic import ARRIVAL_FIELDS, ARRIVALS, DIRECTIONS, INTERVAL_ARRIVALS, PRESETS, PROFILES

ASSETS = Path(__file__).with_name("gui_assets")
STATIC = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/playback.js": ("playback.js", "text/javascript"),
          "/obstacles.js": ("obstacles.js", "text/javascript"),
          "/obstacles.css": ("obstacles.css", "text/css"),
          "/coverage.js": ("coverage.js", "text/javascript"),
          "/style.css": ("style.css", "text/css")}


def handler(runner, workspace):
    class Handler(BaseHTTPRequestHandler):
        def reply(self, status, body, mime="application/json"):
            data = json.dumps(body).encode() if mime == "application/json" else body
            self.send_response(status)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            self.dispatch(False)

        def do_POST(self):
            self.dispatch(True)

        def dispatch(self, write):
            host = f"127.0.0.1:{self.server.server_port}"
            if self.headers.get("Host") != host or (
                write and self.headers.get("Origin") != f"http://{host}"
            ):
                self.reply(403, {"error": "Open the GUI at its local server address."})
                return
            path = urlsplit(self.path).path
            try:
                if not write and path in STATIC:
                    name, mime = STATIC[path]
                    self.reply(200, (ASSETS / name).read_bytes(), mime)
                    return
                value = self.api(path, write)
                self.reply(200, value)
            except FileNotFoundError as error:
                self.reply(404, {"error": str(error)})
            except (ValueError, TypeError, KeyError, OSError, RuntimeError) as error:
                self.reply(400, {"error": str(error)})

        def api(self, path, write):
            if not write and path == "/api/reference":
                return {"scenario": runner.validate(json.loads((ASSETS / "reference.json").read_text())),
                        "materials": MATERIALS,
                        "metrics": list(METRICS),
                        "traffic": {"profiles": PROFILES, "directions": DIRECTIONS, "arrivals": ARRIVALS,
                                    "interval_arrivals": INTERVAL_ARRIVALS, "presets": PRESETS,
                                    "arrival_fields": {k: sorted(v) for k, v in ARRIVAL_FIELDS.items()}},
                        "interference_models": list(INTERFERENCE_MODELS),
                        "interference_defaults": {"constant_w": DEFAULT_INTERFERENCE_W, "k_db": DEFAULT_RICIAN_K_DB},
                        "cell_classes": CELL_CLASSES,
                        "templates": list_templates()}
            if not write and path == "/api/templates":
                return {"templates": list_templates(), "cell_classes": CELL_CLASSES}
            if write and (tmpl := re.fullmatch(r"/api/templates/([a-z0-9-]+)/generate", path)):
                size = int(self.headers.get("Content-Length", "0"))
                if self.headers.get_content_type() != "application/json" or not 0 < size <= 100_000:
                    raise ValueError("Expected JSON template parameters")
                params = json.loads(self.rfile.read(size))
                if not isinstance(params, dict):
                    raise ValueError("Template parameters must be a JSON object")
                return generate_topology(tmpl[1], params)
            if not write and path == "/api/runs":
                statuses = sorted(runner.root.glob("*/status.json"), key=lambda p: p.stat().st_mtime,
                                  reverse=True)
                return [json.loads(p.read_text()) for p in statuses
                        if re.fullmatch("[a-f0-9]{32}", p.parent.name)
                        and p.resolve().is_relative_to(runner.root)]
            if write and path in {"/api/runs", "/api/validate", "/api/coverage", "/api/resolve"}:
                size = int(self.headers.get("Content-Length", "0"))
                if self.headers.get_content_type() != "application/json" or not 0 < size <= 2_000_000:
                    raise ValueError("Expected a JSON scenario of at most 2 MB")
                scenario = json.loads(self.rfile.read(size))
                if path == "/api/coverage":
                    return coverage(scenario)
                channel = scenario.get("channel") if isinstance(scenario, dict) else None
                if isinstance(channel, dict) and channel.get("type") == "trace":
                    for key in ("csv", "manifest"):
                        source = (workspace / channel[key]).resolve()
                        if not source.is_relative_to(workspace):
                            raise ValueError("Trace files must be inside the workspace")
                        channel[key] = str(source)
                if path == "/api/validate":
                    runner.validate(scenario)
                    return {"valid": True}
                if path == "/api/resolve":
                    return runner.validate(scenario)
                if not runner.build_path.is_file():
                    raise ValueError("Build manifest is missing. Run make cpp first.")
                return {"run_id": runner.submit(scenario)}
            match = re.fullmatch(r"/api/runs/([a-f0-9]{32})(?:/(cancel|traffic_summary))?", path)
            if not match:
                match = re.fullmatch(r"/api/runs/([a-f0-9]{32})/(\d+)/(metrics|log)", path)
            if not match:
                raise FileNotFoundError("Unknown GUI endpoint")
            run_id, *parts = match.groups()
            run = runner.root / run_id

            def artifact(*name):
                file = (run.joinpath(*name)).resolve()
                if not file.is_relative_to(run) or not run.resolve().is_relative_to(runner.root):
                    raise ValueError("Invalid artifact path")
                return file

            artifact("status.json")
            state = runner.status(run_id)
            if write and parts == ["cancel"]:
                return runner.cancel(run_id)
            if write:
                raise ValueError("Unknown write action")
            if parts == ["traffic_summary"]:
                file = artifact("traffic_summary.json")
                return json.loads(file.read_text()) if state["state"] == "succeeded" and file.is_file() else None
            scenario = json.loads(artifact("scenario.json").read_text())
            if len(parts) == 2:
                seed, kind = parts
                if seed not in {str(seed) for seed in scenario["seeds"]}:
                    raise ValueError("Unknown seed")
                if kind == "metrics" and state["state"] != "succeeded":
                    raise ValueError("Metrics are available after a successful run")
                file = artifact(seed, "metrics.csv" if kind == "metrics" else "simulation.log")
                if kind == "log":
                    with file.open("rb") as stream:
                        stream.seek(max(0, file.stat().st_size - 64000))
                        return {"log": stream.read().decode(errors="replace")}
                return {"csv": file.read_text()}
            result = None
            if state["state"] in TERMINAL:
                artifact("manifest.json")
                result = runner.results(run_id)
            return {"status": state, "scenario": scenario, "result": result}

    return Handler


def serve(runner, port):
    with ThreadingHTTPServer(("127.0.0.1", port), handler(runner, Path.cwd().resolve())) as server:
        print(f"Open http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
