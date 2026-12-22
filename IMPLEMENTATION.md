# Modular Network Simulation Implementation Plan

The first implementation runs reproducible packet-level 5G experiments with OMNeT++, INET, and Simu5G. Python prepares scenarios, launches simulations, and collects results. Sionna RT generates site-specific radio propagation data offline. The first reference scenario uses two cells, a moving UE, and downlink traffic. The same scenario can run with either the built-in channel or the trace-backed channel.

## 1. Core Simulation

### 1.1 OMNeT++ and Python interface

| Layer | Responsibility |
|---|---|
| Python scenario compiler | Load a versioned scenario, resolve defaults, validate model requirements, and generate the run configuration. |
| Python runner | Resolve the simulator build, launch a run, track its status, capture logs, and normalize results. |
| OMNeT++ with INET and Simu5G | Own simulation time, the event queue, network state, packet processing, and metric emission. |
| Native extensions | Implement simulator-side model replacements in C++ and expose them as selectable NED types where the pinned version supports that extension point. |
| Frontend | Submit a scenario and consume status, metrics, and optional traces through the Python runner contract. |

Expose a Python service interface with `validate(scenario)`, `submit(scenario)`, `status(run_id)`, `cancel(run_id)`, and `results(run_id)`. Use it directly from a CLI or notebook and expose it through HTTP if a web frontend is needed. Keep the scenario and results formats independent of the transport. The simulator produces recorded events with simulation timestamps. A frontend can replay those events at any speed.

A scenario contains the schema version, duration, seeds, cell and UE descriptors, traffic, model selections, and requested metrics. Use stable IDs for entities and explicit units in field names, such as `frequency_hz` and `height_m`. Model-specific parameters live under the selected model. Resolve all defaults before launching and save the resolved scenario. Initially support one gNB template and one UE template with configurable counts and positions. Use reusable NED topology templates and emit per-run INI overrides. Generate NED only when the graph cannot be expressed by the selected template.

### 1.2 Native build and headless execution

1. Pin compatible OMNeT++, INET, and Simu5G release tags, the compiler, build mode, and Python dependencies. Run an upstream Simu5G example in Cmdenv before adding project code. Build custom modules as a project shared library where practical. If the channel hook requires a Simu5G change, keep a small patch against the pinned release and build it with the same toolchain.
2. Give each run its own directory containing the resolved scenario, generated INI, input manifest, log, and native result files. Use a stable build directory and explicit NED and library paths so the run directory can be moved or recreated. Record source revisions, build flags, input hashes, scenario schema version, and seed mappings.
3. Launch the resolved executable or `opp_run` with Cmdenv, the generated INI, the selected configuration, NED paths, and model libraries. Use an argument array and write logs to files. Put the worker in its own process group so cancellation or a timeout can stop the run and its children. Parallelize independent runs with bounded worker concurrency.
4. Track queued, running, succeeded, failed, and cancelled states. Check exit status and expected artifacts before marking a run successful. Retain partial logs for diagnosis. Retry in a new attempt directory using the same resolved inputs. Write the final manifest atomically after validation.
5. Keep OMNeT++ scalars and vectors as raw evidence. Convert selected outputs with the OMNeT++ result tooling for the pinned version into stable tables keyed by run, entity, metric, and simulation time where applicable. Preserve units, aggregation windows, and missing-value semantics. Use CSV for small exports. Add Parquet if vector size justifies it.

### 1.3 Build and development workflow

Use a root Makefile as the entry point for both languages. Build OMNeT++, INET, and Simu5G with the build systems supplied by their pinned releases. Use CMake for project-owned C++ targets, including the trace-backed channel library and optional embedding adapter. Configure CMake with explicit paths to the selected dependency builds, using the same compiler, C++ ABI, and build mode. Build the shared library with position-independent code and keep its runtime library search paths and NED roots in a build manifest the Python runner can read.

Define the Python package and its entry points in `pyproject.toml`. Have Make create a project virtual environment and install dependencies from a lockfile. Install the runner in editable mode for development and build a wheel for distribution. Put Sionna RT in an optional dependency group so a machine running headless simulations from prepared traces can install only the runner dependencies.

| Make target | Work performed |
|---|---|
| `make cpp` | Build or resolve the pinned upstream dependencies, then configure and build project-owned C++ targets using `cmake -S . -B build/native` and `cmake --build build/native`. |
| `make python` | Create or update the virtual environment and install the locked runner dependencies. |
| `make propagation` | Install the optional propagation dependencies into the project environment for trace generation. |
| `make build` | Prepare both the native build and the Python environment. |
| `make test` | Run native tests through CTest, Python tests through pytest, and a headless integration smoke test using the resolved build manifest. |
| `make benchmark` | Invoke the Python benchmark runner against the selected suite and native build. |

Keep generated binaries, Python environments, and simulation results in separate directories. Use the same Make targets locally and in CI, and report the selected build mode and resolved dependency versions with benchmark results.

### 1.4 Optional in-process control with cppyy

