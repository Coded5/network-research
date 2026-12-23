"""UDP workload expansion shared by compilation and result processing."""

import math

DIRECTIONS = ("downlink", "uplink", "both")
# Only periodic and Poisson arrivals use interval_s.
INTERVAL_ARRIVALS = ("periodic", "poisson")
# Arrivals compiled to INET UdpBasicBurst: a flow is a repeating burst of back-to-back packets.
BURST_ARRIVALS = ("frame", "on_off", "file_session")
ARRIVALS = (*INTERVAL_ARRIVALS, "full_buffer", "uniform", "beta", *BURST_ARRIVALS)
# Optional per-arrival group fields. Required ones are listed first in the docstring of each arrival.
ARRIVAL_FIELDS = {
    "frame": {"frame_rate_hz", "frame_bytes", "frame_size_stddev_ratio", "frame_size_min_ratio",
              "frame_size_max_ratio", "jitter_stddev_s", "jitter_bound_s", "packet_spacing_s"},
    "on_off": {"on_mean_s", "off_mean_s", "interval_s", "packet_process"},
    "file_session": {"file_bytes", "reading_mean_s", "packet_spacing_s"},
}
ARRIVAL_REQUIRED = {"frame": {"frame_rate_hz", "frame_bytes"}, "on_off": {"on_mean_s", "off_mean_s", "interval_s"},
                    "file_session": {"file_bytes", "reading_mean_s"}}
# Gap between the back-to-back packets of one frame or file. UdpBasicBurst rejects zero.
DEFAULT_SPACING_S = 1e-6
SIZE_DISTRIBUTIONS = ("uniform", "normal")
# Optional per-group pass/fail requirements, evaluated when results are summarized.
TARGET_KEYS = ("delivery_ratio_min", "deadline_success_min", "delay_p99_max_s")
# The three basic classes. What each takes from the standards and what it assumes:
#   eMBB:  ITU-R M.2412 evaluates eMBB with full buffer only, and 3GPP TR 38.913 also allows FTP model 1/2/3 with
#          0.5 or 0.1 MB files. Neither defines a packet-level model, so 1400 B every 20 ms is a TEST workload.
#          The standard models are the PRESETS "eMBB full buffer" and "FTP".
#   URLLC: 32 B layer 2 PDU within 1 ms (ITU-R M.2410 section 4.10, TR 38.913 section 7.9; the 1-10^-5 success
#          probability is a requirement on the radio interface). No standard gives an arrival rate: 1 ms is assumed.
#   mMTC:  32 B layer 2 PDU, Poisson, 1 message per 2 hours per device (ITU-R M.2412 Table 5 d). The 7200 s mean
#          interval is scaled by 3600 to 2 s so that a short run sees traffic.
PROFILES = {
    "eMBB": dict(direction="downlink", payload_bytes=1400, arrival="poisson", interval_s=.02),
    "URLLC": dict(direction="downlink", payload_bytes=32, arrival="poisson", interval_s=.001, deadline_s=.001),
    "mMTC": dict(direction="uplink", payload_bytes=32, arrival="poisson", interval_s=2),
}

