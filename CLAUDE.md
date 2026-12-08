# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

Run everything from the repository root: tests and default paths (`scenarios/`, `runs/`, `build/native/build.json`) are relative to it.

```sh
# Fast loop: no simulator, venv or third-party packages needed (Python >= 3.11)
python3 -m unittest discover -s tests -v
python3 -m unittest tests.test_pipeline.Pipeline.test_run_results_retry_and_cancel   # single test
python3 -m netsim.cli validate scenarios/reference.json   # print the resolved scenario

make test-local   # the Python tests plus CTests for the native/ headers (needs cmake)

# Full native toolchain
make cpp          # clone, build and patch OMNeT++/INET/Simu5G, write build/native/build.json
make build        # cpp + .venv with an editable install
make test         # build + test-local + pytest + benchmark --smoke (real simulations)
make benchmark    # full suite; SCENARIO=path selects another input
make propagation  # optional Sionna RT, only needed for `trace --scene`

python3 -m netsim.cli run scenarios/reference.json        # needs build/native/build.json
python3 -m netsim.cli gui                                 # http://127.0.0.1:8765
```

`make cpp` supports Linux (defaults to `gcc-15`/`g++-15`) and macOS (Apple Clang plus the Homebrew packages in `README.md`); `CC` and `CXX` override the compiler. Linux also needs OMNeT++'s system prerequisites. `JOBS` sets build parallelism (default 2). `NETWORK_SIM_DEPS_DIR` moves the dependency directory from `build/deps`; its path must not contain spaces. `OMNETPP_ROOT`, `INET_ROOT` and `SIMU5G_ROOT` select existing checkouts, which must be at the pinned tags and dedicated to this project because the build modifies them. No linter is configured.

## Architecture

Python compiles a JSON scenario into an OMNeT++ configuration, runs Simu5G as a subprocess, and normalizes its output. The runtime package uses only the standard library; keep Sionna and NumPy imports inside the `--scene` branch of `trace.generate`.

Run pipeline, all driven by `Runner` in `netsim/runner.py` (the CLI, GUI and benchmark are clients of it):

1. `scenario.resolve` validates schema v1, rejects unknown fields and fills in defaults.
2. `submit` creates `runs/<32-hex id>/` with copied inputs, `scenario.json`, one directory per seed containing an INI from `scenario.ini`, and `inputs.json` with input hashes.
3. A worker thread launches `opp_run` once per seed, using the paths in `build/native/build.json`, then exports with `opp_scavetool`.
4. `results.normalize` converts the export into `metrics.csv`. `manifest.json` is published before the terminal `status.json`.

The run directory is the only shared state. `status` and `cancel` work from another process because they read `status.json` and touch a `cancel` file. `retry` re-verifies input hashes and copies the original INI and NED instead of regenerating them.

### Cross-file contracts

- **Entity indexing.** Position in the scenario's `cells` and `ues` lists determines `gnb[i]` and `ue[i]`. Simu5G cell IDs are `i + 1`. `scenario.ini`, `native_input.py` and `results.py` each depend on this mapping to translate to and from stable IDs.
- **Traffic.** `resolve_traffic` turns `traffic` (one object or a list of groups) into a list of groups that claim UEs in list order; `flows` expands it to UDP flows, two per UE for `both`. A flow's position is its server app index, which differs from the UE index after a `both` group. Direction decides which end is the sender, so `ini` and `normalize` must agree on it. Code that adds UEs to a resolved scenario must also raise a group's `ue_count`. Groups live outside `ues` so that editing traffic does not invalidate gain traces.
- **Arrival default.** Poisson, except that a single `traffic` object without a `profile` stays periodic to preserve older scenarios.
- **Random streams.** If any group has random timing, all traffic apps use RNG 1. Fixed-timing scenarios must stay on the single default RNG: `UdpBasicApp` draws a number per packet, so moving it changes their results.
- **Metrics.** `METRICS` in `scenario.py` maps public names to OMNeT++ statistic names and units. A new metric may also need recording enabled in `ini` and a module filter in `normalize`, since the same statistic name is emitted by several modules. Three metrics bypass the OMNeT++ export and come from CSVs written by the native hooks: `received_power` from `radio.csv` (trace channel only), and `interference_power` and `data_sinr` from `interference.csv`.
- **Time and units.** Time is integer simulation nanoseconds, and field names carry units (`_ns`, `_hz`, `_m`, `_mps`).
- **GUI reference.** `netsim/gui_assets/reference.json` is a copy of `scenarios/reference.json`; keep them identical.

### Trace-backed channel

`trace.generate` writes downlink `gain.csv` plus a manifest, using Friis or Sionna RT. `check_trace` (called from `resolve`) binds the trace to the scenario by hashing duration, cells, UEs and carrier, so changing any of those requires regenerating the trace. At run time `write_native_trace` expands it into a table with reciprocal uplink rows. The table reaches the C++ hook through the `NETWORK_SIM_TRACE` and `NETWORK_SIM_RADIO` environment variables; without `NETWORK_SIM_TRACE`, the patched simulator uses its built-in channel.

Trace paths are relative to the scenario file in the CLI, but to the launch directory in the GUI, which also rejects paths outside it.

### Downlink interference models

The scenario's `interference.model` selects `native` (default), `constant`, `aggregate`, `overlap`, `rayleigh` or `rician`. It affects downlink data decoding only; channel-quality feedback and uplink keep Simu5G's native calculation. `Runner._run` passes the selection, parameters and per-seed fading seed through `NETWORK_SIM_*` environment variables read by `native/Interference.h`, not through the INI. Model names are listed in both `INTERFERENCE_MODELS` (`scenario.py`) and `parseInterferenceModel` (`Interference.h`).

### Native hooks

The hooks are not a separate library. `scripts/patch_simu5g.py` text-patches `LteRealisticChannelModel.cc` and `.h` in the Simu5G checkout and copies the headers from `native/` beside them. `make cpp` always recopies the headers, but skips the trace and interference patches once `#include "TraceHook.h"` or `#include "Interference.h"`, respectively, is present in the `.cc`. After changing the patch script, restore both files in the checkout (`build/deps/simu5g` by default) before rebuilding.

`build.json` advertises the installed hooks as `trace_channel` and `interference_models`. `submit` rejects scenarios that need a missing hook, so a build made before a hook was added needs `make cpp` again.

### Tests

`tests/test_pipeline.py` exercises the runner with fake `opp_run` and `opp_scavetool` scripts, so passing local tests says nothing about whether the generated INI works in Simu5G. Use `make test` for changes to `ini`, `Reference.ned` or the native hooks. Its smoke benchmark uses the native interference model by default, so also run `scenarios/interference-pilot.json` for interference changes. `tests/test_gui.py` drives the HTTP handler without a socket, including its Host/Origin checks.

## Project status

`IMPLEMENTATION.md` is the design plan, not a description of current code. For example, its cppyy adapter and traffic warm-up window are not implemented, and several sections are empty headings. The "Verification status" section of `README.md` lists what has been validated and what is pending.