Implement the batch path first. If a Python policy must observe simulator state and make a decision at a simulation-time boundary, add a compiled C++ adapter loaded with `cppyy.include()` and `cppyy.load_library()`. Keep a separate interactive capability with operations such as `open`, `advance_to_decision`, `apply_action`, and `close`. The adapter owns the kernel and model lifetimes, exposes snapshots and actions as plain data, and reports stop reasons such as decision reached, horizon reached, and simulation finished. Define whether a snapshot is taken before or after same-time events and which event applies the action.

Host the adapter in a dedicated Python worker with one active simulation. Begin with one run per worker. Prove that initialization, result recording, finalization, and repeated runs match Cmdenv before enabling worker reuse. NED registrations are process-wide, and native failures terminate the worker. Keep callbacks at explicit decision boundaries and benchmark the cost of crossing into Python at the intended decision frequency.

## 2. Simulation Modules

### 2.1 Module composition

Select models at scenario setup. Use typed NED submodules for simulator-side replacements where the framework exposes them. Use Python providers for offline inputs such as ray-traced channel traces. Both kinds declare their configuration, inputs, output semantics, and prerequisites. Keep framework-specific classes and parameter names behind the Simu5G adapter.

Use three ways to compose an incomplete scenario. Supply a built-in default where behavior is required. Supply a deterministic replacement where an experiment needs to control a dependency, such as fixed serving-cell association. Disable an optional feature only when its consumers support that configuration. Validate combinations before launch. For example, a radio-driven handover experiment requires time-varying measurements for multiple candidate cells even if those measurements are synthetic. A fixed association can still support a scheduling experiment. Report missing metrics as unavailable in the run metadata.

### 2.2 Radio Propagation Simulation

#### 2.2.1 Geometry and propagation inputs

Use Sionna RT to generate propagation data for a fixed 3D scene. Start with one room or corridor, one concrete partition and two fixed gNBs. Use a local Cartesian coordinate frame in meters. Share the coordinate transform, antenna height, carrier frequency, and timestamped UE route between the ray tracer and OMNeT++. Record object geometry, material assignments, electrical properties, and thickness conventions. Material properties and geometry quality determine how much confidence to place in the predicted losses.

Generate a line-of-sight reference first. Enable wall transmission with material loss and specular reflections next. Add diffuse scattering and diffraction in separate runs to measure their contribution and computational cost. Record the enabled effects, maximum interaction depth, sample budget, seed where supported, and Sionna RT version. Use a consistent antenna convention. For the first experiment, use fixed isotropic patterns and convert gain into received power in the simulator. If directional patterns are included later, record which endpoint gains are already in the trace.

#### 2.2.2 Trace generation and format

For the fixed route, sample each gNB–UE pair at the same route timestamps. Include candidate and interfering cells throughout the route, including after association changes. Use a table with an explicit schema:

```text
time_ns, tx_id, rx_id, carrier_id, gain_db, link_status
```

Record carrier frequencies, link direction, gain definition, time origin, sampling interval, scene and trajectory hashes, and solver settings in the trace manifest. Define `gain_db` as ten times the base-10 logarithm of the dimensionless power gain at the declared antenna reference planes. Derive a wideband effective gain from the solver's channel coefficients using a documented averaging convention. Represent a solver result with no detected path explicitly and define the corresponding zero-power or configured floor behavior. Keep this distinct from a missing row, which is a data error.

Generate downlink traces first. Require uplink traces if the selected simulation calls the channel adapter for uplink data or feedback, or explicitly document and validate a reciprocity approximation for those links. Include any modeled background transmitters that contribute interference or constrain the first scenario to the links covered by the trace. Where off-route mobility becomes necessary, add a spatial gain map with a specified grid, interpolation method, and domain rather than reusing a trace for a different route.

#### 2.2.3 Simu5G integration

Inspect the pinned release's PHY and channel code before implementing the adapter. Find the gain computation for desired signals, neighboring-cell measurements, active interference, and any CQI or reception decisions that consume those values. Confirm which hooks are selectable through NED. Simu5G channel type names and internals vary by release.

Implement a C++ trace provider keyed by directed endpoint pair and carrier. Load and validate the data once per run, index each link's ordered samples, and query it at simulation time. Use sample-and-hold initially and test convergence as sampling is made finer. Fail validation for unknown endpoints, duplicate keys, mismatched carriers, uncovered time intervals, or unsupported directions. Share immutable trace data across modules within the run.

Replace the propagation contribution at the verified hook while retaining the packet reception, feedback, and scheduling machinery supported by the chosen Simu5G version. Apply the gain to the matching transmit-power scope. Per-resource powers and wideband powers must use consistent bandwidth conventions. Sum co-channel interference and thermal noise in linear units before taking the SINR ratio. Disable built-in path loss, shadowing, fading, or antenna gains on the trace-backed path wherever the same effect is already included. Instrument each measurement path to check which gain source it actually uses. If no clean shared gain hook exists, prototype a narrow patch and document its call sites before committing to the adapter design.

