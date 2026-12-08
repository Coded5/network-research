"""UDP workload expansion shared by compilation and result processing."""

import math


def expand(s):
    groups = s.get("traffic_groups")
    if groups is None:
        t = s["traffic"]
        groups = [dict(name="default", ue_count=len(s["ues"]), direction="downlink",
                       payload_bytes=t["packet_bytes"], arrival="periodic",
                       interval_s=t["interval_ns"] / 1e9, start_s=t["start_ns"] / 1e9,
                       stop_s=t["stop_ns"] / 1e9)]
    if not isinstance(groups, list) or not groups:
        raise ValueError("traffic_groups must be a nonempty list")
    flows, names = [], set()
    from .scenario import identifier, integer, number
    for group in groups:
        required = {"name", "ue_count", "direction", "payload_bytes", "arrival",
                    "interval_s", "start_s", "stop_s"}
        if not isinstance(group, dict) or required - group.keys() or group.keys() - (required | {"deadline_s"}):
            raise ValueError("Invalid traffic group fields")
        identifier(group["name"])
        if group["name"] in names:
            raise ValueError("Duplicate traffic group name")
        names.add(group["name"])
        integer(group["ue_count"], 1, len(s["ues"]))
        integer(group["payload_bytes"], 1, 65507)
        for key in ("interval_s", "start_s", "stop_s"):
            number(group[key], 0, s["duration_ns"] / 1e9)
        if group["interval_s"] <= 0 or group["stop_s"] <= group["start_s"]:
            raise ValueError("Traffic interval must be positive and stop must follow start")
        if group["direction"] not in ("downlink", "uplink") or group["arrival"] not in ("periodic", "poisson"):
            raise ValueError("Unsupported direction or arrival")
        if "deadline_s" in group:
            number(group["deadline_s"], 1e-9, math.inf)
        for _ in range(group["ue_count"]):
            i = len(flows)
            if i >= len(s["ues"]):
                raise ValueError("Traffic group counts exceed UE count")
            flows.append(dict(group, ue_id=s["ues"][i]["id"], ue_index=i, port=5000+i))
    if len(flows) != len(s["ues"]):
        raise ValueError("Traffic group counts must sum to UE count")
    return flows


def application_ini(s):
    from .scenario import seconds
    lines = []
    for flow in expand(s):
        i = flow["ue_index"]
        ue, server = f"*.ue[{i}].app[0]", f"*.server.app[{i}]"
        sender, sink = (server, ue) if flow["direction"] == "downlink" else (ue, server)
        destination = f"ue[{i}]" if flow["direction"] == "downlink" else "server"
        interval = f"{flow['interval_s']:.12g}s"
        arrival = f"exponential({interval})" if flow["arrival"] == "poisson" else interval
        # Preserve legacy deterministic starts. Group workloads use independent random phases.
        start = f"{flow['start_s']:.12g}s"
        if "traffic_groups" in s:
            phase = min(flow["interval_s"], flow["stop_s"]-flow["start_s"])
            start += f" + uniform(0s, {phase:.12g}s)"
        lines += [f'{sender}.typename = "UdpBasicApp"', f'{sink}.typename = "UdpSink"',
                  f'{sender}.destAddresses = "{destination}"', f"{sender}.destPort = {flow['port']}",
                  f"{sink}.localPort = {flow['port']}", f"{sender}.messageLength = {flow['payload_bytes']}B",
                  f"{sender}.sendInterval = {arrival}", f"{sender}.startTime = {start}",
                  f"{sender}.stopTime = {flow['stop_s']:.12g}s"]
        if "traffic_groups" in s:
            lines += [f"{sender}.rng-0 = {i+1}"]
    if "traffic_groups" in s:
        lines += [f"num-rngs = {len(s['ues'])+1}"]
    return lines


def profile_scenario(template, count, *, arrival="periodic", high_load=False):
    """Create the specified class mix using the first UE as the position template."""
    import copy
    from .scenario import integer
    integer(count, 4, 1000)
    if arrival not in ("periodic", "poisson"):
        raise ValueError("Unknown arrival")
    s = copy.deepcopy(template)
    s.pop("traffic_groups", None)
    share = max(2, count // 20)
    base = s["ues"][0]
    s["ues"] = [dict(base, id=f"device-{i}") for i in range(count)]
    stop = s["duration_ns"]/1e9 - .5
    if stop <= .1:
        raise ValueError("Profile scenario needs more than 0.6 seconds")
    s["traffic_groups"] = [
        dict(name=name, ue_count=n, direction=direction, payload_bytes=size,
             arrival=arrival, interval_s=interval, start_s=.1, stop_s=stop,
             **({"deadline_s": .001} if name == "URLLC" else {}))
        for name,n,direction,size,interval in [
            ("eMBB",share,"downlink",1400,.00112 if high_load else .02),
            ("URLLC",share,"downlink",32,.001),
            ("mMTC",count-2*share,"uplink",100,2)]
        if n
    ]
    return s
