"""Verify preserved evidence and write a new offline-validation manifest."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import platform
import re
import sqlite3
import subprocess
from pathlib import Path

from run_reference_pipeline import ROOT, LOOKUP, EXPECTED_LOOKUP, source_inventory

HERE = Path(__file__).resolve().parent
SESSION = Path.home() / ".copilot" / "session-state" / "6188c93d-d4a9-4be1-9a2c-4b9076dbea28" / "files"
HISTORICAL = Path.home() / "AppData" / "Local" / "Temp" / (
    "1798088460597-copilot-tool-output-17060-eb2e3493-0084-4447-aa1b-463280b6111f.txt")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), "--no-pager", *args], check=True,
                          capture_output=True, text=True, encoding="utf-8").stdout.strip()


def main() -> None:
    output = HERE / "final_manifest.json"
    if output.exists():
        raise RuntimeError("Final manifest already exists")
    before = source_inventory()
    checkpoint = json.loads((HERE / "resume_manifest.json").read_text(encoding="utf-8"))
    for path, entry in checkpoint["artifacts"].items():
        file = HERE / path
        if not file.is_file() or file.stat().st_size != entry["bytes"] or digest(file) != entry["sha256"]:
            raise RuntimeError(f"Checkpoint artifact changed: {path}")
    baseline = {}
    names = ("stage3-baseline-hashes.json", "stage3-diagnostic-hashes.json",
             "stage4-baseline-hashes.json", "stage8a-preservation.json", "stage8b-baseline.json")
    for name in names:
        file = SESSION / name
        entries = json.loads(file.read_text(encoding="utf-8"))
        for path, expected in entries.items():
            if not Path(path).is_file() or digest(Path(path)) != expected:
                raise RuntimeError(f"Preservation mismatch: {path}")
        baseline[name] = {"files_verified": len(entries), "manifest_sha256": digest(file)}
    for name in ("model", "dictionary", "scheduler_table"):
        entry = checkpoint["reference"][name]
        if digest(Path(entry["path"])) != entry["sha256"]:
            raise RuntimeError(f"Reference changed: {name}")
    if digest(LOOKUP) != EXPECTED_LOOKUP:
        raise RuntimeError("Scheduler lookup changed")
    text = HISTORICAL.read_text(encoding="utf-8")
    historical = re.findall(r"^FILE (validation\\stage8b\\results\\\S+) bytes (\d+).*? sha256 ([a-f0-9]{64})", text, re.M)
    if len(historical) != 50:
        raise RuntimeError("Historical result inventory incomplete")
    for path, size, expected in historical:
        file = ROOT / path
        if not file.is_file() or file.stat().st_size != int(size) or digest(file) != expected:
            raise RuntimeError(f"Historical result changed: {path}")
    db = Path.home() / ".copilot" / "session-store.db"
    with sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True) as connection:
        record = connection.execute(
            "select assistant_response from turns where session_id=? and turn_index=?",
            ("6188c93d-d4a9-4be1-9a2c-4b9076dbea28", 31)).fetchone()
    if not record:
        raise RuntimeError("Recorded timestamp inventory unavailable")
    rows = re.findall(r"^\| \[([^\]]+)\]\(<(C:/[^>]+/validation/stage8b/[^>]+)>\) \| (\d+) \| (\d\d:\d\d:\d\d) \|", record[0], re.M)
    if len(rows) != 57 or len([p for p in (ROOT / "validation" / "stage8b").rglob("*") if p.is_file()]) != 57:
        raise RuntimeError("Historical 57-file inventory changed")
    for name, path, size, time in rows:
        file = Path(path.replace("/", "\\"))
        info = file.stat()
        observed = dt.datetime.fromtimestamp(info.st_mtime, dt.timezone(dt.timedelta(hours=2))).strftime("%Y-%m-%d %H:%M:%S")
        if info.st_size != int(size) or observed != "2026-12-24 " + time:
            raise RuntimeError(f"Historical size or timestamp changed: {name}")
    if sum(int(size) == 0 for _, _, size, _ in rows) != 7:
        raise RuntimeError("Unexpected empty-placeholder inventory")
    first = json.loads((HERE / "phase_lifetime_600s" / "metrics.json").read_text())
    second = json.loads((HERE / "phase_lifetime_600s_repeat" / "metrics.json").read_text())
    if first["maxima"] != second["maxima"] or first["sample_csv_sha256"] != second["sample_csv_sha256"]:
        raise RuntimeError("Extended phase repeat differs")
    repositories = {}
    for label, path in (("firmware", ROOT), ("thesis", ROOT.parent.parent / "Thesis")):
        repositories[label] = {"path": str(path), "branch": git(path, "branch", "--show-current"),
                               "commit": git(path, "rev-parse", "HEAD"),
                               "porcelain_status": git(path, "status", "--porcelain=v1", "--untracked-files=all")}
    if repositories["firmware"]["commit"] != "4410439217ed06fbeacb317b12dc42686c7f1046" or \
       repositories["thesis"]["commit"] != "b32a203cc031e2f2f481b6fc8347ed69e662921d":
        raise RuntimeError("Repository baseline commit changed")
    artifacts = {}
    for file in sorted(HERE.rglob("*")):
        if file.is_file() and "__pycache__" not in file.parts and file != output:
            artifacts[str(file.relative_to(HERE))] = {"bytes": file.stat().st_size, "sha256": digest(file)}
    if source_inventory() != before:
        raise RuntimeError("Source changed during final verification; stop")
    manifest = {
        "status": "Disconnected numerical checkpoint; outstanding blockers, not physical readiness",
        "created_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "repositories": repositories, "reference": checkpoint["reference"],
        "lookup": {"path": str(LOOKUP), "sha256": EXPECTED_LOOKUP},
        "versions": {**checkpoint["versions"], "python": platform.python_version(),
                     "platform": platform.platform()},
        "configuration": {"sample_time_s": 0.005, "target_unit": "degrees",
                          "stroke_mm": 7.5, "regulator_ki": 0, "physical_operation": False},
        "preservation": {"manifests": baseline, "checkpoint_artifacts": len(checkpoint["artifacts"]),
                         "historical_results": 50, "historical_files_size_and_time": 57,
                         "zero_byte_placeholders": 7, "inventory_sha256": digest(HISTORICAL)},
        "commands": [
            "python validation\\stage8b_v2\\phase_lifetime.py --seconds 600 --output-dir validation\\stage8b_v2\\phase_lifetime_600s",
            "python validation\\stage8b_v2\\phase_lifetime.py --seconds 600 --output-dir validation\\stage8b_v2\\phase_lifetime_600s_repeat",
            "python validation\\stage8b_v2\\run_lifecycle_probe.py --output-dir validation\\stage8b_v2\\lifecycle_probe_results",
            "python validation\\stage8b_v2\\scaling_conservatism.py --output-dir validation\\stage8b_v2\\scaling_conservatism_results",
            "python validation\\stage8b_v2\\governor_conservatism.py --reference validation\\stage8b_v2\\reference_archived_combined.csv --high validation\\stage8b_v2\\archived_combined_results\\high.csv --mixed validation\\stage8b_v2\\archived_combined_results\\mixed.csv --output-dir validation\\stage8b_v2\\governor_conservatism_results",
            "python validation\\stage8b_v2\\plot_lifecycle.py --input validation\\stage8b_v2\\lifecycle_probe_results\\high.csv --scenario missing --output validation\\stage8b_v2\\lifecycle_state_diagnostics.png",
            "python validation\\stage8b_v2\\plot_diagnostics.py --reference validation\\stage8b_v2\\reference_archived_combined.csv --high validation\\stage8b_v2\\archived_combined_results\\high.csv --mixed validation\\stage8b_v2\\archived_combined_results\\mixed.csv --output validation\\stage8b_v2\\archived_diagnostics.png",
            *[command for dataset, stem, result, image in (
                ("L2_combined_samples.csv", "archived_l2_combined", "archived_l2_combined_results", "archived_l2_diagnostics.png"),
                ("L1_friction_samples.csv", "archived_friction", "archived_friction_results", "archived_friction_diagnostics.png"),
            ) for command in (
                f"python validation\\stage8b_v2\\make_archived_case.py --dataset {dataset} --output validation\\stage8b_v2\\fixture_{stem}.csv",
                f"python validation\\stage8b_v2\\run_reference_pipeline.py --input validation\\stage8b_v2\\fixture_{stem}.csv --output validation\\stage8b_v2\\reference_{stem}.csv",
                f"python validation\\stage8b_v2\\evaluate.py --input validation\\stage8b_v2\\fixture_{stem}.csv --reference validation\\stage8b_v2\\reference_{stem}.csv --output-dir validation\\stage8b_v2\\{result}",
                f"python validation\\stage8b_v2\\plot_diagnostics.py --reference validation\\stage8b_v2\\reference_{stem}.csv --high validation\\stage8b_v2\\{result}\\high.csv --mixed validation\\stage8b_v2\\{result}\\mixed.csv --output validation\\stage8b_v2\\{image}",
            )],
            "python -m unittest discover -s validation\\stage8b_v2 -p test_*.py -v",
            "python -m unittest discover -s validation\\excitation_scaling -p test_*.py -v",
            "python -m unittest discover -s validation\\predictive_governor -p test_*.py -v",
            "python -m unittest discover -s validation\\amplitude_regulator -p test_*.py -v",
            "python validation\\stage8b_v2\\finalize_manifest.py"
        ],
        "earlier_commands": checkpoint["commands"],
        "completion": {"regressions": {"stage8b_v2": 4, "scaling": 7, "governor": 6, "regulator": 6},
                       "phase_repeat_byte_identical": True, "lifecycle_fault_scenarios": 13,
                       "conservatism": "not established", "full_discrete_execution": "not established",
                       "nonzero_ki_integrated": "not tested", "embedded_timing": "not tested",
                       "physical_validation": "not performed"},
        "source_sha256": before, "artifacts_excluding_self_and_caches": artifacts,
        "self_hash": "omitted to avoid recursive self-reference"
    }
    with output.open("x", encoding="utf-8") as stream:
        json.dump(manifest, stream, indent=2)
        stream.write("\n")
    print(json.dumps({"manifest": str(output), "sha256": digest(output),
                      "artifact_count": len(artifacts), "preservation": manifest["preservation"]}, indent=2))


if __name__ == "__main__":
    main()
