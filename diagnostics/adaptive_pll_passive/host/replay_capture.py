#!/usr/bin/env python3
"""Replay recorded samples through the firmware-facing C adapter offline."""

from __future__ import annotations

import argparse
import csv
import math
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from decode_capture import (
    FRAME_SAMPLE,
    FRAME_SESSION,
    decode_capture,
    decode_sample,
    decode_session,
)

ROOT = Path(__file__).resolve().parents[3]
PROJECT = ROOT / "diagnostics" / "adaptive_pll_passive"
DEFAULT_COMPILER = Path(
    r"C:\ProgramData\MATLAB\SupportPackages\R2026b"
    r"\3P.instrset\mingw_w64.instrset\bin\gcc.exe"
)
REPLAY_SOURCES = [
    PROJECT / "host" / "replay_capture.c",
    PROJECT / "src" / "diag_pll_integration.c",
    ROOT / "lib" / "adaptive_pll" / "src" / "adaptive_pll.c",
]


def _write_replay_input(raw_path: Path, input_path: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    decoded = decode_capture(raw_path.read_bytes())
    records: list[dict[str, Any]] = []
    issues = list(decoded.issues)
    session: dict[str, Any] | None = None
    reset_pending = False
    previous_schedule: int | None = None
    schedule_delta = 0
    for frame in decoded.frames:
        try:
            if frame.frame_type == FRAME_SESSION:
                session = decode_session(frame.payload)
                reset_pending = True
                previous_schedule = None
                continue
            if frame.frame_type != FRAME_SAMPLE:
                continue
            sample = decode_sample(frame.payload)
        except ValueError as error:
            issues.append({"offset": frame.offset, "kind": "invalid_payload",
                           "message": str(error)})
            continue
        if session is None:
            issues.append({"offset": frame.offset,
                           "kind": "sample_without_session"})
            continue
        if previous_schedule is None:
            schedule_delta = (
                sample["schedule_index"] - session["schedule_origin_index"]
            ) & 0xFFFFFFFF
        else:
            schedule_delta += (sample["schedule_index"] - previous_schedule) & 0xFFFFFFFF
        previous_schedule = sample["schedule_index"]
        scheduled_time_us = (
            session["schedule_time_origin_us"]
            + schedule_delta * session["nominal_period_us"]
        )
        timestamp = sample["actual_time_offset_us"]
        actual_time_us = (
            0 if timestamp == (1 << 48) - 1
            else session["session_time_origin_us"] + timestamp
        )
        classification = sample["sensor_status"]
        sensor_succeeded = classification not in (1, 2)
        reset = reset_pending or classification == 6
        reset_pending = False
        row = {
            "reset": int(reset),
            "attempted": int(sample["attempted"]),
            "sensor_ok": int(sensor_succeeded),
            "measurement_valid": int(sample["measurement_valid"]),
            "zero_valid": int(sample["zero_valid"]),
            "session_index": session["session_id"],
            "schedule_index": sample["schedule_index"],
            "attempt_index": sample["attempt_index"],
            "status_recorded": sample["adapter_status"],
            "valid_recorded": int(sample["pll_valid"]),
            "scheduled_time_us": scheduled_time_us,
            "actual_time_us": actual_time_us,
            "theta_rad": sample["theta_rad"],
            "phase_recorded": sample["phase_rad"],
            "frequency_recorded": sample["frequency_rad_s"],
            "amplitude_recorded": sample["amplitude_rad"],
            "tolerance_us": session["timing_tolerance_us"],
        }
        records.append(row)
    with input_path.open("w", newline="", encoding="ascii") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(records[0]) if records else [
            "reset", "attempted", "sensor_ok", "measurement_valid", "zero_valid",
            "session_index", "schedule_index", "attempt_index", "status_recorded",
            "valid_recorded", "scheduled_time_us", "actual_time_us", "theta_rad",
            "phase_recorded", "frequency_recorded", "amplitude_recorded",
            "tolerance_us",
        ])
        writer.writeheader()
        writer.writerows(records)
    return records, issues


def _compile_and_replay(input_path: Path, output_path: Path,
                        temporary: Path, compiler: Path) -> None:
    child_env = os.environ.copy()
    child_env["PATH"] = str(compiler.parent) + os.pathsep + child_env.get("PATH", "")
    executable = temporary / "replay_capture.exe"
    command = [
        str(compiler),
        "-std=c11",
        "-O0",
        "-fno-fast-math",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-pedantic",
        "-DPLL_SINGLE_PRECISION=1",
        f"-I{PROJECT / 'include'}",
        f"-I{ROOT / 'lib' / 'adaptive_pll' / 'src'}",
        *(str(source) for source in REPLAY_SOURCES),
        "-lm",
        "-o",
        str(executable),
    ]
    subprocess.run(command, check=True, capture_output=True, text=True, env=child_env)
    subprocess.run([str(executable), str(input_path), str(output_path)],
                   check=True, capture_output=True, text=True, env=child_env)