# Standards-based group templates. Add name, ue_count, start_s and stop_s to get a traffic group.
PRESETS = {
    # 3GPP TR 38.838 V17 clause 5.3 (VR) built on the generic model of clause 5.1.1: 30 Mbit/s at 60 fps gives a mean
    # frame of 30e6 / 60 / 8 = 62500 B; frame size SD 10.5 % and 50..150 %, jitter SD 2 ms in [-4, 4] ms are the
    # frame defaults. 10 ms is the clause 5.3 packet delay budget.
    "XR": dict(direction="downlink", payload_bytes=1400, arrival="frame", frame_rate_hz=60, frame_bytes=62500,
               deadline_s=.01),
    # TR 38.838 clause 5.4 (cloud gaming video): 8 Mbit/s at 60 fps = 16667 B frames, 15 ms packet delay budget.
    # Jitter is optional there, so it is off here.
    "video": dict(direction="downlink", payload_bytes=1400, arrival="frame", frame_rate_hz=60, frame_bytes=16667,
                  jitter_bound_s=0, deadline_s=.015),
    # Brady 1969 on-off speech (papers/Brady_1969_onoff_speech_patterns.pdf), as used by 3GPP/ITU voice models:
    # talk spurts of mean 1.0 s, silences of mean 1.35 s, one 32 B frame every 20 ms while talking.
    "voice": dict(direction="uplink", payload_bytes=32, arrival="on_off", on_mean_s=1.0, off_mean_s=1.35,
                  interval_s=.02),
    # 3GPP TR 36.814 V9.2.0 annex A.2.1.3.1, FTP model 2: 0.5 MB files and exponential reading time of mean 5 s.
    # The reading time is scaled to 1 s (5x) so that a 10 s simulation sees several files per UE.
    "FTP": dict(direction="downlink", payload_bytes=1400, arrival="file_session", file_bytes=500000,
                reading_mean_s=1),
    # ITU-R M.2412-0 Table 5 a) to c): eMBB is evaluated with a full buffer (traffic model "Full buffer", best effort).
    # Goodput is the only meaningful metric because the queue never empties.
    "eMBB full buffer": dict(direction="downlink", payload_bytes=1400, arrival="full_buffer"),
}


def check_size(group):
    """Validate the optional per-packet size distribution. payload_bytes is its mean."""
    from .scenario import integer, number
    size = group["size"]
    required = {"distribution", "min_bytes", "max_bytes"}
    if not isinstance(size, dict) or size.get("distribution") not in SIZE_DISTRIBUTIONS:
        raise ValueError(f"size.distribution must be one of {SIZE_DISTRIBUTIONS}")
    extra = {"stddev_bytes"} if size["distribution"] == "normal" else set()
    if required - size.keys() or size.keys() - (required | extra) or (extra and "stddev_bytes" not in size):
        raise ValueError(f"Invalid size fields for {size['distribution']}")
    integer(size["min_bytes"], 1, 65507)
    integer(size["max_bytes"], size["min_bytes"], 65507)
    if not size["min_bytes"] <= group["payload_bytes"] <= size["max_bytes"]:
        raise ValueError("payload_bytes is the mean packet size and must lie within the size bounds")
    if extra:
        number(size["stddev_bytes"], 1e-9, 65507)


