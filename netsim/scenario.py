"""Schema v1 and its Simu5G configuration adapter."""

import copy
import hashlib
import json
import math
import re
import sys
from pathlib import Path

MODEL = Path(__file__).with_name("model")
INTERFERENCE_MODELS = ("native", "constant", "aggregate", "overlap", "rayleigh", "rician")
INTERFERENCE_METRICS = {
    "interference_power": ("dataInterferencePower", "W/RB"),
    "data_sinr": ("dataSinr", "dB"),
}
BEAM_MODELS = ("none", "ideal", "codebook", "sweep")
BEAM_METRICS = {"beam_gain": ("beamGain", "dB"), "beam_index": ("beamIndex", "index")}
DEFAULT_INTERFERENCE_W = 7.421385111344156e-15
DEFAULT_RICIAN_K_DB = 6.0
METRICS = {"packets_sent": ("packetSent:count", "packet"),
           "packets_received": ("packetReceived:count", "packet"),
           "packet_delay": ("endToEndDelay:vector", "s"),
           "serving_cell": ("servingCell:vector", "cell_id"),
           "serving_sinr": ("rcvdSinrDl:vector", "dB"),
           "received_power": ("traceReceivedPower", "dBm"), **INTERFERENCE_METRICS, **BEAM_METRICS}


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n"


def seconds(ns):
    return f"{ns // 10**9}.{ns % 10**9:09d}s"


def fields(record, defaults, required=()):
    if not isinstance(record, dict) or set(record) - (set(defaults) | set(required)):
        raise ValueError("Unexpected scenario fields")
    if set(required) - record.keys():
        raise ValueError(f"Missing fields: {set(required) - record.keys()}")
    return defaults | record


def integer(value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"Expected integer in [{low}, {high}], got {value!r}")


def number(value, low, high):
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f"Expected number in [{low}, {high}], got {value!r}")


def _validate_topology(topology):
    from .topology import TEMPLATES
    if not isinstance(topology, dict):
        raise ValueError("topology must be an object")
    extra = set(topology) - {"template", "params", "layout"}
    if extra:
        raise ValueError("Unexpected topology fields")
    template = topology.get("template")
    if template != "custom" and template not in TEMPLATES:
        raise ValueError(f"Unknown topology template: {template!r}")
    if "params" in topology and not isinstance(topology["params"], dict):
        raise ValueError("topology.params must be an object")
    if "layout" in topology:
        layout = topology["layout"]
        if not isinstance(layout, dict) or set(layout) - {"roads", "buildings"}:
            raise ValueError("Invalid topology.layout")
        for road in layout.get("roads", []):
            if not isinstance(road, dict) or not isinstance(road.get("points_m"), list) or len(road["points_m"]) < 2:
                raise ValueError("Invalid road overlay")
            for pt in road["points_m"]:
                if not isinstance(pt, list) or len(pt) != 2:
                    raise ValueError("Road point requires two coordinates")
                for coord in pt:
                    number(coord, -1_000_000, 1_000_000)
            if "width_m" in road:
                number(road["width_m"], 0.1, 1000)
        for building in layout.get("buildings", []):
            if not isinstance(building, dict) or not {"x_m", "y_m", "width_m", "height_m"} <= building.keys():
                raise ValueError("Invalid building overlay")
            number(building["x_m"], -1_000_000, 1_000_000)
            number(building["y_m"], -1_000_000, 1_000_000)
            number(building["width_m"], 0.1, 1_000_000)
            number(building["height_m"], 0.1, 1_000_000)


def _validate_x2_links(links, cell_ids):
    if not isinstance(links, list):
        raise ValueError("x2_links must be a list")
    seen = set()
    for pair in links:
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError("Each X2 link must be a [cell_a, cell_b] pair")
        a, b = pair
        if a not in cell_ids or b not in cell_ids:
            raise ValueError(f"X2 link references unknown cell: {pair!r}")
        if a == b:
            raise ValueError(f"X2 self-link is not allowed: {a!r}")
        edge = frozenset((a, b))
        if edge in seen:
            raise ValueError(f"Duplicate X2 link: {pair!r}")
        seen.add(edge)


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}", value):
        raise ValueError(f"Invalid identifier: {value!r}")