def replay(raw_path: Path, compiler: Path = DEFAULT_COMPILER,
           output_csv: Path | None = None) -> dict[str, Any]:
    if not compiler.is_file():
        raise FileNotFoundError(f"native replay compiler is unavailable: {compiler}")
    with tempfile.TemporaryDirectory(prefix="adaptive-pll-replay-") as temp:
        temporary = Path(temp)
        input_path = temporary / "replay-input.csv"
        output_path = temporary / "replay-output.csv"
        records, issues = _write_replay_input(raw_path, input_path)
        if not records:
            return {"sample_count": 0, "issues": issues,
                    "status": "no_replayable_samples"}
        _compile_and_replay(input_path, output_path, temporary, compiler)
        with output_path.open(encoding="ascii", newline="") as stream:
            computed = list(csv.reader(stream))

        status_mismatches = 0
        validity_mismatches = 0
        phase_errors: list[float] = []
        frequency_errors: list[float] = []
        amplitude_errors: list[float] = []
        result_rows: list[dict[str, Any]] = []
        for source, output in zip(records, computed, strict=True):
            index, status, accepted, valid, phase, frequency, amplitude, interval, reset = output
            computed_row = {
                "index": int(index),
                "status": int(status),
                "accepted": bool(int(accepted)),
                "valid": bool(int(valid)),
                "phase_rad": float(phase),
                "frequency_rad_s": float(frequency),
                "amplitude_rad": float(amplitude),
                "actual_interval_us": float(interval),
                "reset_event": bool(int(reset)),
                "recorded_status": source["status_recorded"],
                "recorded_valid": bool(source["valid_recorded"]),
            }
            if computed_row["status"] != source["status_recorded"]:
                status_mismatches += 1
            if computed_row["valid"] != bool(source["valid_recorded"]):
                validity_mismatches += 1
            if source["valid_recorded"] and computed_row["valid"]:
                delta = computed_row["phase_rad"] - source["phase_recorded"]
                phase_errors.append(math.atan2(math.sin(delta), math.cos(delta)))
            frequency_errors.append(
                abs(computed_row["frequency_rad_s"] - source["frequency_recorded"])
            )
            amplitude_errors.append(
                abs(computed_row["amplitude_rad"] - source["amplitude_recorded"])
            )
            result_rows.append(computed_row)

    if output_csv is not None:
        with output_csv.open("x", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(result_rows[0]))
            writer.writeheader()
            writer.writerows(result_rows)
    phase_rmse = (
        math.sqrt(sum(error * error for error in phase_errors) / len(phase_errors))
        if phase_errors else None
    )
    first_acquisition = next(
        (row["index"] for row in result_rows if row["valid"]), None
    )
    return {
        "status": "complete" if not issues else "completed_with_input_issues",
        "capture": str(raw_path.resolve()),
        "sample_count": len(records),
        "status_mismatches": status_mismatches,
        "validity_mismatches": validity_mismatches,
        "first_acquisition_sample": first_acquisition,
        "wrapped_phase_rmse_rad": phase_rmse,
        "wrapped_phase_max_abs_error_rad": (
            max((abs(error) for error in phase_errors), default=None)
        ),
        "maximum_frequency_error_rad_s": max(frequency_errors, default=None),
        "maximum_amplitude_error_rad": max(amplitude_errors, default=None),
        "reference_comparison_note": (
            "Offline C replay uses the same estimator/adapter sources and recorded "
            "angles/timestamps; it is a consistency check, not independent accuracy "
            "validation or cryptographic firmware attestation."
        ),
        "issues": issues,
        "records": result_rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--compiler", type=Path, default=DEFAULT_COMPILER)
    parser.add_argument("--csv", type=Path)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    report = replay(args.capture, args.compiler, args.csv)
    rendered = __import__("json").dumps(report, indent=2, sort_keys=True)
    if args.report:
        with args.report.open("x", encoding="utf-8") as stream:
            stream.write(rendered + "\n")
    print(rendered)
    return 0 if report["status"] == "complete" else 2


if __name__ == "__main__":
    raise SystemExit(main())