def check_burst(group):
    """Validate the fields of a frame, on_off or file_session group.

    frame (TR 38.838 clause 5.1.1): every 1/frame_rate_hz a frame of about frame_bytes arrives and is sent as a
      back-to-back burst of packets of payload_bytes (use 1400 or less). Optional: frame_size_stddev_ratio (.105),
      frame_size_min_ratio (.5), frame_size_max_ratio (1.5) shape the Gaussian frame size; jitter_stddev_s (.002)
      and jitter_bound_s (.004; 0 disables jitter) shape the arrival jitter; packet_spacing_s (1e-6).
    on_off: exponential on periods (mean on_mean_s) and off periods (mean off_mean_s). During an on period packets
      of payload_bytes leave every interval_s, periodic by default or exponential with packet_process "poisson".
    file_session (TR 36.814 FTP model 2): a file of file_bytes is sent as a back-to-back burst of payload_bytes
      packets, then after an exponential reading time of mean reading_mean_s the next file. packet_spacing_s (1e-6).
    """
    from .scenario import number
    arrival = group["arrival"]
    missing = ARRIVAL_REQUIRED[arrival] - group.keys()
    if missing:
        raise ValueError(f"{arrival} traffic needs {sorted(missing)}")
    positive = {"frame_rate_hz", "frame_bytes", "on_mean_s", "off_mean_s", "file_bytes", "reading_mean_s",
                "packet_spacing_s", "interval_s"}
    for key in ARRIVAL_FIELDS[arrival] - {"packet_process"} & group.keys():
        number(group[key], 0, math.inf)
        if key in positive and group[key] <= 0:
            raise ValueError(f"{key} must be positive")
    # Lower bounds keep the event rate finite (a reading time of 1 ns means 10^7 events per simulated second).
    for key, floor in (("reading_mean_s", 1e-3), ("on_mean_s", 1e-3), ("off_mean_s", 1e-3),
                       ("packet_spacing_s", 1e-6), ("interval_s", 1e-6)):
        if key in group and group[key] < floor:
            raise ValueError(f"{key} must be at least {floor:g}")
    if arrival == "frame" and not 0 < group["frame_rate_hz"] <= 1000:
        raise ValueError("frame_rate_hz must be between 0 and 1000")
    # A burst this long means more than 10^5 packets in one go.
    for key in ("frame_bytes", "file_bytes"):
        if key in group and group[key] / group["payload_bytes"] > 100_000:
            raise ValueError(f"{key} / payload_bytes must not exceed 100000 packets")
    if arrival == "on_off" and group.get("packet_process", "periodic") not in ("periodic", "poisson"):
        raise ValueError("packet_process must be periodic or poisson")
    if arrival == "frame":
        if group["payload_bytes"] > group["frame_bytes"]:
            raise ValueError("payload_bytes is the packet size and must not exceed frame_bytes")
        if group.get("frame_size_min_ratio", .5) > group.get("frame_size_max_ratio", 1.5):
            raise ValueError("frame_size_min_ratio must not exceed frame_size_max_ratio")
        if group.get("jitter_bound_s", .004) * 2 >= 1 / group["frame_rate_hz"]:
            raise ValueError("frame jitter must stay below half the frame period so frames stay in order")
        if group.get("jitter_bound_s", .004) > 0 and not group.get("jitter_stddev_s", .002) > 0:
            raise ValueError("jitter_stddev_s must be positive when jitter_bound_s is")
    if arrival == "file_session" and group["payload_bytes"] > group["file_bytes"]:
        raise ValueError("payload_bytes is the packet size and must not exceed file_bytes")


def check_target(group):
    from .scenario import number
    target = group["target"]
    if not isinstance(target, dict) or not target or target.keys() - set(TARGET_KEYS):
        raise ValueError(f"target must be a nonempty object with keys from {TARGET_KEYS}")
    for key, value in target.items():
        number(value, 1e-12 if key.endswith("_s") else 0, 1 if key.endswith("_min") else math.inf)
    if "deadline_success_min" in target and "deadline_s" not in group:
        raise ValueError("target.deadline_success_min needs deadline_s")


def size_expression(flow):
    """The OMNeT++ messageLength expression, drawn once per packet from the sender's own random stream."""
    size = flow.get("size")
    if size is None:
        return f"{flow['payload_bytes']}B"
    low, high = size["min_bytes"], size["max_bytes"]
    if size["distribution"] == "uniform":
        return f"intuniform({low}, {high}) * 1B"
    # Clamping equals truncation when the bounds are several standard deviations from the mean.
    mean, deviation = flow["payload_bytes"], size["stddev_bytes"]
    return f"max({low}, min({high}, int(normal({mean}, {deviation}) + 0.5))) * 1B"


def truncated_normal_beta(stddev, bound):
    """Shape a of the symmetric beta(a, a) on [-bound, bound] whose spread equals that of a normal(0, stddev)
    truncated at +-bound. INI expressions cannot reject samples, and clamping would pile 4.6% of the mass on the
    bounds, so the jitter uses this bounded smooth stand-in (see tests for the measured distance)."""
    b = bound / stddev
    pdf = math.exp(-b * b / 2) / math.sqrt(2 * math.pi)
    variance = stddev ** 2 * (1 - 2 * b * pdf / math.erf(b / math.sqrt(2)))
    return (bound ** 2 / variance - 1) / 2