Record per-cell received power and serving-cell SINR with distinct metric names. If the handover algorithm uses RSRP or a filtered measurement, preserve the measurement definition, timing, and filtering of the chosen implementation. Validate those values at the handover decision boundary. A scalar gain supports the initial coverage and packet experiments. Delay spread, beamforming, and frequency-selective scheduling require retaining per-path complex coefficients, delays, angles, or a frequency-domain representation.

### 2.3 Cell Topology

Define cell deployments as reproducible, parameterized layouts of gNBs that compile into the same schema-v1 `cells` list and OMNeT++/Simu5G configuration used by the batch runner. Support three workflows through both Python/CLI and the local GUI: selecting a pre-made geometric or realistic topology template, customizing a generated template, or building a topology from scratch by dragging and dropping cell towers on the map.

#### 2.3.1 Cell classes and radio defaults

Model heterogeneous deployments by assigning each gNB a `cell_class` that supplies default height, transmit power, and antenna gain while allowing per-cell overrides.

| `cell_class` | Deployment tier | Default `tx_power_dbm` | Default height (`z` in `position_m`) | Default `antenna_gain_dbi` | Typical ISD / radius |
|---|---|---|---|---|---|
| `macro` | Wide-area outdoor tower / rooftop | 46 dBm | 25 m | 15 dBi | 500 m – 1732 m |
| `micro` | Urban street-level / lamppost | 33 dBm | 10 m | 5 dBi | 100 m – 300 m |
| `pico` | Outdoor hotspot / large indoor venue | 24 dBm | 6 m | 2 dBi | 40 m – 100 m |
| `femto` | Indoor office / residential small cell | 20 dBm | 3 m | 0 dBi | 10 m – 30 m |

All cells default to omnidirectional horizontal patterns initially; directional 3-sector macro sites can be added later as three co-located cells with explicit azimuth/beamwidth fields. When `channel.type` is `"trace"`, disable built-in antenna gains on the trace-backed path if the trace already includes endpoint antenna patterns (Section 2.2.3).

#### 2.3.2 Pre-made topology templates

Provide a Python template registry (`netsim/topology.py`) that expands a template ID and parameter dictionary into concrete `cells`, optional `x2_links`, and optional 2D `layout` overlays (roads and building footprints) for map visualization and alignment with Sionna RT scenes.

| Template ID | Category | Description | Key parameters |
|---|---|---|---|
| `two-cell-line` | Simple geometric | Two cells placed along an axis (generalizes the reference corridor). | `spacing_m`, `cell_class`, `origin_m`, `angle_deg` |
| `triangle-3` | Simple geometric | Three cells spaced evenly at the vertices of an equilateral triangle. | `isd_m`, `cell_class`, `center_m`, `rotation_deg` |
| `hex-7` | Simple geometric | One center cell surrounded by a 6-cell hexagonal ring (classic 1-tier cellular grid). | `isd_m`, `cell_class`, `center_m` |
| `grid` | Simple geometric | Regular $R \times C$ rectangular lattice of cells for scale sweeps. | `rows`, `cols`, `spacing_x_m`, `spacing_y_m`, `cell_class` |
| `highway-roadside` | Realistic / road | Cells placed along a road polyline (single-sided or staggered alternating sides) with realistic setback from the lane centerline. | `road_length_m`, `spacing_m`, `setback_m`, `staggered`, `cell_class` (`macro` or `micro`) |
| `urban-street-hetnet` | Realistic / urban | Manhattan-style building blocks with rooftop `macro` coverage and street-intersection `micro` small cells placed around building perimeters. | `block_size_m`, `street_width_m`, `blocks_x`, `blocks_y`, `include_micro` |
| `indoor-office` | Realistic / indoor | Multi-room or corridor floorplan with ceiling-mounted `femto` or `pico` cells aligned to an optional Mitsuba/Sionna XML scene (such as `scenarios/corridor.xml`). | `length_m`, `width_m`, `cell_count`, `cell_class` (`femto` or `pico`) |

Templates are pure deterministic generators: once instantiated, they write explicit cell coordinates and parameters into the scenario JSON so runs remain self-contained and reproducible even if template defaults change later.

#### 2.3.3 Scenario schema and validation

Extend each entry in `cells` with optional radio-tier fields while keeping backward compatibility with existing schema-v1 scenarios (which omit them and inherit the existing Simu5G defaults):

```json
{
  "id": "macro-0",
  "cell_class": "macro",
  "position_m": [250, 250, 25],
  "tx_power_dbm": 46,
  "antenna_gain_dbi": 15
}
```

Add two optional top-level fields:

- `topology`: metadata recording how the layout was created (`"template": "<id>" | "custom"`, resolved template `params`, and optional `layout` geometry such as `roads` polylines and `buildings` rectangles for GUI rendering and scene verification).
- `x2_links`: optional explicit list of `[cell_a, cell_b]` pairs defining X2 handover neighbors. When omitted and `association` is `"handover"`, derive neighbors automatically (all pairs for $\le 2$ cells, or nearest-neighbor / distance-threshold graph for $> 2$ cells).

Validation rules in `scenario.py`:

- Reject unknown `cell_class` values, non-finite or out-of-range `tx_power_dbm` (e.g., `-10` to `60` dBm), out-of-range `antenna_gain_dbi` (`-10` to `30` dBi), and negative cell heights (`z < 0`).
- Reject duplicate cell IDs, coincident cells with zero 3D separation, and `x2_links` referencing unknown cell IDs, self-loops, or duplicate undirected edges.
- Lift the current 2-cell restriction on `"association": "handover"` once multi-cell X2 wiring is enabled, requiring at least two cells and at least one X2 link (explicit or derived).

#### 2.3.4 OMNeT++ and Simu5G mapping

Keep `Reference.ned` as the primary topology template for flat gNB arrays and update the compiler (`scenario.py`) to emit per-cell radio parameters and general X2 peerings:

- **Per-cell power and antenna gain:** For each cell `i` with explicit or class-derived parameters, emit per-gNB INI overrides (checking exact parameter names against pinned Simu5G 1.3.0):
  ```ini
  *.gnb[0].cellularNic.phy.txPower = 46dBm
  *.gnb[0].cellularNic.channelModel[0].antennGainEnB = 15dBi
  ```
  Use the micro/small-cell parameter mapping where applicable, and override antenna gain to `0dBi` when `channel.type == "trace"`.
- **Multi-cell X2 neighbor links:** Replace the current hardcoded 2-cell `gnb[0] <-> gnb[1]` X2 configuration in `scenario.py` with per-edge X2 app generation from the resolved `x2_links` graph, assigning each gNB `numX2Apps` equal to its neighbor degree and matching `connectAddress` to the corresponding `x2ppp<k>` gate index in `Reference.ned`.
- **Custom NED generation:** Only generate a per-run NED file when a topology requires structural features that `Reference.ned` cannot express (for example, sparse X2 graphs where a full mesh would exceed memory/gate budgets at high cell counts).

#### 2.3.5 GUI template picker and custom topology editor

Extend the local GUI (`netsim/gui.py` and `netsim/gui_assets/`) so users can switch seamlessly between pre-made templates and freeform custom editing:

1. **Template selector & generator API:**
   - Expose `GET /api/templates` (returning template metadata, descriptions, and default parameter schemas) and `POST /api/templates/<id>/generate` (returning the generated `cells`, `x2_links`, and `layout` overlays).
   - Add a **Topology template** panel in the inspector where the user selects a preset (`two-cell-line`, `triangle-3`, `hex-7`, `highway-roadside`, `urban-street-hetnet`, `indoor-office`, etc.), adjusts its parameters (such as ISD, cell class, or block count), and applies it to the current draft. Applying a template preserves valid UEs or reassigns affected UEs to the nearest cell.
2. **Drag-and-drop custom builder:**
   - Add a cell-tower palette (`Macro`, `Micro`, `Pico`, `Femto`) so users can drag a new tower directly from the palette onto the XY canvas (or click to place) with class-appropriate defaults.
   - Support dragging existing cell towers on the canvas to reposition them in XY (updating `position_m[0..1]` live in the inspector), while keeping Z height, `cell_class`, `tx_power_dbm`, `antenna_gain_dbi`, and X2 neighbor toggles editable in the inspector. Modifying a template-generated layout marks `topology.template` as `"custom"` (retaining the layout overlays if desired).
   - Keep other draggable components (UE waypoints/routes, traffic endpoints, obstacles) scoped to their respective sections so the map canvas uses a unified selection/drag model without coupling topology logic to mobility or traffic.
3. **Visual differentiation on the map canvas:**
   - Render distinct marker shapes/sizes/colors per `cell_class` (e.g., large triangle/tower for `macro`, medium square for `micro`, small diamond for `pico`, dot/circle for `femto`), with optional toggleable nominal coverage rings scaled by cell class/power.
   - Draw `layout` overlays (roads as shaded corridors, buildings as outlined polygons) beneath nodes, and draw `x2_links` as dashed edges between connected gNBs when handover is enabled.

#### 2.3.6 Verification and acceptance checks

1. **Template geometry fixture:** Verify exact vertex coordinates and pairwise inter-site distances for `triangle-3` (all three pairs equal `isd_m` within floating-point tolerance), `hex-7` (center-to-ring and adjacent-ring distances equal `isd_m`), and `highway-roadside` (setback and along-road spacing).
2. **Cell-class and INI compilation check:** Verify that a mixed macro/micro/femto scenario compiles the expected per-gNB `txPower`, `initialZ`, and antenna gain INI lines, and that switching to `channel.type = "trace"` zeroes built-in antenna gains.
3. **Multi-cell X2 reachability check:** Run a 3-cell `triangle-3` handover scenario and confirm all X2 peers initialize without errors, packets are delivered, and a UE traversing between cells records expected `serving_cell` transitions.
4. **GUI round-trip test:** Add HTTP/unit tests in `tests/test_gui.py` confirming `/api/templates` lists all presets, `/api/templates/<id>/generate` produces scenarios that pass `runner.validate()`, and custom cell edits preserve schema-v1 validity.
5. **Scale sweep:** Sweep `grid` cell counts (e.g., 4, 9, 16, 25 cells) and record compilation time, OMNeT++ initialization time, and peak memory per Section 3.2.

