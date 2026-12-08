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
DEFAULT_INTERFERENCE_W = 7.421385111344156e-15
DEFAULT_RICIAN_K_DB = 6.0
METRICS = {"packets_sent": ("packetSent:count", "packet"),
           "packets_received": ("packetReceived:count", "packet"),
           "packet_delay": ("endToEndDelay:vector", "s"),
           "serving_cell": ("servingCell:vector", "cell_id"),
           "serving_sinr": ("rcvdSinrDl:vector", "dB"),
           "received_power": ("traceReceivedPower", "dBm"), **INTERFERENCE_METRICS}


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
    if type(value) not in (int, float) or not low <= value <= high:
        raise ValueError(f"Expected number in [{low}, {high}], got {value!r}")


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}", value):
        raise ValueError(f"Invalid identifier: {value!r}")


def resolve(scenario):
    s = fields(copy.deepcopy(scenario), {
        "traffic": {}, "association": "fixed", "channel": {"type": "builtin"},
        "interference": {"model": "native"},
        "metrics": ["packets_sent", "packets_received", "packet_delay"],
    }, ("schema_version", "duration_ns", "seeds", "carrier", "cells", "ues"))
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
            node = fields(node, {} if group == "cells" else {"velocity_mps": [0, 0, 0]},
                          ("id", "position_m") + (("serving_cell",) if group == "ues" else ()))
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
            if group == "ues":
                if node["serving_cell"] not in [c["id"] for c in s["cells"]]:
                    raise ValueError("Unknown serving cell")
                for position, velocity in zip(node["position_m"], node["velocity_mps"]):
                    number(position + velocity * s["duration_ns"] / 1e9, -1000000, 1000000)
    if s["association"] not in ("fixed", "handover"):
        raise ValueError("Unknown association model")
    if s["association"] == "handover":
        if len(s["cells"]) != 2 or not any(any(ue["velocity_mps"]) for ue in s["ues"]):
            raise ValueError("Handover requires two cells and a moving UE")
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
    channel = s["channel"]
    if not isinstance(channel, dict):
        raise ValueError("Expected channel selection")
    if channel.get("type") == "builtin":
        fields(channel, {}, ("type",))
    elif channel.get("type") == "trace":
        s["channel"] = fields(channel, {"no_path_floor_db": -300}, ("type", "csv", "manifest"))
        number(s["channel"]["no_path_floor_db"], -1000, -100)
        from .trace import check_trace
        check_trace(s)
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
    return s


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
        f"*.server.numApps = {len(s['ues'])}",
    ]
    if handover:
        lines.extend(["*.gnb[*].numX2Apps = 1",
                      "*.gnb[*].x2App[*].server.localPort = 5000",
                      '*.gnb[0].x2App[0].client.connectAddress = "gnb[1]%x2ppp0"',
                      '*.gnb[1].x2App[0].client.connectAddress = "gnb[0]%x2ppp0"'])
    if s["channel"]["type"] == "trace":
        lines += ["**.shadowing = false", "**.fading = false", "**.antennaGainUe = 0dBi",
                  "**.antennGainEnB = 0dBi", "**.antennGainMicro = 0dBi", "**.cable_loss = 0dB",
                  "**.d2d_interference = false"]
    for name, nodes in (("gnb", s["cells"]), ("ue", s["ues"])):
        for i, node in enumerate(nodes):
            prefix = f"*.{name}[{i}]"
            lines += [f"{prefix}.mobility.initial{axis} = {value}m"
                      for axis, value in zip("XYZ", node["position_m"])]
            if name == "gnb":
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
                          f"{prefix}.nrMacCellId = {cell}", f"{prefix}.nrMasterId = {cell}",
                          f"{prefix}.numApps = 1", f'{prefix}.app[0].typename = "UdpSink"',
                          f"{prefix}.app[0].localPort = 3000"])
            app = f"*.server.app[{i}]"
            lines.extend([f'{app}.typename = "UdpBasicApp"', f'{app}.destAddresses = "ue[{i}]"',
                          f"{app}.destPort = 3000", f"{app}.messageLength = {t['packet_bytes']}B",
                          f"{app}.sendInterval = {seconds(t['interval_ns'])}",
                          f"{app}.startTime = {seconds(t['start_ns'])}",
                          f"{app}.stopTime = {seconds(t['stop_ns'])}"])
    return "\n".join(lines) + "\n"
