# General-area mobility in Propagation Lab

The adapter converts a saved mobility CSV into one Propagation Lab scenario per recorded time. It adds each moving device as a receiver and keeps the base scenario's fixed nodes and radio settings. The example uses a 40 × 30 m rectangle, one illustrative transmitter, and a 1.5 m receiver height.

Download [the combined mobility CSV](https://raw.githubusercontent.com/Supakiat999/network-research/b57d96cea3d1ed2dfcef280c41e3571b49c0ef2f/linear-demo.csv) from [the mobility data pull request](https://github.com/Coded5/network-research/pull/1) and save it as `linear-demo.csv` at the repository root. From that folder, use Python 3 to generate Random Waypoint snapshots at 0 and 100 seconds:

```sh
python integration/propagation_mobility.py linear-demo.csv waypoint-frames --run-id browser-run-20261111-095339-fd65c30f --time-s 0 --time-s 100
```

| Movement model | Run ID |
| --- | --- |
| Constant velocity | `linear-demo` |
| Random Waypoint | `browser-run-20261111-095339-fd65c30f` |
| Random Walk 2D | `browser-run-20261111-095232-42d4a9d7` |

Omit `--time-s` to export every recorded timestamp. Use `--scenario` to supply your own base scenario. For a CSV with one run, `--run-id` is optional. The output directory must be new.

Open a generated scenario in Propagation Lab or pass its path to the existing `propagation-lab` command. Each scenario is a static calculation at the recorded positions. The exported JSON does not include simulated radio results. Scenario schema 1.1 is shared by the existing ns-3 and OMNeT++ radio branches.