### 2.4 User Traffic

Model eMBB, URLLC and mMTC as UDP application traffic profiles, using configuration and Python only. Profiles do not give any class radio priority, shorter slots or reserved resources.

#### 2.4.1 Traffic profiles

Baseline values are the week 2 test workloads, not 3GPP traffic models. mMTC changes from downlink to uplink to reflect sensor reporting.

| Parameter | eMBB | URLLC | mMTC |
|---|---|---|---|
| Direction | Downlink | Downlink | Uplink (week 2 run: downlink) |
| Payload | 1400 B | 32 B | 100 B |
| Mean interval per UE | 20 ms | 1 ms | 2 s |
| Payload rate per UE | 560 kbit/s | 256 kbit/s | 400 bit/s |
| Baseline arrivals | Periodic | Periodic | Periodic, random phase |
| Variant | Poisson; 1.12 ms interval (10 Mbit/s) for high load | Poisson | Poisson |
| Primary metrics | Goodput, 5th percentile UE throughput | Share of packets delivered within deadline, delay percentiles | Delivery ratio, 99th percentile delay |

ITU-R M.2410 targets: user plane latency 4 ms (eMBB) and 1 ms (URLLC); URLLC reliability 1 − 10⁻⁵ for 32 B within 1 ms; mMTC density 1,000,000 devices/km². These are radio interface requirements, so simulated application delay cannot show IMT-2020 compliance.

#### 2.4.2 Scenario schema and validation

The scenario lists traffic groups. The compiler expands them into per-UE applications and sinks with a unique port per flow.

```
name, ue_count, direction, payload_bytes, arrival, interval_s, start_s, stop_s, deadline_s
```

arrival is periodic or poisson; deadline_s is optional and used only in result processing. Reject non-positive sizes or intervals, stop_s ≤ start_s, duplicate ports and group counts that do not sum to the UE total. Save the per-UE assignment so ns-3 and OMNeT++ use the same mapping.

#### 2.4.3 OMNeT++ and Simu5G mapping

INET UdpBasicApp sends and UdpSink receives: server to UE for downlink, UE to server for uplink. Example URLLC flow (untested):

```
*.server.app[0].typename = "UdpBasicApp"
*.server.app[0].destAddresses = "ue[0]"
*.server.app[0].destPort = 5000
*.server.app[0].messageLength = 32B
*.server.app[0].sendInterval = 1ms      # Poisson: exponential(1ms)
*.server.app[0].startTime = uniform(0s, 1ms)
*.ue[0].app[0].typename = "UdpSink"
*.ue[0].app[0].localPort = 5000
```

Spread start offsets over one interval, give traffic its own random number stream, and check parameter names against the pinned INET release.

#### 2.4.4 UE mix and offered load

eMBB and URLLC each get max(2, floor(N/20)) UEs; mMTC gets the rest. Application load without headers:

| N | eMBB / URLLC / mMTC UEs | eMBB | URLLC | mMTC |
|---|---|---|---|---|
| 10 | 2 / 2 / 6 | 1.12 Mbit/s | 0.51 Mbit/s | 2.4 kbit/s |
| 100 | 5 / 5 / 90 | 2.8 Mbit/s | 1.28 Mbit/s | 36 kbit/s |
| 200 | 10 / 10 / 180 | 5.6 Mbit/s | 2.56 Mbit/s | 72 kbit/s |
| 500 | 25 / 25 / 450 | 14 Mbit/s | 6.4 Mbit/s | 180 kbit/s |

Estimate: N = 500 offers 20.4 Mbit/s downlink on about 9 MHz (2.3 bit/s/Hz), so treat it as an overload test. UDP/IPv4 headers add 28 B per packet.

#### 2.4.5 Measurement and acceptance checks

Per flow, record packets and bytes sent and received, and each packet’s delay. Aggregate per class after warm-up and let packets drain after sources stop. Success ratio = packets received within deadline_s / packets sent. Showing a failure rate below 10⁻⁵ at 95% confidence takes about 300,000 independent packets with zero failures.

Before comparing schedulers or simulators:

1. Run one UE per class on a good channel; check packet size, count and interval.
2. Explain the constant 16.7% URLLC loss in the week 2 OMNeT++ run by comparing counts at application, PDCP, RLC and MAC. Until then, loss and delay results are unreliable.
3. Repeat over several seeds and report the spread (week 2 used single runs).

### 2.5 Mobility

### 2.6 Handover

### 2.7 Packet Scheduling

### 2.8 Interference and Spectrum Allocation

Start with downlink data reception. Use the selected channel model to calculate
interference power and SINR for the target UE on each allocated resource block
(RB). Keep Simu5G's built-in interference calculation available as a reference.

