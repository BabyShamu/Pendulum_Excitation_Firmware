"""Record the final disconnected 170 MHz build and host-test provenance."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BUILD = HERE / "build170_verified"
DEST = HERE / "manifest_170.json"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git(folder: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(folder), "--no-pager", *args],
                          check=True, capture_output=True, text=True,
                          encoding="utf-8").stdout.strip()


def main() -> None:
    if DEST.exists():
        raise RuntimeError(f"Destination exists: {DEST}")
    build = json.loads((BUILD / "manifest.json").read_text(encoding="utf-8"))
    for name, info in build["artifacts"].items():
        path = BUILD / name
        if path.stat().st_size != info["bytes"] or digest(path) != info["sha256"]:
            raise RuntimeError(f"Build artifact changed: {path}")
    for name, expected in build["source_sha256"].items():
        if digest(Path(name)) != expected:
            raise RuntimeError(f"Build input changed: {name}")
    files = [
        HERE / "REPORT_170.md", HERE / "build_170.py", HERE / "verify_170_output.py",
        HERE / "workload_probe.c", HERE / "test_170.py", HERE / "preservation_170_verified.json",
        HERE / "final_manifest.json", HERE / "readiness_manifest.json",
        HERE / "duration_probe_results.json", Path(__file__), BUILD / "manifest.json",
        ROOT / "diagnostics" / "adaptive_fourier_benchmark" / "v170" / "benchmark.c",
        ROOT / "diagnostics" / "adaptive_fourier_benchmark" / "v170" / "workload.h",
    ]
    artifacts = {}
    for path in files:
        if not path.is_file() or path.stat().st_size == 0:
            raise RuntimeError(f"Missing or empty file: {path}")
        artifacts[str(path.relative_to(ROOT))] = {
            "bytes": path.stat().st_size, "sha256": digest(path)}
    repositories = {}
    for name, folder in (("firmware", ROOT), ("thesis", ROOT.parent.parent / "Thesis")):
        repositories[name] = {"branch": git(folder, "branch", "--show-current"),
                              "commit": git(folder, "rev-parse", "HEAD"),
                              "status_porcelain": git(folder, "status", "--porcelain=v1",
                                                      "--untracked-files=normal")}
    result = {
        "status": "three images linked; target execution and hardware access not performed",
        "created_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "repositories": repositories,
        "python": sys.version,
        "arm_compiler": build["compiler"],
        "build_identity": build["build_identity"],
        "commands": ["python validation\\stage8c\\build_170.py",
                     "python -m unittest discover -s validation\\stage8c -p test_170.py -v",
                     "Pylance syntax validation of build_170.py, verify_170_output.py and test_170.py",
                     "python validation\\stage8c\\record_170.py"],
        "focused_test_count": 4,
        "build_artifacts_verified": len(build["artifacts"]),
        "build_inputs_verified": len(build["source_sha256"]),
        "artifacts_excluding_self": artifacts,
    }
    with DEST.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")
    print(f"Recorded {len(artifacts)} checkpoint artifacts")


if __name__ == "__main__":
    main()
