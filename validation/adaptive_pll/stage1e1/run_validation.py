#!/usr/bin/env python3
"""Disconnected validation of the firmware-oriented single-precision PLL."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import hashlib
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
LIB = ROOT / "lib" / "adaptive_pll"
STAGE1C = ROOT / "validation" / "adaptive_pll" / "stage1c"
PACKAGE = ROOT / "validation" / "adaptive_pll"
COMPILER = Path(
    r"C:\ProgramData\MATLAB\SupportPackages\R2026b"
    r"\3P.instrset\mingw_w64.instrset\bin\gcc.exe"
)
FLAGS = [
    "-std=c11", "-O0", "-fno-fast-math", "-Wall", "-Wextra", "-Werror",
    "-pedantic", "-DPLL_SINGLE_PRECISION=1",
]
PROVISIONAL_GATES = {
    "validity_mismatches": 0,
    "acquisition_sample_exact": True,
    "acquisition_time_difference_s_max": 0.005,
    "wrapped_phase_rmse_deg_max": 0.5,
    "wrapped_phase_max_abs_deg_max": 1.0,
    "frequency_max_abs_error_rad_s": 0.01,
    "amplitude_max_abs_error_deg": 0.1,
    "preacquisition_outputs_exact": True,
}

sys.path.insert(0, str(STAGE1C))
from run_validation import (  # noqa: E402
    compare_outputs,
    load_c_outputs,
    load_golden_outputs,
    load_samples,
)


def run(command: list[str], env: dict[str, str] | None = None) -> str:
    return subprocess.run(
        command, check=True, capture_output=True, text=True, env=env
    ).stdout


def require_gates(metrics: dict, label: str) -> None:
    checks = metrics["candidate_criteria"]
    failed = [key for key, value in checks.items() if not value]
    if failed:
        raise RuntimeError(f"{label}: provisional comparison gates failed: {failed}")


def verify_reference_artifacts() -> tuple[int, str]:
    stage1b_provenance = json.loads(
        (PACKAGE / "provenance.json").read_text(encoding="utf-8")
    )
    stage1c_provenance = json.loads(
        (STAGE1C / "provenance.json").read_text(encoding="utf-8")
    )
    checks: list[tuple[Path, str]] = []
    for item in stage1b_provenance["datasets"]:
        checks.append((PACKAGE / "data" / item["file"], item["sha256"]))
    for key in ("stage1b_artifact_hashes_before", "stage1b_artifact_hashes_after"):
        for relative, expected in stage1c_provenance[key].items():
            checks.append((PACKAGE / Path(relative), expected))
    for relative, expected in stage1c_provenance["stage1c_source_hashes"].items():
        checks.append((STAGE1C / relative, expected))
    for item in stage1c_provenance["datasets"]:
        checks.append((
            PACKAGE / "data" / Path(item["name"]).name,
            item["sha256"],
        ))
        checks.append((
            PACKAGE / Path(item["python_golden_csv"]),
            item["python_golden_csv_sha256"],
        ))
        for artifact in item["c_outputs"].values():
            checks.append((
                STAGE1C / Path(artifact["path"]),
                artifact["sha256"],
            ))
    for path, expected in checks:
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != expected:
            raise RuntimeError(f"reference artifact hash mismatch: {path}")

    model_path = Path(stage1b_provenance["model"]["path"])
    chart_entry = stage1b_provenance["referenceChart"]["embeddedSourceMember"]
    with zipfile.ZipFile(model_path) as model:
        chart_xml = ET.fromstring(model.read(chart_entry))
    script_element = next(
        (element for element in chart_xml.iter()
         if element.attrib.get("Name") == "script"),
        None,
    )
    if script_element is None:
        raise RuntimeError("adaptive PLL Stateflow script not found in local model")
    script = "".join(script_element.itertext()).encode("utf-8")
    chart_hash = hashlib.sha256(script).hexdigest()
    expected_chart_hash = stage1b_provenance["referenceChart"]["stage1AExpectedSha256"]
    if chart_hash != expected_chart_hash or not stage1b_provenance["referenceChart"]["stage1AHashVerified"]:
        raise RuntimeError(f"Stage 1A chart hash mismatch: {chart_hash}")
    return len(checks), chart_hash


def main() -> int:
    if not COMPILER.is_file():
        raise RuntimeError(f"existing MATLAB host C compiler not found: {COMPILER}")
    source = LIB / "src" / "adaptive_pll.c"
    replay = STAGE1C / "c_replay.c"
    interface_test = LIB / "tests" / "firmware_interface_test.c"
    child_env = os.environ.copy()
    child_env["PATH"] = str(COMPILER.parent) + os.pathsep + child_env.get("PATH", "")
    verified_artifact_count, chart_hash = verify_reference_artifacts()

    with tempfile.TemporaryDirectory(prefix="adaptive-pll-stage1e1-") as temporary:
        temp = Path(temporary)
        replay_exe = temp / "firmware_pll_replay.exe"
        test_exe = temp / "firmware_interface_test.exe"
        base = [
            str(COMPILER), *FLAGS, "-I", str(LIB / "src"), str(source),
        ]
        run([*base, str(replay), "-lm", "-o", str(replay_exe)], child_env)
        test_build = run([
            *base, str(interface_test), "-lm", "-o", str(test_exe),
        ], child_env)
        interface_results = run([str(test_exe)], child_env).strip()
        print(interface_results)
        reference_self_tests = run([str(replay_exe), "--self-test"], child_env).strip()
        print(reference_self_tests)

        summary = []
        provenance = json.loads(
            (PACKAGE / "provenance.json").read_text(encoding="utf-8")
        )
        for dataset in provenance["datasets"]:
            name = dataset["file"]
            source_csv = PACKAGE / "data" / name
            samples = load_samples(source_csv)
            new_output_path = temp / name.replace(".csv", "_firmware.csv")
            repeat_output_path = temp / name.replace(".csv", "_repeat.csv")
            run([str(replay_exe), str(source_csv), str(new_output_path)], child_env)
            run([str(replay_exe), str(source_csv), str(repeat_output_path)], child_env)
            if new_output_path.read_bytes() != repeat_output_path.read_bytes():
                raise RuntimeError(f"{name}: independent replay was not byte-repeatable")

            new_outputs = load_c_outputs(new_output_path, samples)
            stage1c_path = (
                STAGE1C / "results" / "c_single"
                / (Path(name).stem + "_output.csv")
            )
            stage1c_outputs = load_c_outputs(stage1c_path, samples)
            python_path = PACKAGE / "results" / (Path(name).stem + "_comparison.csv")
            python_outputs = load_golden_outputs(python_path, samples)
            times = [sample.time_s for sample in samples]
            against_python = compare_outputs(
                python_outputs, [item.estimate for item in new_outputs], times
            )
            against_stage1c = compare_outputs(
                [item.estimate for item in stage1c_outputs],
                [item.estimate for item in new_outputs], times
            )
            require_gates(against_python, name + " vs Stage 1B Python")
            require_gates(against_stage1c, name + " vs Stage 1C C")
            summary.append({
                "dataset": name,
                "samples": len(samples),
                "first_acquisition_sample": against_python["estimate_first_valid_sample"],
                "first_acquisition_time_s": (
                    times[against_python["estimate_first_valid_sample"]]
                    if against_python["estimate_first_valid_sample"] is not None
                    else None
                ),
                "validity_mismatches_vs_python": against_python["validity_mismatches"],
                "preacquisition_outputs_exact_vs_python": against_python["preacquisition_outputs_match"],
                "phase_rmse_deg_vs_python": against_python["phase_rmse_deg"],
                "phase_max_abs_deg_vs_python": against_python["phase_max_abs_error_deg"],
                "frequency_max_abs_error_rad_s_vs_python": against_python["frequency_max_abs_error_rad_s"],
                "amplitude_max_abs_error_deg_vs_python": against_python["amplitude_max_abs_error_deg"],
                "validity_mismatches_vs_stage1c": against_stage1c["validity_mismatches"],
                "phase_rmse_deg_vs_stage1c": against_stage1c["phase_rmse_deg"],
                "phase_max_abs_deg_vs_stage1c": against_stage1c["phase_max_abs_error_deg"],
                "frequency_max_abs_error_rad_s_vs_stage1c": against_stage1c["frequency_max_abs_error_rad_s"],
                "amplitude_max_abs_error_deg_vs_stage1c": against_stage1c["amplitude_max_abs_error_deg"],
                "preacquisition_outputs_exact_vs_stage1c": against_stage1c["preacquisition_outputs_match"],
                "repeatable": True,
            })

        after_artifact_count, after_chart_hash = verify_reference_artifacts()
        if (after_artifact_count, after_chart_hash) != (
            verified_artifact_count, chart_hash
        ):
            raise RuntimeError("reference artifacts changed during Stage 1E.1 validation")
        print(json.dumps({
            "reference_artifact_hashes_verified": verified_artifact_count,
            "reference_artifact_hashes_reverified": after_artifact_count,
            "stage1a_chart_sha256": chart_hash,
            "compiler": run([str(COMPILER), "--version"], child_env).splitlines()[0],
            "flags": FLAGS,
            "interface_test": interface_results,
            "interface_test_build_stderr": test_build,
            "provisional_gates": PROVISIONAL_GATES,
            "criteria_are_provisional": True,
            "all_ten_datasets_passed": len(summary) == 10,
            "results": summary,
        }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
