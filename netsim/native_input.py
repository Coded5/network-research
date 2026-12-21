"""Convert the validated transport format into the native link table."""

import csv


def write_native_trace(root, scenario, target):
    cells = {node["id"]: f"gnb[{i}]" for i, node in enumerate(scenario["cells"])}
    ues = {node["id"]: f"ue[{i}]" for i, node in enumerate(scenario["ues"])}
    channel = scenario["channel"]
    source_path = root / channel.get("csv", "inputs/propagation/gain.csv")
    with source_path.open(newline="") as source, target.open("w", newline="") as out:
        writer = csv.writer(out, lineterminator="\n")
        for row in csv.DictReader(source):
            bs, ue = cells[row["tx_id"]], ues[row["rx_id"]]
            gain = row["gain_db"] if row["link_status"] == "ok" else channel["no_path_floor_db"]
            time, hz = row["time_ns"], scenario["carrier"]["frequency_hz"]
            writer.writerow([bs, ue, hz, time, gain])
            writer.writerow([ue, bs, hz, time, gain])