def burst_parameters(flow, window):
    """UdpBasicBurst parameters of a frame, on_off or file_session flow: (startTime offset, burstDuration,
    sleepDuration, sendInterval) as OMNeT++ expressions.

    UdpBasicBurst sends ceil(burstDuration / sendInterval) back-to-back packets, so a burst of n packets is
    (n - 0.5) * spacing long, and the next burst starts exactly burstDuration + sleepDuration after the last one.
    Gaussian frame sizes become a random packet count with a fixed packet size (messageLength is drawn per packet
    and cannot be shared across a frame).
    """
    kind, size = flow["arrival"], flow["payload_bytes"]
    spacing = flow.get("packet_spacing_s", DEFAULT_SPACING_S)
    late = window * (1 - 1e-6)  # the latest start phase: INET rejects startTime equal to stopTime
    if kind == "on_off":
        on, off, mean = flow["on_mean_s"], flow["off_mean_s"], flow["interval_s"]
        every = f"exponential({mean:.12g}s)" if flow.get("packet_process") == "poisson" else f"{mean:.12g}s"
        # Start in the stationary state: on with probability on/(on+off), else mid-way through an off period.
        # The phase is capped at the window: a start after stopTime would abort the whole run.
        phase = (f"min({late:.12g}s, (uniform(0, 1) < {on / (on + off):.12g} ? uniform(0s, {min(mean, window):.12g}s)"
                 f" : exponential({off:.12g}s)))")
        return phase, f"exponential({on:.12g}s)", f"exponential({off:.12g}s)", every
    if kind == "file_session":
        n = math.ceil(flow["file_bytes"] / size)
        return (f"min({late:.12g}s, exponential({flow['reading_mean_s']:.12g}s))", f"{(n - .5) * spacing:.12g}s",
                f"exponential({flow['reading_mean_s']:.12g}s)", f"{spacing:.12g}s")
    period = 1 / flow["frame_rate_hz"]
    mean_packets = flow["frame_bytes"] / size
    ratio = flow.get("frame_size_stddev_ratio", .105)
    low = max(1, round(flow.get("frame_size_min_ratio", .5) * mean_packets))
    high = max(low, round(flow.get("frame_size_max_ratio", 1.5) * mean_packets))
    packets = (f"max({low}, min({high}, int(normal({mean_packets:.12g}, {ratio * mean_packets:.12g}) + 0.5)))"
               if ratio > 0 else f"{max(low, min(high, round(mean_packets)))}")
    # The sleep is recomputed from the clock so that jitter never accumulates: aim for the nominal grid
    # startTime + k * period (k = nearest frame index) plus a fresh jitter, minus the mean burst length.
    # Only the burst-length noise (packets * spacing, microseconds) shifts the next frame off its target.
    bound, deviation = flow.get("jitter_bound_s", .004), flow.get("jitter_stddev_s", .002)
    jitter = ""
    if bound > 0:
        a = truncated_normal_beta(deviation, bound)
        jitter = f" + (2 * beta({a:.12g}, {a:.12g}) - 1) * {bound:.12g}s"
    mean_burst = (mean_packets - .5) * spacing
    sleep = (f"max(0s, startTime + (int((simTime() - startTime) / {period:.12g}s + 0.5) + 1) * {period:.12g}s"
             f"{jitter} - simTime() - {mean_burst:.12g}s)")
    return (f"uniform(0s, {min(period, window):.12g}s)", f"({packets} - 0.5) * {spacing:.12g}s", sleep,
            f"{spacing:.12g}s")


