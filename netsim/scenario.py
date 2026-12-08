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
ARRIVALS = ("periodic", "poisson", "full_buffer", "uniform", "beta")
TRAFFIC_PROFILES = {
    name: dict(direction=direction, arrival="poisson", packet_bytes=size, interval_ns=interval,
               random_phase=name != "custom", deadline_ns=deadline)
    for name, direction, size, interval, deadline in (
        ("custom", "downlink", 512, 20_000_000, None),
        ("embb", "downlink", 1400, 20_000_000, None),
        ("urllc", "downlink", 32, 1_000_000, 1_000_000),
        ("mmtc", "uplink", 100, 2_000_000_000, None))
}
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


def resolve_traffic(traffic, ue_count, duration):
    """Expand profiles into traffic groups. A single object covers every UE."""
    if isinstance(traffic, dict):
        # Scenarios written before traffic groups existed rely on periodic arrivals.
        legacy = {} if "profile" in traffic else {"arrival": "periodic"}
        traffic = [{"name": "default", "ue_count": ue_count} | legacy | traffic]
    if not isinstance(traffic, list) or not traffic:
        raise ValueError("Expected a traffic object or a list of traffic groups")
    groups = []
    for group in traffic:
        profile = group.get("profile", "custom") if isinstance(group, dict) else None
        if not isinstance(profile, str) or profile not in TRAFFIC_PROFILES:
            raise ValueError("Unknown traffic profile")
        defaults = TRAFFIC_PROFILES[profile] | {
            "profile": profile, "start_ns": min(100_000_000, duration // 2), "stop_ns": duration}
        if profile == "custom":
            defaults["interval_ns"] = min(defaults["interval_ns"], duration)
        g = fields(group, defaults, ("name", "ue_count"))
        identifier(g["name"])
        try:
            integer(g["ue_count"], 1, ue_count)
            integer(g["packet_bytes"], 1, 1400)
            if g["arrival"] not in ARRIVALS:
                raise ValueError("Unknown arrival process")
            # Only periodic and Poisson arrivals use the interval.
            integer(g["interval_ns"], 1, duration if g["arrival"] in ("periodic", "poisson") else 2**63 - 1)
            integer(g["start_ns"], 0, duration - 1)
            integer(g["stop_ns"], g["start_ns"] + 1, duration)
            if g["deadline_ns"] is not None:
                integer(g["deadline_ns"], 1, duration)
            if g["direction"] not in ("downlink", "uplink", "both"):
                raise ValueError("Unknown direction")
            if type(g["random_phase"]) is not bool:
                raise ValueError("random_phase must be true or false")
        except ValueError as error:
            raise ValueError(f"Traffic group {g['name']}: {error}") from None
        groups.append(g)
    if len({g["name"] for g in groups}) != len(groups):
        raise ValueError("Duplicate traffic group name")
    total = sum(g["ue_count"] for g in groups)
    if total != ue_count:
        raise ValueError(f"Traffic groups cover {total} UEs, but the scenario has {ue_count}")
    return groups


def directions(group):
    return ("downlink", "uplink") if group["direction"] == "both" else (group["direction"],)


def flows(s):
    """List the UDP flows. Groups claim UEs in order, and a flow's position is its server app index."""
    groups = [group for group in s["traffic"] for _ in range(group["ue_count"])]
    return [{"ue": ue, "app": app, "direction": direction, "group": group}
            for ue, group in enumerate(groups) for app, direction in enumerate(directions(group))]


def resolve(scenario):
    s = fields(copy.deepcopy(scenario), {
        "traffic": {}, "association": "fixed", "scheduler": "maxci", "channel": {"type": "builtin"},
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
    if s["scheduler"] not in ("maxci", "pf"):
        raise ValueError("Unknown scheduler")
    if s["association"] == "handover":
        if len(s["cells"]) != 2 or not any(any(ue["velocity_mps"]) for ue in s["ues"]):
            raise ValueError("Handover requires two cells and a moving UE")
    s["traffic"] = resolve_traffic(s["traffic"], len(s["ues"]), s["duration_ns"])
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
    traffic = flows(s)
    groups = {flow["ue"]: flow["group"] for flow in traffic}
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
        f"*.server.numApps = {len(traffic)}",
    ]
    if any(t["random_phase"] or t["arrival"] in ("poisson", "uniform", "beta") for t in s["traffic"]):
        # Random traffic gets its own stream. UdpBasicApp draws a number per packet even for fixed
        # traffic, so moving it there as well would change the results of existing scenarios.
        lines += ["num-rngs = 2", f"seed-0-mt = {seed}", f"seed-1-mt = {2**31 + seed}",
                  "*.server.app[*].rng-0 = 1", "*.ue[*].app[*].rng-0 = 1"]
    if s["scheduler"] == "pf":
        lines += [f'**.mac.schedulingDiscipline{link} = "PF"' for link in ("Dl", "Ul")]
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
                          f"{prefix}.numApps = {len(directions(groups[i]))}"])
    for i, flow in enumerate(traffic):
        t = flow["group"]
        app, sink, target = f"*.server.app[{i}]", f"*.ue[{flow['ue']}].app[{flow['app']}]", f"ue[{flow['ue']}]"
        if flow["direction"] == "uplink":
            app, sink, target = sink, app, "server"
        interval_ns, window_ns = t["interval_ns"], t["stop_ns"] - t["start_ns"]
        if t["arrival"] == "full_buffer":
            # Offer 8 bit/s/Hz per flow, above the single-layer 256-QAM peak, so the queue never empties.
            interval_ns = max(1, t["packet_bytes"] * 10**9 // carrier["bandwidth_hz"])
        interval, start = seconds(interval_ns), seconds(t["start_ns"])
        if t["arrival"] in ("uniform", "beta"):
            # 3GPP TR 37.868: each device sends once in the window. The interval prevents a second packet.
            draw = "uniform(0, 1)" if t["arrival"] == "uniform" else "beta(3, 4)"
            interval, start = seconds(window_ns), f"{start} + {seconds(window_ns)} * {draw}"
        elif t["random_phase"]:
            # UdpBasicApp rejects a start after its stop time.
            start = f"uniform({start}, {seconds(t['start_ns'] + min(interval_ns, window_ns))})"
        if t["arrival"] == "poisson":
            interval = f"exponential({interval})"
        lines.extend([f'{sink}.typename = "UdpSink"', f"{sink}.localPort = {3000 + i}",
                      f'{app}.typename = "UdpBasicApp"', f'{app}.destAddresses = "{target}"',
                      f"{app}.destPort = {3000 + i}", f"{app}.messageLength = {t['packet_bytes']}B",
                      f"{app}.sendInterval = {interval}", f"{app}.startTime = {start}",
                      f"{app}.stopTime = {seconds(t['stop_ns'])}"])
    return "\n".join(lines) + "\n"
