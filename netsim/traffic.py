"""UDP workload expansion shared by compilation and result processing."""

import math

DIRECTIONS = ("downlink", "uplink", "both")
# Only periodic and Poisson arrivals use interval_s.
INTERVAL_ARRIVALS = ("periodic", "poisson")
ARRIVALS = (*INTERVAL_ARRIVALS, "full_buffer", "uniform", "beta")
SIZE_DISTRIBUTIONS = ("uniform", "normal")
PROFILES = {
    "eMBB": dict(direction="downlink", payload_bytes=1400, arrival="poisson", interval_s=.02),
    "URLLC": dict(direction="downlink", payload_bytes=32, arrival="poisson", interval_s=.001, deadline_s=.001),
    "mMTC": dict(direction="uplink", payload_bytes=100, arrival="poisson", interval_s=2),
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
                or group.keys() - (required | {"interval_s", "deadline_s", "size", "ue_ids"})):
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
        if "deadline_s" in group:
            number(group["deadline_s"], 1e-9, math.inf)
        if "size" in group:
            check_size(group)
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
