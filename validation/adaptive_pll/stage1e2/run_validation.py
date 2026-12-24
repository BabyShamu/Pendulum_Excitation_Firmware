#!/usr/bin/env python3
"""Disconnected Stage 1E.2 adapter, capture replay, and timing assessment."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import statistics
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
LIB = ROOT / "lib" / "adaptive_pll"
STAGE1E2 = ROOT / "validation" / "adaptive_pll" / "stage1e2"
CAPTURE_STEM = "stationary_D1EJDQO6OYXLII33_trial02"
CAPTURE_CSV = ROOT / "captures" / f"{CAPTURE_STEM}.csv"
CAPTURE_ARTIFACTS = {
    ROOT / "captures" / f"{CAPTURE_STEM}.bin":
        "ccd4f2c67cb5ceb300d69fb23158922cbf86c1d6fb3bea73ff9d7547a23d5100",
    ROOT / "captures" / f"{CAPTURE_STEM}.bin.capture.json":
        "1196935d5fb74bfc21a96789e3c5fc4ae33dccf9a4505a543a061efcd76a21b5",
    CAPTURE_CSV:
        "1178f50d2e1af61728ba44879498700d84a43795ff1aa28ec1adf89f7a1ec1b1",
    ROOT / "captures" / f"{CAPTURE_STEM}.report.json":
        "cde63eee00057babfe511b9d2ea3a954a85c18b60d75efcb7507ff9b53bcc44d",
}
COMPILER = Path(
    r"C:\ProgramData\MATLAB\SupportPackages\R2026b"
    r"\3P.instrset\mingw_w64.instrset\bin\gcc.exe"
)
FLAGS = [
    "-std=c11", "-O0", "-fno-fast-math", "-Wall", "-Wextra", "-Werror",
    "-pedantic", "-DPLL_SINGLE_PRECISION=1",
]
SAMPLE_PERIOD_US = 5000
SAMPLE_PERIOD_S = 0.005
OMEGA_RAD_S = 5.5
AMPLITUDE_RAD = math.radians(20.0)
STATUS_NAMES = {
    0: "accepted",
    1: "zero_invalid",
    2: "missing",
    3: "sensor_failure",
    4: "measurement_rejected",
    5: "stale",
    6: "nonfinite",
    7: "timing_rejected",
    8: "session_discontinuity",
    9: "session_metadata_discontinuity",
    10: "schedule_discontinuity",
    11: "attempt_discontinuity",
    12: "timestamp_discontinuity",
    13: "null_state",
}


def run(command: list[str], env: dict[str, str]) -> str:
    result = subprocess.run(
        command, capture_output=True, text=True, env=env
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"command failed ({result.returncode}): {command}\n{result.stderr}"
        )
    return result.stdout


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_capture_hashes() -> None:
    for path, expected in CAPTURE_ARTIFACTS.items():
        if not path.is_file():
            raise RuntimeError(f"Trial 02 artifact is missing: {path}")
        actual = sha256(path)
        if actual != expected:
            raise RuntimeError(
                f"Trial 02 artifact changed: {path} ({actual} != {expected})"
            )


def load_measurement_rows() -> list[dict[str, str]]:
    with CAPTURE_CSV.open(encoding="utf-8-sig", newline="") as stream:
        rows = [
            row for row in csv.DictReader(stream)
            if row["capture_phase"] == "measurement"
        ]
    if not rows:
        raise RuntimeError("Trial 02 has no measurement-phase rows")
    return rows


def bool_field(row: dict[str, str], key: str) -> bool:
    value = row[key].strip().lower()
    if value not in ("true", "false"):
        raise RuntimeError(f"unexpected {key} value: {row[key]}")
    return value == "true"


def write_input(path: Path, inputs: list[dict[str, int | float]]) -> None:
    with path.open("w", encoding="ascii", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        for item in inputs:
            writer.writerow([
                int(item["session_valid"]),
                int(item["session_index"]),
                int(item["schedule_index"]),
                int(item["attempt_index"]),
                int(item["scheduled_time_us"]),
                int(item["measured_time_us"]),
                f"{float(item['theta_rad']):.9g}",
                int(item["sample_available"]),
                int(item["read_attempted"]),
                int(item["attempt_index_valid"]),
                int(item["sensor_read_succeeded"]),
                int(item["measurement_valid"]),
                int(item["measurement_fresh"]),
                int(item["zero_reference_valid"]),
                int(item["timing_accepted"]),
            ])


def capture_inputs(rows: list[dict[str, str]]) -> list[dict[str, int | float]]:
    inputs = []
    for row in rows:
        valid = bool_field(row, "measurement_valid")
        inputs.append({
            "session_valid": 1,
            "session_index": int(row["session_index"]),
            "schedule_index": int(row["schedule_index"]),
            "attempt_index": int(row["attempt_index"]),
            "scheduled_time_us": int(row["scheduled_time_us_unwrapped"]),
            "measured_time_us": int(row["read_start_time_us_unwrapped"]),
            "theta_rad": math.radians(float(row["angle_deg"])),
            "sample_available": 1,
            "read_attempted": 1,
            "attempt_index_valid": 1,
            "sensor_read_succeeded": int(valid),
            "measurement_valid": int(valid),
            "measurement_fresh": 1,
            "zero_reference_valid": int(bool_field(row, "zero_valid")),
            "timing_accepted": 1,
        })
    return inputs


def execute_replay(
    executable: Path,
    inputs: list[dict[str, int | float]],
    directory: Path,
    label: str,
    env: dict[str, str],
) -> list[dict[str, str]]:
    input_path = directory / f"{label}_input.csv"
    output_path = directory / f"{label}_output.csv"
    write_input(input_path, inputs)
    run([str(executable), str(input_path), str(output_path)], env)
    with output_path.open(encoding="ascii", newline="") as stream:
        return list(csv.DictReader(stream))


def check_reference_agreement(
    outputs: list[dict[str, str]], label: str
) -> None:
    for index, row in enumerate(outputs):
        for candidate, reference in (
            ("valid", "reference_valid"),
            ("phase_rad", "reference_phase_rad"),
            ("frequency_rad_s", "reference_frequency_rad_s"),
            ("amplitude_rad", "reference_amplitude_rad"),
        ):
            if row[candidate] != row[reference]:
                raise RuntimeError(
                    f"{label}: adapter/reference mismatch at row {index}: "
                    f"{candidate}"
                )


def phase_error_rad(left: float, right: float) -> float:
    return (left - right + math.pi) % (2.0 * math.pi) - math.pi


def compare_traces(
    reference: list[dict[str, str]],
    candidate: list[dict[str, str]],
) -> dict[str, int | float | None]:
    mismatch = sum(
        row["valid"] != other["valid"]
        for row, other in zip(reference, candidate, strict=True)
    )
    first_reference_valid = next(
        (i for i, row in enumerate(reference) if row["valid"] == "1"), None
    )
    first_candidate_valid = next(
        (i for i, row in enumerate(candidate) if row["valid"] == "1"), None
    )
    paired = [
        (left, right)
        for left, right in zip(reference, candidate, strict=True)
        if left["valid"] == "1" and right["valid"] == "1"
    ]
    phase_errors = [
        math.degrees(phase_error_rad(
            float(right["phase_rad"]), float(left["phase_rad"])
        ))
        for left, right in paired
    ]
    frequency_errors = [
        abs(float(right["frequency_rad_s"]) - float(left["frequency_rad_s"]))
        for left, right in paired
    ]
    amplitude_errors_deg = [
        math.degrees(abs(
            float(right["amplitude_rad"]) - float(left["amplitude_rad"])
        ))
        for left, right in paired
    ]
    acquisition_elapsed_errors_s = [
        abs(float(right["acquisition_elapsed_s"])
            - float(left["acquisition_elapsed_s"]))
        for left, right in paired
    ]
    phase_rmse = (
        math.sqrt(sum(error * error for error in phase_errors) / len(phase_errors))
        if phase_errors else None
    )
    return {
        "validity_mismatches": mismatch,
        "reference_first_valid_sample": first_reference_valid,
        "candidate_first_valid_sample": first_candidate_valid,
        "paired_valid_samples": len(paired),
        "wrapped_phase_rmse_deg": phase_rmse,
        "wrapped_phase_max_abs_deg": max(map(abs, phase_errors), default=None),
        "frequency_max_abs_error_rad_s": max(frequency_errors, default=None),
        "amplitude_max_abs_error_deg": max(amplitude_errors_deg, default=None),
        "acquisition_elapsed_max_abs_error_s": max(
            acquisition_elapsed_errors_s, default=None
        ),
    }


def timing_summary(outputs: list[dict[str, str]]) -> dict[str, float | int]:
    intervals = [
        int(row["actual_interval_us"])
        for row in outputs[1:]
    ]
    errors = [value - SAMPLE_PERIOD_US for value in intervals]
    return {
        "interval_count": len(intervals),
        "mean_interval_us": statistics.mean(intervals),
        "interval_stddev_us": statistics.stdev(intervals),
        "maximum_absolute_interval_error_us": max(map(abs, errors)),
    }


def synthetic_inputs(
    rows: list[dict[str, str]], jitter_scale: float
) -> list[dict[str, int | float]]:
    first_time_us = int(rows[0]["read_start_time_us_unwrapped"])
    first_schedule_us = int(rows[0]["scheduled_time_us_unwrapped"])
    first_schedule_index = int(rows[0]["schedule_index"])
    first_attempt_index = int(rows[0]["attempt_index"])
    first_measurement_time_us = int(rows[0]["read_start_time_us_unwrapped"])
    inputs: list[dict[str, int | float]] = []
    for offset, row in enumerate(rows):
        recorded_elapsed_us = (
            int(row["read_start_time_us_unwrapped"]) - first_measurement_time_us
        )
        jitter_offset_us = recorded_elapsed_us - offset * SAMPLE_PERIOD_US
        actual_time_s = (
            offset * SAMPLE_PERIOD_S + jitter_scale * jitter_offset_us / 1e6
        )
        measured_time_us = first_time_us + round(actual_time_s * 1e6)
        inputs.append({
            "session_valid": 1,
            "session_index": int(row["session_index"]),
            "schedule_index": first_schedule_index + offset,
            "attempt_index": first_attempt_index + offset,
            "scheduled_time_us": first_schedule_us + offset * SAMPLE_PERIOD_US,
            "measured_time_us": measured_time_us,
            "theta_rad": AMPLITUDE_RAD * math.cos(OMEGA_RAD_S * actual_time_s),
            "sample_available": 1,
            "read_attempted": 1,
            "attempt_index_valid": 1,
            "sensor_read_succeeded": 1,
            "measurement_valid": 1,
            "measurement_fresh": 1,
            "zero_reference_valid": 1,
            "timing_accepted": 1,
        })
    return inputs


def main() -> int:
    if not COMPILER.is_file():
        raise RuntimeError(f"existing MATLAB host C compiler not found: {COMPILER}")
    verify_capture_hashes()
    rows = load_measurement_rows()
    if len(rows) != 6003:
        raise RuntimeError(f"unexpected Trial 02 sample count: {len(rows)}")
    if any(row["classification"] != "ok" for row in rows):
        raise RuntimeError("Trial 02 contains a non-ok measurement row")
    report = json.loads(
        (ROOT / "captures" / f"{CAPTURE_STEM}.report.json")
        .read_text(encoding="utf-8")
    )
    session_records = report.get("session_records", [])
    if len(session_records) != 1 or session_records[0].get("build_id") != "D1EJDQO6OYXLII33":
        raise RuntimeError("Trial 02 does not have the expected single firmware session")

    env = os.environ.copy()
    env["PATH"] = str(COMPILER.parent) + os.pathsep + env.get("PATH", "")
    with tempfile.TemporaryDirectory(prefix="adaptive-pll-stage1e2-") as temp_name:
        temp = Path(temp_name)
        executable = temp / "adapter_replay.exe"
        base = [
            str(COMPILER), *FLAGS, "-I", str(LIB / "src"),
            str(LIB / "src" / "adaptive_pll.c"),
        ]
        interface_test = temp / "firmware_interface_test.exe"
        run([
            *base, str(LIB / "tests" / "firmware_interface_test.c"),
            "-lm", "-o", str(interface_test),
        ], env)
        interface_output = run([str(interface_test)], env).strip()
        print(interface_output)
        run([
            *base, str(STAGE1E2 / "adapter_replay.c"),
            "-lm", "-o", str(executable),
        ], env)

        baseline_inputs = capture_inputs(rows)
        baseline = execute_replay(
            executable, baseline_inputs, temp, "trial02", env
        )
        check_reference_agreement(baseline, "Trial 02")
        if len(baseline) != len(rows):
            raise RuntimeError("Trial 02 replay output count mismatch")
        if any(row["accepted"] != "1" for row in baseline):
            raise RuntimeError("Trial 02 contains an adapter-rejected sample")
        if any(row["valid"] != "0" for row in baseline):
            raise RuntimeError("stationary Trial 02 unexpectedly acquired")

        metadata_inputs = [dict(item) for item in baseline_inputs]
        offsets = (0, 25, -25, 10, -10)
        for index, item in enumerate(metadata_inputs):
            item["measured_time_us"] = (
                int(item["measured_time_us"]) + offsets[index % len(offsets)]
            )
        metadata_only = execute_replay(
            executable, metadata_inputs, temp, "metadata_only", env
        )
        check_reference_agreement(metadata_only, "metadata-only perturbation")
        if any(
            (left["valid"], left["phase_rad"], left["frequency_rad_s"],
             left["amplitude_rad"])
            !=
            (right["valid"], right["phase_rad"], right["frequency_rad_s"],
             right["amplitude_rad"])
            for left, right in zip(baseline, metadata_only, strict=True)
        ):
            raise RuntimeError("metadata-only timestamps changed estimator math")
        if any(row["accepted"] != "1" for row in metadata_only):
            raise RuntimeError("metadata-only perturbation was unexpectedly rejected")

        nominal = execute_replay(
            executable, synthetic_inputs(rows, 0.0), temp, "synthetic_nominal", env
        )
        check_reference_agreement(nominal, "synthetic nominal")
        synthetic_timing = []
        for scale in (1.0, 5.0, 10.0):
            label = f"synthetic_jitter_{int(scale)}x"
            jittered = execute_replay(
                executable, synthetic_inputs(rows, scale), temp, label, env
            )
            check_reference_agreement(jittered, label)
            if any(row["accepted"] != "1" for row in jittered):
                raise RuntimeError(f"{label}: unexpected adapter rejection")
            synthetic_timing.append({
                "jitter_scale": scale,
                "timing": timing_summary(jittered),
                "estimator_difference_vs_nominal": compare_traces(
                    nominal, jittered
                ),
            })

        verify_capture_hashes()
        counts = Counter(STATUS_NAMES[int(row["status"])] for row in baseline)
        degrees = [float(row["angle_deg"]) for row in rows]
        result = {
            "firmware_id": "D1EJDQO6OYXLII33",
            "trial02_measurement_samples": len(rows),
            "trial02_single_session": session_records[0]["session_index"],
            "trial02_adapter": {
                "accepted_samples": sum(row["accepted"] == "1" for row in baseline),
                "valid_estimates": sum(row["valid"] == "1" for row in baseline),
                "status_counts": dict(counts),
                "maximum_stationary_amplitude_deg": max(map(abs, degrees)),
                "replay_timing": timing_summary(baseline),
                "adapter_matches_reset_reference": True,
                "below_one_degree_acquisition_threshold": max(map(abs, degrees)) < 1.0,
            },
            "metadata_only_timestamp_perturbation": {
                "description": (
                    "Original stationary angle samples retained; only measured "
                    "timestamp metadata changed. This tests adapter acceptance, "
                    "not PLL mathematical jitter sensitivity."
                ),
                "all_samples_accepted": all(
                    row["accepted"] == "1" for row in metadata_only
                ),
                "estimator_outputs_identical_to_unperturbed_replay": True,
            },
            "analytical_synthetic_timing_sensitivity": {
                "fixture": (
                    "20 degree, 5.5 rad/s cosine; angles are evaluated at "
                    "perturbed times derived from Trial 02 read-start interval "
                    "jitter; estimator still advances at its fixed 5 ms step."
                ),
                "nominal_first_valid_sample": compare_traces(
                    nominal, nominal
                )["candidate_first_valid_sample"],
                "cases": synthetic_timing,
                "limits": (
                    "One analytical sinusoid and one stationary timing pattern; "
                    "not dynamic hardware validation or a production acceptance gate."
                ),
            },
            "capture_hashes_unchanged": {
                str(path.relative_to(ROOT)): sha256(path)
                for path in CAPTURE_ARTIFACTS
            },
        }
        print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