| Model | Calculation | Validation case |
|---|---|---|
| 1. Constant interference | Use a fixed interference power per RB across the selected cases. | Reproduce the calibration case, then quantify the error as neighbor activity changes. |
| 2. Aggregate received power | Sum the received powers of co-channel neighbors that transmit anywhere in the slot. Assume every active neighbor overlaps all of the target's RBs in that slot. | Verify the power sum with zero, one, and two active neighbors. |
| 3. Resource overlap | Sum the received powers of neighbors transmitting on the target's RB in the same slot. | Check agreement with Model 2 at full overlap and check the affected RBs under partial overlap. |
| 4. Resource overlap with fading | Apply normalized Rayleigh or Rician power gains to the desired and interfering links. Expose the two fading variants as separate selections. | Use matched random draws and compare SINR and outage over repeated seeds. Record the Rician K-factor and the time and frequency correlation assumptions. |

Treat spectrum assignments and scheduling grants as inputs to the interference
calculation. Use carrier, slot, and RB identifiers to match simultaneous
co-channel transmissions. Use the serving-cell association and the link gains
from Section 2.2 to convert per-RB transmit powers to received powers. Keep the
power reference planes and units consistent across links. Apply each propagation
or fading effect once, including when a supplied trace already contains it.
Spectrum assignment and scheduling decisions stay with the modules that produce
the grants.

#### Interference and SINR equations

For the target UE, let $t$ be the slot, $r$ the resource block, $s$ the
serving cell, and $\mathcal{J}$ the set of co-channel neighbors. Let
$P_j(t,r)$ be cell $j$'s transmit power allocated to one RB in watts and
$g_j(t,r)$ its dimensionless power gain to the target before any fading
added by Model 4. For the full-overlap assumption in Model 2, use the
neighbor's configured per-RB transmit power on each target RB. Define the
received serving power $S=P_sg_s$ and the received neighbor power
$Q_j=P_jg_j$, with slot and RB indices omitted below. Let $N$ be receiver
noise power in watts over one RB.

Write $a_j(t,r)=1$ if neighbor $j$ transmits on RB $r$ during slot $t$,
and $0$ otherwise. Its slot-wide activity is $A_j(t)=\max_r a_j(t,r)$.
The resulting interference powers are

$$
\begin{aligned}
I_1(t,r) &= I_0, \qquad I_0 \ge 0, \\
I_2(t,r) &= \sum_{j\in\mathcal{J}} A_j(t)\,Q_j, \\
I_3(t,r) &= \sum_{j\in\mathcal{J}} a_j(t,r)\,Q_j, \\
I_4(t,r) &= \sum_{j\in\mathcal{J}} a_j(t,r)\,Q_j\,F_j(t,r).
\end{aligned}
$$

Here $F_j$ is a normalized fading power gain. For independent standard
normal draws $X_j,Y_j$ on a link, the pilot uses

$$
F_j=\frac{(X_j+\sqrt{2K})^2+Y_j^2}{2(1+K)}.
$$

Use $K=0$ for Rayleigh fading and $K=10^{6/10}$ for the pilot's Rician
setting of 6 dB. The pilot draws independent gains for different links and
1 ms slots, with one gain shared across the RBs of each link in a slot.
Apply the same gain definition to the serving link $F_s$.

$$
\operatorname{SINR}_m(t,r)=\frac{S}{N+I_m(t,r)} \quad (m=1,2,3),
\qquad
\operatorname{SINR}_4(t,r)=\frac{S\,F_s(t,r)}{N+I_4(t,r)}.
$$

Combine signal, interference, and noise in linear units. For a single sample,
convert the ratio to dB as $10\log_{10}(\operatorname{SINR})$.

The standalone three-cell Simu5G pilot already runs all four models during
target downlink decoding. It uses the native calculation for channel-quality
feedback (CQI). Reuse its stationary scenario and expected results as the first
regression fixture, then connect the receiver calculation to the configured link
gains and spectrum grants in this repository. Validate the composition with
known gains before using propagation traces. The ns-3 comparison currently has
a trace-based Model 1 analysis. Receiver-side ns-3 implementations are planned
for matched cross-framework experiments.

Export interference power and target data SINR with explicit units, alongside
decode outcomes and delivered throughput where available. Average linear SINR
over measured target RB-time before converting to dB. Fix the outage threshold
before running the fading cases and report the spread across seeds.

### 2.9 Core Network and Backhaul

### 2.10 Beam Management

Steer each gNB's downlink with a planar antenna array. Simu5G 1.3.0 has no
beamforming. It does apply a per-link angular attenuation for sector antennas
in `getSINR`, `getRSRP` and `computeDownlinkInterference`. The beam hook
(`native/Beam.h`) replaces the gNB antenna gain with a beam gain right after each
of those three places, so the desired signal, CQI, RSRP and neighbor
interference all see the beam.

| Model | Steering | Role |
|---|---|---|
| `ideal` | Exact UE angles | Upper bound |
| `codebook` | Best of `beams` azimuth × `rows` zenith beams, in every calculation | Perfect selection from a finite codebook |
| `sweep` | Codebook choice at the first calculation of each `sweep_period_ns` window, held for that window per gNB–UE pair | SSB-style sweeping: beams go stale as UEs move, at a resource cost |