def resolve(scenario):
    from .topology import CELL_CLASSES
    s = fields(copy.deepcopy(scenario), {
        "traffic": {}, "traffic_groups": None, "warmup_s": 0, "association": "fixed",
        "scheduler": "maxci", "channel": None, "obstacles": [],
        "interference": {"model": "native"}, "beam": {"model": "none"},
        "topology": None, "x2_links": None,
        "metrics": list(METRICS),
    }, ("schema_version", "duration_ns", "seeds", "carrier", "cells", "ues"))
    for optional_key in ("traffic_groups", "topology", "x2_links"):
        if s[optional_key] is None:
            s.pop(optional_key)
    integer(s["schema_version"], 1, 1)
    integer(s["duration_ns"], 2, 9 * 10**18)
    if not isinstance(s["seeds"], list) or not s["seeds"]:
        raise ValueError("At least one seed is required")
    for seed in s["seeds"]:
        integer(seed, 0, 2**31 - 1)
    if len(set(s["seeds"])) != len(s["seeds"]):
        raise ValueError("Duplicate seed")
    c = fields(s["carrier"], {}, ("id", "frequency_hz", "bandwidth_hz"))
    identifier(c["id"])
    integer(c["frequency_hz"], 400_000_000, 6_000_000_000)
    integer(c["bandwidth_hz"], 180_000, 49_140_000)
    if c["bandwidth_hz"] % 180_000:
        raise ValueError("Bandwidth must be a multiple of 180 kHz")
    ids = set()
    for group in ("cells", "ues"):
        nodes = s[group]
        if not isinstance(nodes, list) or not 1 <= len(nodes) <= 1000:
            raise ValueError(f"Expected 1–1000 {group}")
        for index, node in enumerate(nodes):
            if group == "cells":
                node = fields(node, {"cell_class": None, "tx_power_dbm": None, "antenna_gain_dbi": None},
                              ("id", "position_m"))
                cell_class = node["cell_class"]
                if cell_class is not None:
                    if cell_class not in CELL_CLASSES:
                        raise ValueError(f"Unknown cell class: {cell_class!r}")
                    spec = CELL_CLASSES[cell_class]
                    if node["tx_power_dbm"] is None:
                        node["tx_power_dbm"] = spec["tx_power_dbm"]
                    if node["antenna_gain_dbi"] is None:
                        node["antenna_gain_dbi"] = spec["antenna_gain_dbi"]
                for opt in ("cell_class", "tx_power_dbm", "antenna_gain_dbi"):
                    if node[opt] is None:
                        node.pop(opt)
                if "tx_power_dbm" in node:
                    number(node["tx_power_dbm"], -10, 60)
                if "antenna_gain_dbi" in node:
                    number(node["antenna_gain_dbi"], -10, 30)
            else:
                node = fields(node, {"velocity_mps": [0, 0, 0]}, ("id", "position_m", "serving_cell"))
            nodes[index] = node
            identifier(node["id"])
            if node["id"] in ids:
                raise ValueError("Duplicate entity ID")
            ids.add(node["id"])
            for key in ("position_m", "velocity_mps"):
                if key not in node:
                    continue
                if not isinstance(node[key], list) or len(node[key]) != 3:
                    raise ValueError(f"{key} requires three coordinates")
                for coordinate in node[key]:
                    number(coordinate, -1000000, 1000000)
            if group == "cells" and node["position_m"][2] < 0:
                raise ValueError("Cell height must be nonnegative")
            if group == "ues":
                if node["serving_cell"] not in [c["id"] for c in s["cells"]]:
                    raise ValueError("Unknown serving cell")
                for position, velocity in zip(node["position_m"], node["velocity_mps"]):
                    number(position + velocity * s["duration_ns"] / 1e9, -1000000, 1000000)
    from .obstacles import validate as validate_obstacles
    s["obstacles"] = validate_obstacles(s["obstacles"], ids)
    cell_positions = [c["position_m"] for c in s["cells"]]
    for i in range(len(cell_positions)):
        for j in range(i + 1, len(cell_positions)):
            if math.dist(cell_positions[i], cell_positions[j]) == 0:
                raise ValueError("Cells must not share identical 3D coordinates")
    if "topology" in s:
        _validate_topology(s["topology"])
    if "x2_links" in s:
        _validate_x2_links(s["x2_links"], {c["id"] for c in s["cells"]})
    if s["association"] not in ("fixed", "handover"):
        raise ValueError("Unknown association model")
    if s["scheduler"] not in ("maxci", "pf"):
        raise ValueError("Unknown scheduler")
    if s["association"] == "handover":
        if len(s["cells"]) < 2 or not any(any(ue["velocity_mps"]) for ue in s["ues"]):
            raise ValueError("Handover requires at least two cells and a moving UE")
        if "x2_links" in s and not s["x2_links"]:
            raise ValueError("Handover requires at least one X2 link")
    t = s["traffic"] = fields(s["traffic"], {
        "packet_bytes": 512, "interval_ns": min(20_000_000, s["duration_ns"]),
        "start_ns": min(100_000_000, s["duration_ns"] // 2), "stop_ns": s["duration_ns"],
    })
    integer(t["packet_bytes"], 1, 1400)
    integer(t["interval_ns"], 1, s["duration_ns"])
    integer(t["start_ns"], 0, s["duration_ns"] - 1)
    integer(t["stop_ns"], t["start_ns"] + 1, s["duration_ns"])
    if not isinstance(s["metrics"], list) or any(not isinstance(m, str) or m not in METRICS for m in s["metrics"]):
        raise ValueError("Unknown requested metric")
    if s["channel"] is None:
        s["channel"] = {"type": "obstacle" if s["obstacles"] else "builtin"}
    channel = s["channel"]
    if not isinstance(channel, dict):
        raise ValueError("Expected channel selection")
    if channel.get("type") == "builtin":
        if s["obstacles"]:
            raise ValueError("Use the obstacle-aware channel, Sionna RT or a matching trace with obstacles")
        fields(channel, {}, ("type",))
        if "metrics" not in scenario:
            s["metrics"].remove("received_power")
    elif channel.get("type") == "trace":
        s["channel"] = fields(channel, {"no_path_floor_db": -300}, ("type", "csv", "manifest"))
        number(s["channel"]["no_path_floor_db"], -1000, -100)
        from .trace import check_trace
        check_trace(s)
    elif channel.get("type") in ("friis", "obstacle", "sionna"):
        kind = channel["type"]
        if kind == "friis" and s["obstacles"]:
            raise ValueError("Friis channel does not support obstacles")
        s["channel"] = fields(channel, {
            "interval_ns": min(100_000_000, s["duration_ns"]), "depth": 1, "resolution": 24,
            "transmission": True, "no_path_floor_db": -300,
        }, ("type",))
        integer(s["channel"]["interval_ns"], 1, s["duration_ns"])
        if ((s["duration_ns"] + s["channel"]["interval_ns"] - 1)
                // s["channel"]["interval_ns"] + 1) * len(s["cells"]) * len(s["ues"]) > 1_000_000:
            raise ValueError("Channel trace exceeds 1,000,000 link samples")
        integer(s["channel"]["depth"], 0, 2)
        integer(s["channel"]["resolution"], 8, 64)
        if type(s["channel"]["transmission"]) is not bool:
            raise ValueError("channel.transmission must be boolean")
        number(s["channel"]["no_path_floor_db"], -1000, -100)
        if kind == "sionna":
            from .obstacle_scene import itu_material
            for obstacle in s["obstacles"]:
                itu_material(obstacle)
    else:
        raise ValueError("Unknown channel selection")
    interference = s["interference"]
    if not isinstance(interference, dict) or interference.get("model") not in INTERFERENCE_MODELS:
        raise ValueError("Unknown interference model")
    model = interference["model"]
    if model == "constant":
        interference = fields(interference, {"constant_w": DEFAULT_INTERFERENCE_W}, ("model",))
        number(interference["constant_w"], 0, sys.float_info.max)
    elif model == "rician":
        interference = fields(interference, {"k_db": DEFAULT_RICIAN_K_DB}, ("model",))
        # Keep both 2K and the normalization denominator representable as doubles.
        max_k_db = 10 * math.log10(sys.float_info.max / 4)
        number(interference["k_db"], -sys.float_info.max, max_k_db)
    else:
        interference = fields(interference, {}, ("model",))
    s["interference"] = interference
    beam = s["beam"]
    if not isinstance(beam, dict) or beam.get("model") not in BEAM_MODELS:
        raise ValueError("Unknown beam model")
    if beam["model"] != "none":
        beam = fields(beam, {"rows": 8, "cols": 8, "beams": 16, "boresight_deg": {},
                             "sweep_period_ns": min(20_000_000, s["duration_ns"])}, ("model",))
        integer(beam["rows"], 1, 64)
        integer(beam["cols"], 1, 64)
        integer(beam["beams"], 1, 256)
        integer(beam["sweep_period_ns"], 1, s["duration_ns"])
        if not isinstance(beam["boresight_deg"], dict) or beam["boresight_deg"].keys() - {c["id"] for c in s["cells"]}:
            raise ValueError("boresight_deg must map cell IDs to angles")
        for angle in beam["boresight_deg"].values():
            number(angle, -360, 360)
    else:
        beam = fields(beam, {}, ("model",))
        if "metrics" not in scenario:
            s["metrics"] = [m for m in s["metrics"] if m not in BEAM_METRICS]
    s["beam"] = beam
    if beam["model"] == "sweep" and beam_overhead(s) > 1:
        raise ValueError("The beam sweep needs more resources than the carrier has. "
                         "Raise sweep_period_ns or lower beams or rows")

    number(s["warmup_s"], 0, s["duration_ns"] / 1e9)
    from .traffic import expand
    expand(s)
    return s


def beam_overhead(s):
    bands = s["carrier"]["bandwidth_hz"] // 180_000
    return s["beam"]["beams"] * s["beam"]["rows"] * 4 * min(20, bands) / (14 * s["beam"]["sweep_period_ns"] / 1e6 * bands)


def ini(s, seed):
    carrier = s["carrier"]
    t = s["traffic"]
    cells = {cell["id"]: i + 1 for i, cell in enumerate(s["cells"])}
    handover = s["association"] == "handover"
    flag = str(handover).lower()
    bands = carrier["bandwidth_hz"] // 180_000
    lines = [
        "[General]", "network = Reference", "simtime-resolution = ns",
        f"sim-time-limit = {seconds(s['duration_ns'])}", f"seed-set = {seed}",
        'output-scalar-file = native.sca', 'output-vector-file = native.vec',
        "**.vector-recording = true",
        "**.servingCell.result-recording-modes = +vector",
        "**.rcvdSinrDl.result-recording-modes = +vector",
        f"*.numCells = {len(cells)}", f"*.numUes = {len(s['ues'])}",
        "*.carrierAggregation.numComponentCarriers = 1",
        f"*.carrierAggregation.componentCarrier[0].carrierFrequency = {carrier['frequency_hz']}Hz",
        f"*.carrierAggregation.componentCarrier[0].numBands = {bands}",
        f"**.numBands = {bands}", "**.mobility.initFromDisplayString = false",
        "**.mobility.constraintAreaMinX = -1000000m", "**.mobility.constraintAreaMaxX = 1000000m",
        "**.mobility.constraintAreaMinY = -1000000m", "**.mobility.constraintAreaMaxY = 1000000m",
        "**.mobility.constraintAreaMinZ = -1000000m", "**.mobility.constraintAreaMaxZ = 1000000m",
        f"*.handoverEnabled = {flag}", f"**.enableHandover = {flag}",
        "**.dynamicCellAssociation = false", "**.collectSinrStatistics = true",
        "**.bgCell_interference = false", "**.extCell_interference = false",
        "**.downlink_interference = true", "**.uplink_interference = true",
    ]
    if s["scheduler"] == "pf":
        lines += [f'**.mac.schedulingDiscipline{link} = "PF"' for link in ("Dl", "Ul")]
    if handover:
        from .topology import derive_x2_links
        cell_index = {cell["id"]: i for i, cell in enumerate(s["cells"])}
        links = s.get("x2_links") or derive_x2_links(s["cells"])
        neighbors = [[] for _ in s["cells"]]
        for a, b in links:
            ia, ib = cell_index[a], cell_index[b]
            neighbors[ia].append(ib)
            neighbors[ib].append(ia)
        for adj in neighbors:
            adj.sort()
        for i, adj in enumerate(neighbors):
            lines.append(f"*.gnb[{i}].numX2Apps = {len(adj)}")
            for k, j in enumerate(adj):
                peer_gate = i if i < j else i - 1
                peer_app = neighbors[j].index(i)
                lines.append(f"*.gnb[{i}].x2App[{k}].server.localPort = {5000 + k}")
                lines.append(f'*.gnb[{i}].x2App[{k}].client.connectAddress = "gnb[{j}]%x2ppp{peer_gate}"')
                lines.append(f"*.gnb[{i}].x2App[{k}].client.connectPort = {5000 + peer_app}")
    if s["channel"]["type"] != "builtin":
        lines += ["**.shadowing = false", "**.fading = false", "**.antennaGainUe = 0dBi",
                  "**.antennGainEnB = 0dBi", "**.antennGainMicro = 0dBi", "**.cable_loss = 0dB",
                  "**.d2d_interference = false"]
    for name, nodes in (("gnb", s["cells"]), ("ue", s["ues"])):
        for i, node in enumerate(nodes):
            prefix = f"*.{name}[{i}]"
            lines += [f"{prefix}.mobility.initial{axis} = {value}m"
                      for axis, value in zip("XYZ", node["position_m"])]
            if name == "gnb":
                if "tx_power_dbm" in node:
                    power_param = "txPower" if s["channel"]["type"] == "builtin" else "eNodeBTxPower"
                    lines.append(f"{prefix}.cellularNic.phy.{power_param} = {node['tx_power_dbm']}dBm")
                if "antenna_gain_dbi" in node and s["channel"]["type"] == "builtin":
                    gain_param = ("antennGainMicro" if node.get("cell_class") in ("micro", "pico", "femto")
                                  else "antennGainEnB")
                    lines.append(f"{prefix}.cellularNic.channelModel[0].{gain_param} = {node['antenna_gain_dbi']}dBi")
                continue
            vx, vy, vz = node["velocity_mps"]
            speed = math.hypot(vx, vy, vz)
            mobility = "LinearMobility" if speed else "StationaryMobility"
            lines.append(f'{prefix}.mobility.typename = "{mobility}"')
            if speed:
                heading = math.degrees(math.atan2(vy, vx))
                elevation = math.degrees(math.atan2(vz, math.hypot(vx, vy)))
                lines.extend([f"{prefix}.mobility.speed = {speed}mps",
                              f"{prefix}.mobility.initialMovementHeading = {heading}deg",
                              f"{prefix}.mobility.initialMovementElevation = {elevation}deg"])
            cell = cells[node["serving_cell"]]
            lines.extend([f"{prefix}.macCellId = 0", f"{prefix}.masterId = 0",
                          f"{prefix}.nrMacCellId = {cell}", f"{prefix}.nrMasterId = {cell}"])
    from .traffic import application_ini
    lines.extend(application_ini(s))
    return "\n".join(lines) + "\n"
