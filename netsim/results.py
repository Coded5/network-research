"""Convert scavetool CSV-R exports into stable metric rows."""

import csv
import re
import sys
from decimal import Decimal

from .scenario import INTERFERENCE_METRICS, METRICS

COLUMNS = ["run_id", "seed", "entity_id", "peer_id", "metric", "time_ns", "value", "unit"]
# CSV-R encodes an entire recorded vector in a single field.
csv.field_size_limit(sys.maxsize)


def normalize(export, output, run_id, seed, scenario, radio=None, interference=None):
    found = set()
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
                from .traffic import expand
                applications = {}
                for flow in expand(scenario):
                    ue = f".ue[{flow['ue_index']}].app[0]"
                    server = f".server.app[{flow['ue_index']}]"
                    sender, sink = (server, ue) if flow["direction"] == "downlink" else (ue, server)
                    applications[sender if metric == "packets_sent" else sink] = flow["ue_id"]
                entity = next((entity for suffix, entity in applications.items() if module.endswith(suffix)), None)
                if entity is None:
                    continue
            else:
                entity = None
            match = re.search(r"\.(ue|gnb)\[(\d+)\](?:\.|$)", module)
            if entity is not None:
                pass
            elif match:
                group = "ues" if match[1] == "ue" else "cells"
                entity = scenario[group][int(match[2])]["id"]
            elif metric == "packets_sent" and (app := re.search(r"\.server\.app\[(\d+)\]$", module)):
                entity = scenario["ues"][int(app[1])]["id"]
            else:
                continue
            if row["type"] == "scalar":
                writer.writerow([run_id, seed, entity, "", metric, "", row["value"], unit])
                found.add(metric)
            else:
                for time, value in zip(row["vectime"].split(), row["vecvalue"].split(), strict=True):
                    if metric == "serving_cell":
                        cell = int(Decimal(value))
                        value = scenario["cells"][cell - 1]["id"] if 1 <= cell <= len(scenario["cells"]) else ""
                    writer.writerow([run_id, seed, entity, "", metric,
                                     int(Decimal(time) * 10**9), value, unit])
                    found.add(metric)
        if radio and radio.exists() and "received_power" in scenario["metrics"]:
            entities = {f"{prefix}[{i}]": node["id"]
                        for prefix, group in (("gnb", "cells"), ("ue", "ues"))
                        for i, node in enumerate(scenario[group])}
            with radio.open(newline="") as stream:
                for time, tx, rx, power, _site in csv.reader(stream):
                    if tx.startswith("gnb[") and rx.startswith("ue["):
                        writer.writerow([run_id, seed, entities[rx], entities[tx], "received_power", time, power, "dBm"])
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
                                             value, METRICS[metric][1]])
                            found.add(metric)
    return sorted(set(scenario["metrics"]) - found)
