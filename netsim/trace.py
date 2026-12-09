"""Directed, regularly sampled power gain and offline trace generation."""

import csv
import json
import math
from pathlib import Path

from .scenario import canonical, digest

HEADER = ["time_ns", "tx_id", "rx_id", "carrier_id", "gain_db", "link_status"]
GAIN = "10log10(power_gain_at_isotropic_antenna_reference_planes)"


def trajectory(s):
    result = {key: s[key] for key in ("duration_ns", "cells", "ues", "carrier")}
    if s.get("obstacles"):
        result["obstacles"] = s["obstacles"]
    return result


def route_hash(s):
    import hashlib
    return hashlib.sha256(canonical(trajectory(s)).encode()).hexdigest()


def times(duration, step):
    yield from range(0, duration, step)
    yield duration


def check_trace(s):
    channel = s["channel"]
    path = Path(channel["csv"]).resolve()
    manifest_path = Path(channel["manifest"]).resolve()
    manifest = json.loads(manifest_path.read_text())
    if (manifest.get("schema_version") != 1 or manifest.get("carrier") != s["carrier"]
            or manifest.get("trajectory_sha256") != route_hash(s)
            or manifest.get("csv_sha256") != digest(path) or manifest.get("time_origin_ns") != 0
            or manifest.get("gain_definition") != GAIN or manifest.get("direction") != "downlink"
            or manifest.get("uplink") != "reciprocal"):
        raise ValueError("Trace manifest does not match scenario or CSV")
    step = manifest.get("interval_ns")
    if type(step) is not int or step <= 0:
        raise ValueError("Invalid trace interval")
    links = {(cell["id"], ue["id"]) for cell in s["cells"] for ue in s["ues"]}
    seen = {link: 0 for link in links}
    duration = s["duration_ns"]
    with path.open(newline="") as stream:
        reader = csv.reader(stream)
        if next(reader, None) != HEADER:
            raise ValueError("Invalid trace header")
        for time, tx, rx, carrier, gain, status in reader:
            link = (tx, rx)
            if link not in links or carrier != s["carrier"]["id"]:
                raise ValueError("Unexpected trace link or carrier")
            index = seen[link]
            if index and (index - 1) * step >= duration:
                raise ValueError("Extra trace samples")
            if int(time) != min(index * step, duration):
                raise ValueError("Missing, duplicate or unordered trace sample")
            if status == "ok":
                if not math.isfinite(float(gain)):
                    raise ValueError("Nonfinite trace gain")
            elif status != "no_path" or gain:
                raise ValueError("Invalid trace status or gain")
            seen[link] += 1
    if any(count != (duration + step - 1) // step + 1 for count in seen.values()):
        raise ValueError("Incomplete trace coverage")
    channel.update(csv=str(path), manifest=str(manifest_path))


def generate(s, output, interval_ns, scene_path=None, *, seed=17, depth=None,
             samples=100000, reflection=False, transmission=None, diffuse=False,
             diffraction=False):
    """Generate a gain trace for the selected channel, or an explicit Mitsuba scene."""
    if interval_ns <= 0:
        raise ValueError("Sample interval must be positive")
    carrier = s["carrier"]
    frequency = carrier["frequency_hz"]
    channel = s["channel"]
    kind = "sionna" if scene_path else channel["type"]
    if kind in ("builtin", "trace"):
        kind = "obstacle" if s.get("obstacles") else "friis"
    if depth is None:
        depth = channel.get("depth", 2)
    if transmission is None:
        transmission = channel.get("transmission", False)
    resolution = channel.get("resolution", 24)
    if kind != "sionna" and (diffuse or diffraction):
        raise ValueError("Diffuse reflection and diffraction require Sionna RT")
    if kind == "friis" and (reflection or (transmission and channel["type"] == "builtin")):
        raise ValueError("Material effects require a scene or obstacles")
    if kind == "obstacle" and depth not in (0, 1, 2):
        raise ValueError("Obstacle reflection depth must be between 0 and 2")
    obstacle_model = None
    if kind == "obstacle":
        from .obstacles import Propagation
        obstacle_model = Propagation(s["obstacles"], frequency, depth=depth,
                                     resolution=resolution, transmission=transmission,
                                     absorption=True)
    if kind == "sionna" and not scene_path:
        from .obstacle_scene import scene_file
        with scene_file(s) as generated_scene:
            return generate(s, output, interval_ns, generated_scene, seed=seed, depth=depth,
                            samples=samples, reflection=depth > 0, transmission=transmission,
                            diffuse=diffuse, diffraction=diffraction)
    if obstacle_model:
        face_count = len(obstacle_model.faces)
        work = ((s["duration_ns"] + interval_ns - 1) // interval_ns + 1)
        work *= len(s["cells"]) * len(s["ues"])
        work *= max(len(s["obstacles"]), sum(face_count ** level for level in range(1, depth + 1)))
        if work > 10_000_000:
            raise ValueError("Obstacle propagation exceeds 10,000,000 reflected-path checks")
    settings = dict(seed=seed, max_depth=depth, samples_per_src=samples,
                    specular_reflection=reflection, refraction=transmission,
                    diffuse_reflection=diffuse, diffraction=diffraction, los=True)
    manifest = dict(schema_version=1, carrier=carrier, time_origin_ns=0,
                    interval_ns=interval_ns, direction="downlink", uplink="reciprocal",
                    gain_definition=GAIN, trajectory_sha256=route_hash(s))
    if scene_path:
        try:
            import numpy as np
            from importlib.metadata import version
            from sionna.rt import PathSolver, PlanarArray, Receiver, Transmitter, load_scene
        except ImportError as error:
            raise ValueError("Install Sionna RT with make propagation before using this model") from error

        scene = load_scene(str(scene_path))
        scene.frequency = frequency
        scene.tx_array = scene.rx_array = PlanarArray(
            num_rows=1, num_cols=1, pattern="iso", polarization="V")
        for cell in s["cells"]:
            scene.add(Transmitter(name=cell["id"], position=cell["position_m"]))
        for ue in s["ues"]:
            scene.add(Receiver(name=ue["id"], position=ue["position_m"]))
        solver = PathSolver()
        n = 128
        offsets = ((np.arange(n) + 0.5) / n - 0.5) * carrier["bandwidth_hz"]
        scene_path = Path(scene_path).resolve()
        manifest.update(provider="sionna-rt", version=version("sionna-rt"),
                        scene_sha256=digest(scene_path), solver=settings,
                        averaging="mean(abs(CFR)**2) at 128 equal-bandwidth midpoint frequencies")

    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    path = output / "gain.csv"
    with path.open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(HEADER)
        for time in times(s["duration_ns"], interval_ns):
            positions = [
                [p + v * time / 10**9 for p, v in zip(ue["position_m"], ue["velocity_mps"])]
                for ue in s["ues"]
            ]
            if scene_path:
                for ue, pos in zip(s["ues"], positions):
                    scene.get(ue["id"]).position = pos
                paths = solver(scene, **settings)
                cfr = paths.cfr(frequencies=offsets, normalize=False, normalize_delays=False, out_type="numpy")
                powers = np.mean(abs(cfr[:, 0, :, 0, 0, :]) ** 2, axis=-1)
                _, delays = paths.cir(normalize_delays=False, out_type="numpy")
            for ci, cell in enumerate(s["cells"]):
                for ui, ue in enumerate(s["ues"]):
                    if scene_path:
                        power = float(powers[ui, ci])
                        detected = (delays[ui, ci, :] >= 0).any()
                        if detected and (not math.isfinite(power) or power <= 0):
                            raise ValueError("Detected path has invalid effective power")
                    elif obstacle_model:
                        result = obstacle_model.link(cell["position_m"], positions[ui])
                        power = result["gain"]
                        detected = math.isfinite(power) and power > 0
                    else:
                        distance = math.dist(cell["position_m"], positions[ui])
                        if distance == 0:
                            raise ValueError("Friis requires nonzero link distance")
                        power = (299792458 / (4 * math.pi * frequency * distance)) ** 2
                        detected = True
                    # With beams on, native/Beam.h supplies the gNB antenna gain instead.
                    if (detected and channel["type"] in ("friis", "obstacle", "sionna")
                            and s.get("beam", {}).get("model", "none") == "none"):
                        power *= 10 ** (cell.get("antenna_gain_dbi", 0) / 10)
                    writer.writerow([time, cell["id"], ue["id"], carrier["id"],
                                     10 * math.log10(power) if detected else "",
                                     "ok" if detected else "no_path"])
    if not scene_path:
        manifest.update(provider=kind, scene_sha256=None,
                        averaging="obstacle model" if obstacle_model else "free-space power gain")
        if obstacle_model:
            manifest["solver"] = dict(depth=depth, resolution=resolution, transmission=transmission)
    manifest["csv_sha256"] = digest(path)
    (output / "manifest.json").write_text(canonical(manifest))
    return path
