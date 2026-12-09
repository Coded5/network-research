import hashlib
import json
import os
import platform
import subprocess
from pathlib import Path

roots = {name: Path(os.environ[name + "_ROOT"]) for name in ("OMNETPP", "INET", "SIMU5G")}
omnet, inet, simu = roots.values()
darwin = platform.system() == "Darwin"
suffix = ".dylib" if darwin else ".so"
library_path_env = "DYLD_LIBRARY_PATH" if darwin else "LD_LIBRARY_PATH"
files = [omnet / "bin/opp_run", omnet / "bin/opp_scavetool",
         inet / f"src/libINET{suffix}", simu / f"src/libsimu5g{suffix}"]
hashes = {}
for file in files:
    with file.open("rb") as stream:
        hashes[str(file)] = hashlib.file_digest(stream, "sha256").hexdigest()
manifest = {
    "opp_run": str(files[0]),
    "scavetool": str(files[1]),
    "ned_paths": [str(root / "src") for root in (inet, simu)],
    "libraries": [str(file) for file in files[2:]],
    "library_paths": [str(omnet / "lib"), str(inet / "src"), str(simu / "src")],
    "library_path_env": library_path_env,
    "revisions": {name: subprocess.check_output(
        ["git", "-C", root, "rev-parse", "HEAD"], text=True).strip()
        for name, root in roots.items()},
    "versions": {"OMNETPP": "6.1.0", "INET": "4.5.4", "SIMU5G": "1.3.0"},
    "compiler": subprocess.check_output([os.environ["CXX"], "--version"], text=True).splitlines()[0],
    "mode": "release",
    "hardware": platform.uname()._asdict(),
    "binary_sha256": hashes,
    "trace_channel": True,
    "interference_models": True,
    "beam_models": True,
}
out = Path("build/native/build.json")
temporary = out.with_suffix(".tmp")
temporary.write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")
temporary.replace(out)
