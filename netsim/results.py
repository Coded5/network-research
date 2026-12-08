"""Convert scavetool CSV-R exports into stable metric rows."""

import csv
import math
import re
import sys
from decimal import Decimal

from .scenario import INTERFERENCE_METRICS, METRICS, directions, flows

COLUMNS = ["run_id", "seed", "entity_id", "peer_id", "metric", "time_ns", "value", "unit", "direction"]
# CSV-R encodes an entire recorded vector in a single field.
csv.field_size_limit(sys.maxsize)


def normalize(export, output, run_id, seed, scenario, radio=None, interference=None):
    found = set()
    traffic = flows(scenario)
    ue_apps = {(flow["ue"], flow["app"]): flow for flow in traffic}
    metrics = {METRICS[key][0]: (key, METRICS[key][1]) for key in scenario["metrics"]}
    with output.open("w", newline="") as target, export.open(newline="") as source:
        writer = csv.writer(target)
        writer.writerow(COLUMNS)
        for row in csv.DictReader(source):
            if row["name"] not in metrics or row["type"] not in {"vector", "scalar"}:
                continue
            metric, unit = metrics[row["name"]]
            module = row["module"]
            if metric == "serving_cell" and not module.endswith(".cellularNic.nrPhy"):
                continue
            direction = ""
            match = re.search(r"\.(ue|gnb)\[(\d+)\](?:\.|$)", module)
            if metric in {"packets_sent", "packets_received", "packet_delay"}:
                app = re.search(r"\.(?:server|ue\[(\d+)\])\.app\[(\d+)\]$", module)
                if not app:
                    continue
                at_server = app[1] is None
                flow = traffic[int(app[2])] if at_server else ue_apps[int(app[1]), int(app[2])]
                direction = flow["direction"]
                # The server sends downlink flows and receives uplink flows.
                if at_server != ((metric == "packets_sent") == (direction == "downlink")):
                    continue
                entity = scenario["ues"][flow["ue"]]["id"]
            elif match:
                group = "ues" if match[1] == "ue" else "cells"
                entity = scenario[group][int(match[2])]["id"]
            else:
                continue
            if row["type"] == "scalar":
                writer.writerow([run_id, seed, entity, "", metric, "", row["value"], unit, direction])
                found.add(metric)
            else:
                for time, value in zip(row["vectime"].split(), row["vecvalue"].split(), strict=True):
                    if metric == "serving_cell":
                        cell = int(Decimal(value))
                        value = scenario["cells"][cell - 1]["id"] if 1 <= cell <= len(scenario["cells"]) else ""
                    writer.writerow([run_id, seed, entity, "", metric,
                                     int(Decimal(time) * 10**9), value, unit, direction])
                    found.add(metric)
        if radio and radio.exists() and "received_power" in scenario["metrics"]:
            entities = {f"{prefix}[{i}]": node["id"]
                        for prefix, group in (("gnb", "cells"), ("ue", "ues"))
                        for i, node in enumerate(scenario[group])}
            with radio.open(newline="") as stream:
                for time, tx, rx, power, _site in csv.reader(stream):
                    if tx.startswith("gnb[") and rx.startswith("ue["):
                        writer.writerow([run_id, seed, entities[rx], entities[tx], "received_power", time, power, "dBm", ""])
                        found.add("received_power")
        selected = INTERFERENCE_METRICS.keys() & set(scenario["metrics"])
        if selected and interference and interference.exists():
            cells = {f"gnb[{index}]": cell["id"] for index, cell in enumerate(scenario["cells"])}
            ues = {f"ue[{index}]": ue["id"] for index, ue in enumerate(scenario["ues"])}
            with interference.open(newline="") as stream:
                for time, tx, rx, _rb_count, power, sinr in csv.reader(stream):
                    for metric, value in (("interference_power", power), ("data_sinr", sinr)):
                        if metric in selected:
                            writer.writerow([run_id, seed, ues[rx], cells[tx], metric, time,
                                             value, METRICS[metric][1], ""])
                            found.add(metric)
    return sorted(set(scenario["metrics"]) - found)


def percentile(values, percent):
    """Nearest-rank percentile, or None without samples."""
    return sorted(values)[max(0, math.ceil(len(values) * percent / 100) - 1)] if values else None


def summarize_traffic(path, scenario):
    """Aggregate one seed's metric rows by traffic group and direction. Unrecorded inputs give None."""
    totals = {(scenario["ues"][flow["ue"]]["id"], flow["direction"]):
              {"packets_sent": 0, "packets_received": 0, "packet_delay": []} for flow in flows(scenario)}
    recorded = set()
    with path.open(newline="") as stream:
        for row in csv.DictReader(stream):
            metric = row["metric"]
            if metric == "packet_delay":
                totals[row["entity_id"], row["direction"]][metric].append(float(row["value"]))
            elif metric in {"packets_sent", "packets_received"}:
                totals[row["entity_id"], row["direction"]][metric] += int(float(row["value"]))
            recorded.add(metric)
    summary = []
    first = 0
    for group in scenario["traffic"]:
        members = scenario["ues"][first:first + group["ue_count"]]
        first += group["ue_count"]
        bps = group["packet_bytes"] * 8 * 1e9 / (group["stop_ns"] - group["start_ns"])
        deadline = group["deadline_ns"]
        for direction in directions(group):
            flow = [totals[ue["id"], direction] for ue in members]
            sent = sum(ue["packets_sent"] for ue in flow) if "packets_sent" in recorded else None
            received = sum(ue["packets_received"] for ue in flow) if "packets_received" in recorded else None
            # A saturated queue drops packets by design, so only its goodput is meaningful.
            saturated = group["arrival"] == "full_buffer"
            delays = [] if saturated else [delay for ue in flow for delay in ue["packet_delay"]]
            # Simulation time has nanosecond resolution. The margin only absorbs float rounding.
            on_time = (sum(delay * 1e9 <= deadline + 1e-3 for delay in delays)
                       if deadline and not saturated and "packet_delay" in scenario["metrics"] else None)
            summary.append({
                "name": group["name"], "ue_count": group["ue_count"], "direction": direction,
                "packets_sent": sent, "packets_received": received,
                "delivery_ratio": received / sent if sent and received is not None and not saturated else None,
                "goodput_bps": received * bps if received is not None else None,
                "ue_goodput_p5_bps": (percentile([ue["packets_received"] * bps for ue in flow], 5)
                                      if received is not None else None),
                "delay_p50_s": percentile(delays, 50), "delay_p99_s": percentile(delays, 99),
                "deadline_ns": deadline,
                "deadline_success_ratio": on_time / sent if sent and on_time is not None else None,
            })
    return summary