def expand(s):
    """List the UDP flows. A flow's position is its server app index, and "both" gives a UE two flows."""
    groups = s.get("traffic_groups")
    if groups is None:
        t = s["traffic"]
        groups = [dict(name="default", ue_count=len(s["ues"]), direction="downlink",
                       payload_bytes=t["packet_bytes"], arrival="periodic",
                       interval_s=t["interval_ns"] / 1e9, start_s=t["start_ns"] / 1e9,
                       stop_s=t["stop_ns"] / 1e9)]
    if not isinstance(groups, list) or not groups:
        raise ValueError("traffic_groups must be a nonempty list")
    flows, names, ue_index = [], set(), 0
    from .scenario import identifier, integer, number
    # Groups either all name their UEs or all claim them in list order.
    named = ["ue_ids" in group for group in groups if isinstance(group, dict)]
    if any(named) and not all(named):
        raise ValueError("Either every traffic group or none must list ue_ids")
    position = {ue["id"]: i for i, ue in enumerate(s["ues"])}
    claimed = set()
    for group in groups:
        required = {"name", "ue_count", "direction", "payload_bytes", "arrival", "start_s", "stop_s"}
        if (not isinstance(group, dict) or required - group.keys()
                or group.keys() - (required | {"interval_s", "deadline_s", "size", "ue_ids", "target"}
                                   | ARRIVAL_FIELDS.get(group.get("arrival"), set()))):
            raise ValueError("Invalid traffic group fields")
        identifier(group["name"])
        if group["name"] in names:
            raise ValueError("Duplicate traffic group name")
        names.add(group["name"])
        integer(group["ue_count"], 1, len(s["ues"]))
        integer(group["payload_bytes"], 1, 65507)
        if group["direction"] not in DIRECTIONS or group["arrival"] not in ARRIVALS:
            raise ValueError("Unsupported direction or arrival")
        for key in ("start_s", "stop_s"):
            number(group[key], 0, s["duration_ns"] / 1e9)
        if group["stop_s"] <= group["start_s"]:
            raise ValueError("Traffic stop must follow start")
        if group["arrival"] in INTERVAL_ARRIVALS:
            number(group.get("interval_s"), 0, s["duration_ns"] / 1e9)
            if group["interval_s"] <= 0:
                raise ValueError("Traffic interval must be positive")
        if group["arrival"] in BURST_ARRIVALS:
            check_burst(group)
            if group["arrival"] == "on_off":
                number(group["interval_s"], 0, s["duration_ns"] / 1e9)
        if "deadline_s" in group:
            number(group["deadline_s"], 1e-9, math.inf)
        if "size" in group:
            check_size(group)
        if "target" in group:
            check_target(group)
        directions = ("downlink", "uplink") if group["direction"] == "both" else (group["direction"],)
        if "ue_ids" in group:
            ids = group["ue_ids"]
            if (not isinstance(ids, list) or len(ids) != group["ue_count"] or len(set(ids)) != len(ids)
                    or any(type(i) is not str or i not in position for i in ids) or claimed & set(ids)):
                raise ValueError("ue_ids must name distinct, unclaimed UEs and match ue_count")
            claimed.update(ids)
            members = [position[i] for i in ids]
        else:
            if ue_index + group["ue_count"] > len(s["ues"]):
                raise ValueError("Traffic group counts exceed UE count")
            members = range(ue_index, ue_index + group["ue_count"])
            ue_index += group["ue_count"]
        for member in members:
            for ue_app, direction in enumerate(directions):
                flows.append(dict(group, direction=direction, ue_id=s["ues"][member]["id"],
                                  ue_index=member, ue_app=ue_app, server_app=len(flows),
                                  port=5000+len(flows)))
    # Groups that name their UEs may leave some UEs without traffic. Positional groups must cover them all.
    if not claimed and ue_index != len(s["ues"]):
        raise ValueError("Traffic group counts must sum to UE count")
    return flows


def endpoints(flow):
    """Return the sending and receiving application modules of a flow."""
    ue, server = f".ue[{flow['ue_index']}].app[{flow['ue_app']}]", f".server.app[{flow['server_app']}]"
    return (server, ue) if flow["direction"] == "downlink" else (ue, server)