Each gNB is a site with three panels, facing 0°, 120° and 240° from
`boresight_deg`. The panel nearest in azimuth serves the UE. The panels mirror
each other, so no other panel offers a better beam. The codebook of each panel
pairs azimuths $-60^\circ+120^\circ(k+\tfrac12)/B$ with zeniths
$\arccos(-(j+\tfrac12)/R)$. An array's beams have equal width in $\cos\theta$, so
the zenith beams are evenly spaced there. A single-row array cannot tilt and uses
$90^\circ$. `beam_index` is $(pB+k)R+j$ for panel $p$.

Let $\phi$ be the azimuth from the gNB to the UE relative to the panel's
boresight, and $\theta$ the zenith angle, where 90° is the horizon. The
element follows TR 38.901 Table 7.3-1, with
$A_H=-\min(12(\phi/65^\circ)^2,30)$ and
$A_V=-\min(12((\theta-90^\circ)/65^\circ)^2,30)$. The element gain is
$G_E=8-\min(-(A_H+A_V),30)$ dBi. A half-wavelength array of
$R\times C$ elements steered to $(\phi_0,\theta_0)$ has the gain

$$
G=G_E+10\log_{10}\frac{F_C(x)\,F_R(y)}{RC},\qquad
F_n(u)=\frac{\sin^2(nu/2)}{\sin^2(u/2)},
$$

with $x=\pi(\sin\theta\sin\phi-\sin\theta_0\sin\phi_0)$ and
$y=\pi(\cos\theta-\cos\theta_0)$. The peak is $8+10\log_{10}(RC)$ dBi.
Simu5G uses `antennGainEnB` for both the downlink and the gNB's uplink reception,
so the INI keeps it and each downlink hook subtracts it again. Generated traces
contain `antenna_gain_dbi` for both directions. The runner passes it in
`NETWORK_SIM_BEAM_TRACE_GAIN` and the hook subtracts it too. A run with beams
therefore differs from one without only in the downlink hook.

Interfering gNBs point at the UE they last served with downlink data. Before
that, only the element gain applies. gNB `i` is Simu5G MacNodeId `i + 1`.
Python passes the settings through `NETWORK_SIM_BEAM*` environment variables.
The hook writes one `beam.csv` row (`time_ns,gnb,ue,beam_index,gain_db`) per
downlink data reception. These rows become the `beam_gain` and `beam_index`
metrics. With `sweep`, the manifest reports
`beam_overhead` $=4BR\min(20,N)/(14\,T\,N)$. Here $B$ is the number of azimuth
beams, $R$ the number of rows, $N$ the number of resource blocks and $T$ the
sweep period in ms, with one SSB of 4 symbols × 20 RBs per beam and 14 symbols
per 1 ms slot. The three panels are assumed to sweep at the same time. Validation
rejects a sweep above 1. An exhaustive sweep of narrow beams is expensive, so
real networks sweep a few wide SSB beams and refine them with CSI-RS.

Validation:

1. Unit test (`native/beam_test.cpp`). It covers peak gain, off-beam loss, a
   sweep beam held within a period and re-picked at the next, interferer
   steering, and finite gain for co-located positions. All around a site, the
   codebook must stay within 2 dB of `ideal`.
2. A fixture run with one gNB and a stationary UE at known angles.
   `beam_gain` should match the formula within 0.1 dB.
3. `scenarios/beam-pilot.json`. Compare `ideal`, `codebook` and `sweep` at
   several sweep periods on serving SINR and throughput. Then compare omni
   and beamformed interference power.

Not modeled: beam failure recovery, MU-MIMO, multipath angles from ray
tracing, sweep overhead in the scheduler, and uplink beams.

## 3. Benchmarking and Evaluation

Apply the same benchmark workflow to every simulation aspect. Each module supplies its own workloads, metrics, and reference expectations. The Python runner executes those cases through the normal simulation interface and collects comparable evidence across runs.

### 3.1 Shared benchmark specification

A benchmark case records the scenario and module configuration, baseline or reference, controlled inputs, parameters to vary, seeds, measurement window, required metrics and units, and pass criteria. Use stable case IDs and save the resolved run configuration with the results. A case declares which metrics apply and which capabilities it requires. An unavailable metric is reported as such. A missing required metric fails the case.

For each new module, add one deterministic fixture with a known result, one integration case with its dependencies, and one scale sweep where relevant. Use built-in or scripted dependencies to isolate the module. Then test the same implementation with the configured production models to observe interactions. Verify that the Python-launched upstream reference scenario matches a direct run using the same inputs.

### 3.2 Correctness, reproducibility, and model validity

