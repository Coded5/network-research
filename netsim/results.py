"""Convert scavetool CSV-R exports into stable metric rows."""

import csv
import re
import sys
from decimal import Decimal

from .scenario import BEAM_METRICS, INTERFERENCE_METRICS, METRICS
from .traffic import endpoints, expand

COLUMNS = ["run_id", "seed", "entity_id", "peer_id", "metric", "time_ns", "value", "unit", "direction"]
# CSV-R encodes an entire recorded vector in a single field.
csv.field_size_limit(sys.maxsize)


def normalize(export, output, run_id, seed, scenario, radio=None, interference=None, beam=None):
    found = set()
    senders, sinks = {}, {}
    for flow in expand(scenario):
        sender, sink = endpoints(flow)
        senders[sender] = sinks[sink] = flow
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
            if metric in {"packets_sent", "packets_received", "packet_delay"}:
                flow = (senders if metric == "packets_sent" else sinks).get(module.removeprefix("Reference"))
                if flow is None:
                    continue
                entity, direction = flow["ue_id"], flow["direction"]
            else:
                entity, direction = None, ""
            match = re.search(r"\.(ue|gnb)\[(\d+)\](?:\.|$)", module)
            if entity is not None:
                pass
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
        selected = BEAM_METRICS.keys() & set(scenario["metrics"])
        if selected and beam and beam.exists():
            cells = {f"gnb[{index}]": cell["id"] for index, cell in enumerate(scenario["cells"])}
            ues = {f"ue[{index}]": ue["id"] for index, ue in enumerate(scenario["ues"])}
            with beam.open(newline="") as stream:
                for time, tx, rx, index, gain in csv.reader(stream):
                    for metric, value in (("beam_gain", gain), ("beam_index", index)):
                        if metric in selected:
                            writer.writerow([run_id, seed, ues[rx], cells[tx], metric, time,
                                             value, METRICS[metric][1], ""])
                            found.add(metric)
    return sorted(set(scenario["metrics"]) - found)
