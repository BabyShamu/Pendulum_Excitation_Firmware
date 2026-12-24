"""Record this additional, disconnected Stage 8C checkpoint."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DEST = HERE / "readiness_manifest.json"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def command(args: list[str], cwd: Path) -> str:
    return subprocess.run(args, cwd=cwd, check=True, capture_output=True,
                          text=True, encoding="utf-8").stdout.strip()


def main() -> None:
    if DEST.exists():
        raise RuntimeError(f"Destination exists: {DEST}")
    baseline = HERE / "final_manifest.json"
    old = json.loads(baseline.read_text(encoding="utf-8"))
    for name, info in old["artifacts_excluding_self_and_caches"].items():
        path = ROOT / name
        if path.stat().st_size != info["bytes"] or digest(path) != info["sha256"]:
            raise RuntimeError(f"Prior artifact changed: {path}")
    result = HERE / "duration_probe_results.json"
    repeat = HERE / "duration_probe_repeat.json"
    if result.read_bytes() != repeat.read_bytes():
        raise RuntimeError("Independent duration results differ")
    probe = HERE / "duration_probe.py"
    if json.loads(result.read_text(encoding="utf-8"))["probe_sha256"] != digest(probe):
        raise RuntimeError("Duration probe changed after execution")
    names = ("READINESS_CHECKPOINT.md", "duration_probe.py", "duration_probe_results.json",
             "duration_probe_repeat.json", "preservation_readiness_before.json",
             "preservation_readiness_after.json", "record_readiness.py", "final_manifest.json")
    artifacts = {}
    for name in names:
        path = HERE / name
        if not path.is_file() or path.stat().st_size == 0:
            raise RuntimeError(f"Missing or empty artifact: {path}")
        artifacts[name] = {"bytes": path.stat().st_size, "sha256": digest(path)}
    for name in ("high", "mixed"):
        for extension in ("elf", "bin"):
            path = HERE / "build" / name / f"benchmark.{extension}"
            artifacts[str(path.relative_to(HERE))] = {
                "bytes": path.stat().st_size, "sha256": digest(path)}
    compiler = Path(r"C:\ProgramData\MATLAB\SupportPackages\R2026b"
                    r"\3P.instrset\mingw_w64.instrset\bin\gcc.exe")
    thesis = ROOT.parent.parent / "Thesis"
    repositories = {}
    for name, folder in (("firmware", ROOT), ("thesis", thesis)):
        repositories[name] = {
            "branch": command(["git", "branch", "--show-current"], folder),
            "commit": command(["git", "rev-parse", "HEAD"], folder),
            "status_porcelain": command(["git", "status", "--porcelain=v1",
                                         "--untracked-files=normal"], folder),
        }
    manifest = {
        "status": "incomplete; no target or hardware access; baseline images not approved",
        "created_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "repositories": repositories,
        "host_python": sys.version,
        "host_compiler": command([str(compiler), "--version"], ROOT).splitlines()[0],
        "arm_build_manifest_sha256": digest(HERE / "build" / "manifest.json"),
        "commands": [
            "python validation\\stage8c\\duration_probe.py --output validation\\stage8c\\duration_probe_results.json",
            "python validation\\stage8c\\duration_probe.py --output validation\\stage8c\\duration_probe_repeat.json",
            "python -m unittest discover -s validation\\stage8b_v2 -p test_pipeline.py -v",
            "Pylance file syntax validation of duration_probe.py",
            "python validation\\stage8c\\record_readiness.py",
        ],
        "tests": {"duration_runs": 2, "duration_results_bit_identical": True,
                  "pipeline_unittest_cases": 1, "pipeline_precisions": 2},
        "artifacts_excluding_self": artifacts,
    }
    with DEST.open("x", encoding="utf-8") as stream:
        json.dump(manifest, stream, indent=2)
        stream.write("\n")
    print(f"Recorded {len(artifacts)} artifacts in {DEST}")


if __name__ == "__main__":
    main()
