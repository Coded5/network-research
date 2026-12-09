"""Application payload measurements with send-time warm-up and drain accounting."""

import csv
import math

from .traffic import endpoints, expand


def percentile(values, p):
    if not values:
        return None
    ordered = sorted(values)
    index = (len(ordered)-1)*p
    lo = int(index)
    return ordered[lo] + (ordered[math.ceil(index)]-ordered[lo])*(index-lo)


def summarize(export, scenario):
    flows = expand(scenario)
    vectors = {}
    with export.open(newline="") as source:
        for row in csv.DictReader(source):
            if row["type"] == "vector" and ".app[" in row["module"]:
                vectors[row["module"].removeprefix("Reference"), row["name"]] = list(zip(
                    map(float, row["vectime"].split()), map(float, row["vecvalue"].split()), strict=True))
    records = []
    for flow in flows:
        sender, sink = endpoints(flow)
        start = max(scenario.get("warmup_s", 0), flow["start_s"])
        stop = flow["stop_s"]
        # OMNeT++ omits vectors without samples, for example when a starved UE receives nothing.
        sent = vectors.get((sender, "packetSent:vector(packetBytes)"), [])
        received = vectors.get((sink, "packetReceived:vector(packetBytes)"), [])
        delays = vectors.get((sink, "endToEndDelay:vector"), [])
        if len(received) != len(delays):
            raise ValueError("Packet sizes and delays have different sample counts")
        tx = [(t,b) for t,b in sent if start <= t < stop]
        rx = []
        for (time, size), (stamp, delay) in zip(received, delays):
            if time != stamp:
                raise ValueError("Packet receive and delay timestamps differ")
            if start-1e-9 <= time-delay < stop-1e-9:
                rx.append((time,size,delay))
        window = stop-start
        # A saturated queue drops packets by design, so only its goodput is meaningful.
        saturated = flow["arrival"] == "full_buffer"
        delay_values = [] if saturated else [d for _,_,d in rx]
        deadline = flow.get("deadline_s")
        records.append(dict(ue_id=flow["ue_id"], group=flow["name"], direction=flow["direction"],
            packets_sent=len(tx), packets_received=len(rx),
            bytes_sent=sum(b for _,b in tx), bytes_received=sum(b for _,b,_ in rx),
            goodput_bps=sum(b for _,b,_ in rx)*8/window if window > 0 else None,
            delivery_ratio=len(rx)/len(tx) if tx and not saturated else None,
            deadline_success_ratio=sum(d <= deadline for d in delay_values)/len(tx)
                if deadline is not None and tx and not saturated else None,
            delay_p50_s=percentile(delay_values,.5), delay_p95_s=percentile(delay_values,.95),
            delay_p99_s=percentile(delay_values,.99), delays_s=delay_values))
    classes = []
    for name, direction in dict.fromkeys((f["name"], f["direction"]) for f in flows):
        members = [r for r in records if (r["group"], r["direction"]) == (name, direction)]
        saturated = next(f["arrival"] for f in flows if f["name"] == name) == "full_buffer"
        sent = sum(r["packets_sent"] for r in members)
        received = sum(r["packets_received"] for r in members)
        delays = [v for r in members for v in r["delays_s"]]
        deadline = next(f.get("deadline_s") for f in flows if f["name"] == name)
        rates = [r["goodput_bps"] for r in members if r["goodput_bps"] is not None]
        classes.append(dict(name=name, direction=direction, packets_sent=sent, packets_received=received,
            bytes_sent=sum(r["bytes_sent"] for r in members), bytes_received=sum(r["bytes_received"] for r in members),
            goodput_bps=sum(rates), ue_throughput_p05_bps=percentile(rates,.05),
            delivery_ratio=received/sent if sent and not saturated else None,
            deadline_success_ratio=sum(d <= deadline for d in delays)/sent
                if deadline is not None and sent and not saturated else None,
            delay_p50_s=percentile(delays,.5), delay_p95_s=percentile(delays,.95), delay_p99_s=percentile(delays,.99)))
    for record in records:
        record.pop("delays_s")
    return dict(warmup_s=scenario.get("warmup_s",0), cutoff_s=scenario["duration_ns"]/1e9,
                window="send time in [max(warmup,start),stop); receive through simulation cutoff",
                flows=records, classes=classes)
