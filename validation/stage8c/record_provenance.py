"""Record Stage 8C source, result, toolchain and Git provenance."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
PROJECT = ROOT / "diagnostics" / "adaptive_fourier_benchmark"


def git(path: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(path), "--no-pager", *args],
                          check=True, text=True, encoding="utf-8",
                          capture_output=True).stdout.strip()


def main() -> None:
    dest = HERE / "final_manifest.json"
    if dest.exists():
        raise RuntimeError("Manifest destination exists")
    artifacts = {}
    for folder in (HERE, PROJECT):
        for path in sorted(folder.rglob("*")):
            if path.is_file() and path != dest and "__pycache__" not in path.parts:
                data = path.read_bytes()
                if path.suffix in (".c", ".h", ".py") and not data:
                    raise RuntimeError(f"Empty source: {path}")
                artifacts[str(path.relative_to(ROOT))] = {
                    "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    repositories = {}
    for name, folder in (("firmware", ROOT), ("thesis", ROOT.parent.parent / "Thesis")):
        repositories[name] = {"branch": git(folder, "branch", "--show-current"),
                              "commit": git(folder, "rev-parse", "HEAD"),
                              "status_porcelain": git(folder, "status", "--porcelain=v1", "--untracked-files=all")}
    if repositories["firmware"]["commit"] != "4410439217ed06fbeacb317b12dc42686c7f1046" or \
       repositories["thesis"]["commit"] != "b32a203cc031e2f2f481b6fc8347ed69e662921d":
        raise RuntimeError("Unexpected repository baseline")
    result = {
        "status": "incomplete disconnected benchmark preparation; no target execution",
        "created_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "repositories": repositories,
        "toolchain": "cached arm-none-eabi-gcc 12.3.1; Cortex-M4 soft ABI; -Os",
        "reference_manifest": str(ROOT / "validation" / "stage8b_v2" / "final_manifest.json"),
        "commands": [
            "python validation\\stage8c\\build_benchmark.py",
            "python validation\\stage8c\\host_probe.py",
            *[f"python -m unittest discover -s validation\\{x} -p test_*.py -v" for x in
              ("stage8b_v2", "excitation_scaling", "predictive_governor", "amplitude_regulator")],
            "python validation\\stage8c\\verify_preservation.py",
            "python validation\\stage8c\\record_provenance.py",
        ],
        "completion": {"host_tests": 23, "linked_images": 2, "target_measurements": "not performed",
                       "full_instrumentation_overhead": "not measured",
                       "nonzero_ki_integrated": "not tested",
                       "full_workload": "incomplete", "physical_validation": "not performed"},
        "artifacts_excluding_self_and_caches": artifacts,
    }
    with dest.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")
    print(f"Recorded {len(artifacts)} artifacts: {dest}")


if __name__ == "__main__":
    main()
