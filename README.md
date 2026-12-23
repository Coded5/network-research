# Network simulation

The batch runner compiles schema-v1 JSON into an OMNeT++ configuration. The reference experiment contains two gNBs, one moving UE, and a UDP downlink flow. Fixed association is the default. Set `"association": "handover"` to select the two-cell X2 template.

## Build and run

Build natively on macOS with Apple Clang or on Linux with GCC 15. Use Python
3.11 or newer. On macOS, install the Xcode Command Line Tools and the Homebrew
build dependencies:

```sh
xcode-select --install  # if the Command Line Tools are missing
brew install make cmake bison flex pkgconf
```

The first `make cpp` downloads the pinned OMNeT++ 6.1.0, INET 4.5.4, and
Simu5G 1.3.0 releases into `build/deps/`. Install the OMNeT++ system
prerequisites on Linux. For custom dependency locations, set
`NETWORK_SIM_DEPS_DIR` or point `OMNETPP_ROOT`, `INET_ROOT`, and `SIMU5G_ROOT`
to dedicated writable checkouts at the pinned tags. Use dependency paths
without spaces.

The build checks the upstream downlink example, installs the project's
propagation and interference hooks, and writes a platform-specific build
manifest. [OMNeT++ installation guide for 6.1.0](https://github.com/omnetpp/omnetpp/blob/omnetpp-6.1.0/INSTALL.md)

```sh
make build
.venv/bin/network-sim validate scenarios/reference.json
.venv/bin/network-sim run scenarios/reference.json
make test
make benchmark
make wheel
```

Run `make test-local` without simulator dependencies. The runner itself uses the Python standard library. Set `SCENARIO` to pick another benchmark input. `make propagation` installs the optional Sionna RT package.

The `run` command prints the run ID to standard error before waiting for completion. A second process can query `status` or request `cancel` using that ID. Use `results` for the terminal manifest or `retry` to copy the original inputs into a new run. A Python caller can use `Runner` as a context manager and call `validate`, `submit`, `status`, `cancel`, and `results` directly. It keeps its worker pool alive until the context exits.

Each run retains its resolved scenario, copied inputs and hashes, generated INI, native output, logs, and normalized CSV. Each seed is a distinct simulator process with the seed mapped to OMNeT++ `seed-set`. CSV timestamps are in simulation nanoseconds. Scalar packet counts span the run, and vector rows record sample time. Missing requested metrics appear in the manifest. Benchmarks fail when a required metric is absent and compare canonical metric rows across repeat runs.

## Obstacles and signal strength

Import `scenarios/obstacle-demo.json` in Scenario builder, or run:

```sh
python3 -m netsim.cli run scenarios/obstacle-demo.json
```

Choose **Obstacles** and drag a rectangle, circle, ellipse or wall. For a polygon
or polyline, click each vertex and press Enter or double-click to finish.
Select the object to edit its dimensions, height, rotation and material.
Vertex coordinates are in meters relative to the center, before rotation.
Drawing an obstacle switches built-in and Friis scenarios to **Obstacle-aware**.
In JSON, omit `channel` to select this model automatically when `obstacles` is nonempty.

Reflectivity and absorption are power fractions. The remaining fraction passes
through the obstacle once per ray segment. For example, 20% reflection and 30%
absorption leave 50% transmission, a 3.01 dB loss on the direct path. Presets
are illustrative, not measured material properties. The analytical model sums
Friis power over the direct path and up to two specular bounces off vertical
faces. It approximates curves with flat segments and omits phase cancellation,
diffraction and ground reflections. Only objects in `obstacles` affect rays.

Open the settings beside **Heatmap** in the builder or Results. Choose a cell
or the strongest signal, adjust receiver height and grid spacing, or compare
against free space. Large grids automatically use coarser spacing. Hover for
values. Enable **Paths to selected UE** and select a device to inspect rays.
The map always shows analytical estimates, not recorded samples. It uses
configured cell power and antenna gain (defaults 46 dBm and 0 dBi). Estimated
SINR assumes all other cells transmit across the full band and 290 K thermal
noise. Map controls do not change simulation settings.

Under **Simulation settings → Propagation**, `friis`, `obstacle` and `sionna`
generate a gain trace in `inputs/propagation/` before simulation. Retries reuse
that trace. The optional Sionna RT model requires `make propagation` and uses
ITU properties rather than the analytical fractions. Use `obstacle` for custom
coefficients or absorber material.

## Offline gain traces

```sh
.venv/bin/network-sim trace scenarios/reference.json runs/friis
make propagation
.venv/bin/network-sim trace scenarios/reference.json runs/corridor \
    --scene scenarios/corridor.xml --reflection --transmission
```

To replay, add a `channel` object with `type` set to `trace` and `csv` and `manifest` pointing to the generated `gain.csv` and `manifest.json`. CLI paths are relative to the scenario JSON. The trace manifest binds its carrier and exact resolved route. Each link starts at zero and includes a final sample exactly at the simulation horizon. The runner rejects missing rows and inserts the configured floor for explicit `no_path` samples. The built-in Friis provider produces a deterministic fixture. Sionna averages linear CFR power across 128 uniformly spaced frequency bins with one isotropic element per endpoint. The corridor uses identity coordinates, one 0.15 m concrete partition, and one wall. The ITU material implementation supplies frequency-dependent electrical properties. [Sionna RT 2.0.1 path solver](https://github.com/NVlabs/sionna-rt/blob/v2.0.1/src/sionna/rt/path_solvers/path_solver.py)

The native prototype uses sample-and-hold and reciprocal downlink gain for uplink. It patches desired-link SINR, RSRP, downlink interference, and both current and previous TTI uplink interference in the pinned LTE realistic channel base. Its input is process-local and read once. It preserves the simulator's transmit-power scope and linear interference calculation. Radio observations record pre-fading received power with the call site in raw CSV. The received-power metric is distinct from the simulator's serving-link SINR. [Simu5G v1.3.0 channel implementation](https://github.com/Unipisa/Simu5G/blob/v1.3.0/src/stack/phy/ChannelModel/LteRealisticChannelModel.cc)

## Verification status

Local tests cover the runner lifecycle with simulated subprocesses, stable IDs and timestamps, run retry, cancellation, trace completeness and reciprocity, and native sample lookup at exact boundaries. The pinned native build passed the upstream downlink example and the two-cell benchmark smoke test. Both built-in and Friis trace-backed runs delivered 95 of 95 packets with seed 17. The obstacle demo's initial analytical power matched the native downlink observation. A short Sionna RT run also completed with the generated scene. Independent checks of Sionna reflection, transmission, received power and SINR against reference measurements remain pending, as do NR measurement paths and handover timing. The reference benchmark compares trace intervals and repeats runs. Per-module scale sweeps, packet accounting through the cutoff, and separate engine initialization and event-loop performance counters remain open.

## Local GUI

Run `make gui` after `make python`, or run `python -m netsim.cli gui`
from the project directory, and open
`http://127.0.0.1:8765`. Switching workspaces keeps your current draft.

- **Scenario builder** opens the reference scenario. Choose a cell type or UE and
  click the map to place it, or drag it from the toolbar. Select an object on
  the map or in Objects to edit its properties. Drag to move it. Use Topology
  templates to replace the cell layout.
- **Simulation settings** controls timing, seeds, carrier, propagation,
  interference, scheduling, handover and recorded metrics. The editor displays
  duration in seconds and frequency in MHz. JSON keeps the schema-v1 units.
- **Traffic** configures UDP traffic. Select a group name in the table to edit
  that group and see which UEs it serves.
- **Results** opens run history, replay, metrics and logs. Choose a seed, click
  a UE or select it under Device to filter the charts. Use **All UEs** to compare
  devices. The map is read-only. Return to Scenario builder to edit the draft.

In replay, press Space to play or pause, Left/Right to step between recorded
timestamps, and Home/End to jump to either end. Drag the timeline or click a
chart to seek. Hover over a chart to read the last sample at the pointer time.
**Add chart** compares measurements on the same clock. **Export CSV** saves the
selected seed's original measurements, including timestamps in nanoseconds.

When `metrics` is omitted, the CLI, GUI and Python runner request every applicable
metric: packets sent and received, packet delay, serving cell, serving SINR,
interference power and data SINR. Trace propagation also records received power.
An explicit list, including `[]`, overrides the defaults. Use **Simulation
settings → Recorded metrics** to change the selection. Rebuild with `make cpp`
if an older build lacks the interference hook. Runs without downlink receptions
may have no downlink samples. Existing runs keep their original measurements.

Scroll to zoom, hold Space and drag to pan, or press `F` to fit the map.
Use `V` to select, `Esc` to cancel placement, and `Delete` to remove a selection.
Use `Ctrl+Z` and `Ctrl+Shift+Z` to undo and redo (Command on macOS).
Export JSON to keep your work across reloads. Prepared trace paths are relative
to the directory where you launch the GUI. Run `make cpp` before launching a
simulation.

Use `--root` and `--build` before `gui` to select another run directory and
build manifest. Use `gui --port 8766` if the default port is occupied.

### Corridor crossing scenario

Import `scenarios/corridor-crossing.json` in the GUI or run it directly:

```sh
python -m netsim.cli run scenarios/corridor-crossing.json
```

One UE walks from the west cell to the east cell at 5 m/s while a stationary
UE in each cell carries downlink traffic. In replay, select the moving UE's
packet delay or serving SINR series and watch the association line change cells.

## Downlink interference models

Select **Downlink interference** in the GUI, or set the top-level
`interference` object in scenario JSON. Omit it to use the native model.

| `model` | Calculation | Optional parameter |
|---|---|---|
| `native` | Simu5G built-in interference | |
| `constant` | Fixed interference in watts per resource block | `constant_w`, defaults to `7.421385111344156e-15` W/RB |
| `aggregate` | An active neighbor contributes on every target RB in the slot | |
| `overlap` | A neighbor contributes where its previous-slot allocation overlaps the target RB | |
| `rayleigh` | Resource overlap with normalized Rayleigh fading | |
| `rician` | Resource overlap with normalized Rician fading | `k_db`, defaults to `6.0` dB |

Rebuild with `make cpp` to install the interference hook into the pinned
Simu5G 1.3.0 checkout. Run the example from the project root:

```sh
python -m netsim.cli run scenarios/interference-pilot.json
```

The selection applies to downlink data decoding for all UEs in the scenario.
Simu5G handles channel-quality feedback and uplink with its native interference
calculation. Explicit neighbor models use the configured propagation provider,
with a slot-wide gain per link in the fading variants. Fading uses paired draws
across variants for the same seed, link and 1 ms slot.

Request `interference_power` and `data_sinr` to export a row per reception
calculation in `metrics.csv`. Interference power is the arithmetic mean in
W/RB over the allocated RBs. Data SINR averages linear ratios over those RBs
before conversion to dB. Each seed's raw `interference.csv` also contains the
allocated RB count for weighting across samples.


During replay, choose **Interference power** under Overlay to color UEs by the
latest recorded value at or before the replay time. Gray means no sample yet,
not zero interference. The legend uses the selected seed's range. The UE inspector
shows each measurement's own sample time. The summary reports the number of
reception samples with interference and the peak mean power per allocated RB.

The initial reference scenario supplies traffic to one UE. To generate
neighboring-cell data interference under fixed association, assign another
traffic-receiving UE to the neighboring cell, or import
`scenarios/interference-pilot.json`. With handover enabled, serving cells can
change during the run. A nonzero fixed Model 1 value applies even when neighbors
are silent.

### Mixed UDP traffic profiles

Section 2.4 of IMPLEMENTATION.md is supported through optional `traffic_groups`.
Import `scenarios/traffic-profiles.json` for one UE per class, including uplink
mMTC, or `scenarios/traffic-mix.json` for ten UEs with Poisson arrivals. In the GUI,
open **Traffic** and select **Use traffic groups** to edit groups and apply class
presets. Each group defines name, UE count, direction, payload bytes, arrival model,
mean interval, start and stop in seconds, and an optional deadline. Groups assign UEs in scenario
order. Each flow gets a distinct port and its assignment is saved in `flows.json`.
Group sources use independent RNG streams and a random phase over one interval.

Generate the specified class mix at another scale:

```sh
python -m netsim.cli traffic-scenario scenarios/traffic-profiles.json /tmp/mix.json --ues 100
python -m netsim.cli run /tmp/mix.json
```

Arrivals are Poisson by default. Add `--arrival periodic` or `--high-load` to select
the workload variants.
Each seed produces `traffic.json` with per-flow and per-class payload counts,
goodput, delivery ratio, deadline success, delay percentiles, and 5th-percentile
UE throughput. Measurement uses packets sent after `warmup_s` and before each
source's stop time. Receives are included through the simulation horizon to allow
drain time. Legacy `traffic` scenarios retain their deterministic starts.

A group may carry a `target` object with any of `delivery_ratio_min`, `deadline_success_min`
(needs the group's `deadline_s`) and `delay_p99_max_s`. `traffic.json` then adds, per class,
the `checks` (required, observed, pass), an overall `pass` (null without a target or without
packets) and, for ratios of 0.999 or more, `evidence_packets_needed` and `evidence_sufficient`.
The packet count follows the zero-failure rule of three: `ceil(3 / (1 - p))` packets with no
failure support the claim at 95% confidence. Late and undelivered packets both count as
failures.

When a scenario lists several seeds, a successful run also writes `traffic_summary.json`
beside `manifest.json`. For every class and every numeric field it gives the mean, sample
standard deviation, minimum, maximum and 95% confidence half-width (Student's t) over the
seeds, and booleans become a pass fraction. With one seed the spread and interval are null.

The three-seed good-channel fixture delivered every measured packet. URLLC
deadline success was zero for its 1 ms application deadline. These UDP profiles
use the framework's existing radio scheduling. Application delivery alone cannot
establish radio-interface compliance.

Downlink delay in Simu5G is about four slots plus a fraction of a slot, and it is set
by the carrier numerology. A 32 B packet to an unloaded UE took 4.4 ms at the default
15 kHz spacing, 2.3 ms at 30 kHz and 1.1 ms at 60 kHz, so a 1 ms deadline cannot be
met at any FR1 numerology. Set `carrier.numerology_index` (0 to 2, default 0) to
choose the spacing. The resource block count becomes
`bandwidth_hz / (180 kHz x 2^numerology_index)`, so `bandwidth_hz` must be a
multiple of that block width.

Run time grows with the number of UEs. Startup takes 3 s at 100 UEs, 6 s at 200 and
21 s at 400, mostly INET computing routes. The event loop then takes about 25 ms of
wall time per UE per simulated second. A 1,000-device run of 11 simulated seconds takes
about 13.5 minutes, so raise `--timeout-s` above its 300 s default for large runs.
`--seed-workers N` simulates N seeds of one run at the same time (default 1).

Packets have `payload_bytes` bytes by default. Add a `size` object to a traffic group to
draw each packet's size instead. `payload_bytes` is then the mean, and it must lie between
the bounds.

| `size.distribution` | Fields | Behavior |
|---|---|---|
| `uniform` | `min_bytes`, `max_bytes` | Each size is equally likely between the bounds, inclusive |
| `normal` | `stddev_bytes`, `min_bytes`, `max_bytes` | Rounded normal around `payload_bytes`, clamped to the bounds. Clamping equals truncation when the bounds are several standard deviations away. |

For example, the TR 38.838 XR frame size is `normal` with a standard deviation of 10.5% of
the mean and bounds of 50% and 150% of it. Each flow draws sizes from its own random
stream, so adding a `size` to one group does not change another group's results.

By default groups claim UEs in list order, so `ue_count` alone decides membership and the
groups must cover every UE. A group can instead name its UEs with `ue_ids`. Then every group
must have it, a UE may appear in at most one group, and `ue_count` must equal the length of
the list. UEs in no group send no traffic. The GUI's Traffic page writes `ue_ids` once you
click a UE chip.

Besides `periodic`, `poisson`, `uniform`, `beta` and `full_buffer`, three burst arrivals use INET's
`UdpBasicBurst`. Each takes its own fields and rejects the others.

| `arrival` | Required | Optional | Model |
|---|---|---|---|
| `frame` | `frame_rate_hz`, `frame_bytes` | `frame_size_stddev_ratio` (.105), `frame_size_min_ratio` (.5), `frame_size_max_ratio` (1.5), `jitter_stddev_s` (.002), `jitter_bound_s` (.004, 0 = off), `packet_spacing_s` | TR 38.838 XR and video frames. `payload_bytes` is the packet size. |
| `on_off` | `on_mean_s`, `off_mean_s`, `interval_s` | `packet_process` (`periodic` or `poisson`) | Exponential talk and silence periods, e.g. voice. |
| `file_session` | `file_bytes`, `reading_mean_s` | `packet_spacing_s` | TR 36.814 FTP model 2: a file, then an exponential reading time. |

`PROFILES` holds the three basic classes and `PRESETS` the standards presets: XR, video, voice, FTP and
the M.2412 eMBB full buffer. Sources, as far as the standards define them:

| Class | Standard | Used here |
|---|---|---|
| mMTC | ITU-R M.2412 Table 5 d: 32 B layer 2 PDU, Poisson, 1 message per 2 hours per device | 32 B uplink Poisson; the 7200 s interval is scaled by 3600 to 2 s |
| URLLC | ITU-R M.2410 section 4.10, TR 38.913 section 7.9: 32 B within 1 ms, success probability 1 - 10^-5 | 32 B, 1 ms deadline. No standard gives an arrival rate, so the 1 ms Poisson interval is an assumption |
| eMBB | ITU-R M.2412: full buffer. TR 38.913 also allows FTP model 1/2/3 with 0.5 or 0.1 MB files | The `eMBB full buffer` and `FTP` presets follow it. The `eMBB` profile (1400 B every 20 ms) is a test workload, not a standard model |

The FTP reading time is scaled down so a short run sees traffic. The
GUI lists the presets under "Standards presets". Approximations: the jitter is a `beta` stand-in for a truncated
Gaussian, a Gaussian frame size becomes a random packet count, and the FTP reading time starts when the file
is sent, not when it has been delivered. The random start phase is capped just below the group's window.

Known limitation: `num-rngs` equals the number of flows plus one, and OMNeT++ derives every stream's
seed from it. Adding a group therefore changes the random draws of the groups before it.

Set `direction` to `downlink`, `uplink` or `both`. With `both`, each UE carries one
flow each way at the full rate, and results are listed separately.

| `arrival` | Behavior |
|---|---|
| `poisson` | Exponential gaps with mean `interval_s` |
| `periodic` | Constant gap of `interval_s` |
| `full_buffer` | Offers 8 bit/s per Hz of carrier bandwidth, so the queue stays full. Delivery ratio and delay are omitted. |
| `uniform` | Each device sends one packet at a uniformly random time between `start_s` and `stop_s` |
| `beta` | As `uniform`, but with Beta(3,4) times, for synchronized devices |

For full-buffer groups, set `stop_s` to the end of the run. Otherwise the queue
drains after the measurement window and inflates goodput.

Set the top-level `scheduler` to `pf` for proportional fair. The default, `maxci`,
serves the best channel first and can starve other UEs when a full-buffer UE is
present.

### Scenarios based on papers

The files in `scenarios/papers/` use the traffic models of published studies.
They do not reproduce the papers' results: Simu5G runs here with 1 ms slots,
omnidirectional sites and scheduled uplink.

| Scenario | Source | From the source | Changed or assumed here |
|---|---|---|---|
| `abreu-2019-uplink` | [Abreu et al., VTC 2019](https://doi.org/10.1109/VTCSpring.2019.8746557) | Uplink, 4 GHz, 500 m between sites, 1 full-buffer eMBB and 10 URLLC UEs per cell, 32 B Poisson with 100 ms mean | 7 cells instead of 21, PF scheduler, no grant-free access or mini-slots |
| `karimi-2019-downlink` | [Karimi et al., VTC 2019](https://doi.org/10.1109/VTCSpring.2019.8746407) | Downlink, 2 GHz, 500 m between sites, full-buffer eMBB, 50 B Poisson URLLC, PF baseline. The 10 ms mean matches 4 Mbit/s over 100 UEs. | 7 cells instead of 21, 10 URLLC and 1 eMBB UE per cell instead of 100 and 10, no mini-slots |
| `3gpp-mtc-beta-1000` | 3GPP model in [Laner et al.](https://www.eurecom.fr/publication/4079/download/cm-publi-4079.pdf) | 1000 devices, Beta(3,4) over 10 s | 100 B packets, one cell |
| `3gpp-mtc-beta-100`, `3gpp-mtc-uniform-100` | Same | Beta(3,4) over 10 s, uniform over 60 s | 100 devices for a shorter run, 100 B packets, one cell |
| `seliem-2025-voip` | [Seliem et al.](https://arxiv.org/abs/2508.12785) | Simu5G, 1 UE, 50 resource blocks, 160 B every 20 ms | One flow each way at the same time instead of several flows per direction, 2 GHz carrier |

The 1000-device run took about 14 minutes on the development machine (WSL2, 16 cores), so raise the time limit:

```sh
python3 -m netsim.cli --timeout-s 1800 run scenarios/papers/3gpp-mtc-beta-1000.json
```