def application_ini(s):
    flows = expand(s)
    lines = [f"*.server.numApps = {len(flows)}"]
    # A UE's last flow has its highest app index.
    lines += [f"*.ue[{i}].numApps = {count}" for i, count in
              {flow["ue_index"]: flow["ue_app"]+1 for flow in flows}.items()]
    for i, flow in enumerate(flows):
        sender, sink = (f"*{module}" for module in endpoints(flow))
        destination = f"ue[{flow['ue_index']}]" if flow["direction"] == "downlink" else "server"
        window = flow["stop_s"]-flow["start_s"]
        if flow["arrival"] in BURST_ARRIVALS:
            phase, burst, sleep, every = burst_parameters(flow, window)
            lines += [f'{sender}.typename = "UdpBasicBurst"', f'{sink}.typename = "UdpSink"',
                      f'{sender}.destAddresses = "{destination}"', f"{sender}.destPort = {flow['port']}",
                      f"{sink}.localPort = {flow['port']}", f"{sender}.messageLength = {size_expression(flow)}",
                      f'{sender}.chooseDestAddrMode = "once"', f"{sender}.burstDuration = {burst}",
                      f"{sender}.sleepDuration = {sleep}", f"{sender}.sendInterval = {every}",
                      f"{sender}.startTime = {flow['start_s']:.12g}s + {phase}",
                      f"{sender}.stopTime = {flow['stop_s']:.12g}s", f"{sender}.rng-0 = {i+1}"]
            continue
        seconds = flow.get("interval_s")
        if flow["arrival"] == "full_buffer":
            # Offer 8 bit/s/Hz per flow, above the single-layer 256-QAM peak, so the queue never empties.
            seconds = flow["payload_bytes"] / s["carrier"]["bandwidth_hz"]
        elif flow["arrival"] not in INTERVAL_ARRIVALS:
            # 3GPP TR 37.868: each device sends once in the window. This interval prevents a second packet.
            seconds = window
        interval = f"{seconds:.12g}s"
        arrival = f"exponential({interval})" if flow["arrival"] == "poisson" else interval
        # Preserve legacy deterministic starts. Group workloads use independent random phases.
        start = f"{flow['start_s']:.12g}s"
        if flow["arrival"] == "beta":
            start += f" + {window:.12g}s * beta(3, 4)"
        elif "traffic_groups" in s:
            start += f" + uniform(0s, {min(seconds, window):.12g}s)"
        lines += [f'{sender}.typename = "UdpBasicApp"', f'{sink}.typename = "UdpSink"',
                  f'{sender}.destAddresses = "{destination}"', f"{sender}.destPort = {flow['port']}",
                  f"{sink}.localPort = {flow['port']}", f"{sender}.messageLength = {size_expression(flow)}",
                  f"{sender}.sendInterval = {arrival}", f"{sender}.startTime = {start}",
                  f"{sender}.stopTime = {flow['stop_s']:.12g}s"]
        if "traffic_groups" in s:
            lines += [f"{sender}.rng-0 = {i+1}"]
    if "traffic_groups" in s:
        lines += [f"num-rngs = {len(flows)+1}"]
    return lines


def profile_scenario(template, count, *, arrival="poisson", high_load=False):
    """Create the specified class mix using the first UE as the position template."""
    import copy
    from .scenario import integer
    integer(count, 4, 1000)
    if arrival not in INTERVAL_ARRIVALS:
        raise ValueError("Unknown arrival")
    s = copy.deepcopy(template)
    s.pop("traffic_groups", None)
    share = max(2, count // 20)
    base = s["ues"][0]
    s["ues"] = [dict(base, id=f"device-{i}") for i in range(count)]
    stop = s["duration_ns"]/1e9 - .5
    if stop <= .1:
        raise ValueError("Profile scenario needs more than 0.6 seconds")
    counts = {"eMBB": share, "URLLC": share, "mMTC": count-2*share}
    s["traffic_groups"] = [
        dict(profile, name=name, ue_count=counts[name], arrival=arrival, start_s=.1, stop_s=stop)
        for name, profile in PROFILES.items() if counts[name]
    ]
    if high_load:
        s["traffic_groups"][0]["interval_s"] = .00112
    return s