1. **Check the contract.** Verify units, identifiers, timestamp boundaries, valid ranges, and handling of missing or conflicting inputs. Check that supported defaults and disabled modes produce the documented behavior.
2. **Check behavior against a reference.** Use a hand calculation, an analytical result, a deterministic reference trace, or a trusted implementation appropriate to the aspect. Declare numerical tolerances and event timing windows before running the case. Test both normal and boundary conditions.
3. **Check module interactions.** Change one model or input at a time where possible. Verify that downstream modules receive the expected values and that system invariants hold. For packet accounting, reconcile unique sent packets with delivered, dropped, and in-flight packets at the cutoff wherever those outcomes are observable.
4. **Check repeatability.** Rerun deterministic cases with the same build, settings, and seed. Compare canonical results after excluding wall-clock metadata. For stochastic comparisons, use matched seed lists, document RNG stream mappings, and calculate uncertainty across independent runs. Capture per-seed differences for paired comparisons.
5. **Check fidelity for the intended use.** Compare against measured data or an independent reference where available. If parameters are calibrated to measurements, evaluate on held-out data. Where validation is limited to synthetic or analytical cases, report that evidence and the conclusions it supports.

| Simulation aspect | Example correctness case | Example workload or outcome |
|---|---|---|
| Cell topology | Check expected nodes, links, routes, and reachability in a hand-built graph. | Sweep cells or links and record initialization time and memory. |
| User traffic | Verify packet sizes and interarrival times against a scripted source. | Sweep flow count and burst size. Measure offered load and delivery ratio. |
| Mobility | Check positions and timestamps against known waypoints and bounds. | Sweep moving UEs and waypoint density. Measure update cost and trajectory error. |
| Handover | Feed a scripted measurement crossing and verify the expected association sequence and timing. | Sweep crossing rates. Measure handover frequency and interruption under continuous offered traffic. |
| Packet scheduling | Check grants against queue state, priorities, and the available resource budget. | Sweep active UEs and offered load. Measure goodput, delay, fairness, and scheduling cost. |
| Interference and spectrum | Toggle a known co-channel interferer and compare SINR with a linear-power calculation. | Sweep active interferers and carriers. Measure SINR and event-loop cost. |
| Core network and backhaul | Send traffic over a known bottleneck and verify forwarding, delay, and queue behavior. | Sweep offered load and link capacity. Measure goodput, loss, and delay. |
| Radio propagation | Compare free-space gain and a one-reflection scene against analytical references. | Sweep scene complexity and trace density. Measure gain error, preprocessing time, and trace size. |

### 3.3 Performance and end-to-end outcomes

Measure input preparation, engine initialization, event execution, and results processing separately. Where applicable, record module-specific preprocessing time, event counts, events per second, simulated seconds per wall-clock second, peak CPU memory, GPU memory, output size, and worker throughput. For an interactive adapter, also record decision round-trip latency at the intended callback frequency.

Use a smoke workload, a representative scenario, and a scale sweep. Compare builds on the same hardware with matched simulation horizons, seeds, and recording settings. Report event counts alongside runtime since a change in model behavior can change the amount of simulated work. Use equivalent inputs and outputs in an isolated fixture when measuring implementation overhead. Report cold and cached runs separately, repeat performance configurations, and summarize the median and spread. Establish regression thresholds after measuring baseline variation and setting a turnaround budget.

For end-to-end cases, define goodput as unique application payload delivered per measurement window and delay as receive time minus send time. Declare warm-up, drain, and cutoff rules. Add decision-specific outcomes such as grant utilization, handover interruption, or coverage error when the scenario supports them. Publish raw results, test verdicts, scenario and input hashes, versions, build settings, and hardware so changes can be compared across module revisions.

### 3.4 First worked example — radio propagation

1. **Validate the trace interface.** Use a hand-written two-cell trace to check exact lookup at a sample boundary, all link directions used by the scenario, and rejection of incomplete input.
2. **Validate propagation effects.** Compare an unobstructed isotropic link against Friis in its applicable regime, with an initial target of 0.1 dB for the controlled case. Compare transmission through one slab against a material calculation. Verify the path length and delay of one reflection against image-method geometry. Enable one effect at a time.
3. **Validate integration.** Feed known gains into the simulator and independently check received power and SINR for serving and interfering cells. Use a synthetic crossing to verify handover timing against the configured decision cadence. Then compare the built-in and trace-backed channels with the same route, traffic, and seeds.
4. **Evaluate fidelity and cost.** Halve the trace sampling interval and increase solver effort separately. Check whether power, handover location, and network outcomes converge within declared tolerances. Measure solver runtime and memory separately from trace replay. Where measured received power is available, report bias and RMSE on held-out positions.

## Technical references

- [OMNeT++ simulation manual](https://doc.omnetpp.org/manual/index)
- [OMNeT++ kernel embedding](https://doc.omnetpp.org/manual/ch-embedding)
- [cppyy shared libraries and headers](https://cppyy.readthedocs.io/en/latest/toplevel.html)
- [Simu5G installation and release compatibility](https://github.com/Unipisa/Simu5G/blob/master/doc/src/install.rst)
- [Simu5G PHY and channel selection](https://simu5g.org/neddoc/simu5g.stack.phy.PhyBase.html)
- [Sionna RT path solver](https://nvlabs.github.io/sionna/rt/api/paths_solvers.html)
- [Sionna RT radio map solver](https://nvlabs.github.io/sionna/rt/api/radio_map_solvers.html)
