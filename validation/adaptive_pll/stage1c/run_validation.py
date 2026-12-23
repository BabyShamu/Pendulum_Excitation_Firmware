#!/usr/bin/env python3
"""Build and run the isolated C adaptive-PLL parity validation."""

from __future__ import annotations

import csv
import hashlib
import html
import json
import math
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Sequence


STAGE_DIR = Path(__file__).resolve().parent
PACKAGE_DIR = STAGE_DIR.parent
DATA_DIR = PACKAGE_DIR / "data"
GOLDEN_RESULTS_DIR = PACKAGE_DIR / "results"
RESULTS_DIR = STAGE_DIR / "results"
PROVENANCE_PATH = PACKAGE_DIR / "provenance.json"
RUN_INFO_PATH = GOLDEN_RESULTS_DIR / "run_info.json"
SUMMARY_PATH = GOLDEN_RESULTS_DIR / "summary.csv"
COMPILER = Path(
    r"C:\ProgramData\MATLAB\SupportPackages\R2026b"
    r"\3P.instrset\mingw_w64.instrset\bin\gcc.exe"
)
SAMPLE_TIME_S = 0.005
GRID_TOLERANCE_S = 1e-8
CHART_SHA256 = (
    "ca74c8448ed08e77e1f0cbbf3be4a9b02ba9f89f4eb0b999785646c391b44666"
)
BUILD_FLAGS = [
    "-std=c11",
    "-O0",
    "-fno-fast-math",
    "-Wall",
    "-Wextra",
    "-Werror",
    "-pedantic",
]
C_TESTS_EXPECTED = 7
CRITERIA = {
    "validity_mismatches": 0,
    "first_acquisition_sample_exact": True,
    "acquisition_time_difference_s_max": 0.005,
    "wrapped_phase_rmse_deg_max": 0.5,
    "wrapped_phase_max_abs_deg_max": 1.0,
    "frequency_max_abs_error_rad_s": 0.01,
    "amplitude_max_abs_error_deg": 0.1,
    "preacquisition_outputs_exact": True,
}


@dataclass(frozen=True)
class EstimatorOutput:
    valid: bool
    phase_rad: float
    frequency_rad_s: float
    amplitude_rad: float
    acquisition_elapsed_s: float


@dataclass(frozen=True)
class DatasetSample:
    time_s: float
    theta_rad: float
    simscape: EstimatorOutput


@dataclass(frozen=True)
class COutput:
    sample_index: int
    time_s: float
    theta_input_rad: float
    theta_used_rad: float
    estimate: EstimatorOutput


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as stream:
        return json.load(stream)


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def parse_bool(value: str, label: str) -> bool:
    if value not in ("0", "1", "True", "False", "true", "false"):
        raise RuntimeError(f"invalid boolean {label}: {value!r}")
    return value in ("1", "True", "true")


def parse_finite(value: str, label: str) -> float:
    result = float(value)
    if not math.isfinite(result):
        raise RuntimeError(f"nonfinite value in {label}: {value!r}")
    return result


def wrapped_phase_difference_deg(estimate_rad: float, reference_rad: float) -> float:
    difference = estimate_rad - reference_rad
    return math.degrees(math.atan2(math.sin(difference), math.cos(difference)))


def first_valid_index(outputs: Sequence[EstimatorOutput]) -> int | None:
    return next((index for index, output in enumerate(outputs) if output.valid), None)


def load_samples(path: Path) -> list[DatasetSample]:
    samples: list[DatasetSample] = []
    required = {
        "Time_s",
        "Theta_rad",
        "Phase_rad",
        "Frequency_rad_s",
        "Valid",
        "Amplitude_rad",
        "AcquisitionElapsed_s",
    }
    with path.open("r", newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        require(reader.fieldnames is not None, f"missing CSV header: {path}")
        require(required.issubset(reader.fieldnames), f"missing columns in {path}")
        for index, row in enumerate(reader):
            time_s = parse_finite(row["Time_s"], f"{path.name}:Time_s")
            expected_time = index * SAMPLE_TIME_S
            require(
                abs(time_s - expected_time) <= GRID_TOLERANCE_S,
                f"off-grid sample {index} in {path.name}: {time_s}",
            )
            outputs = EstimatorOutput(
                valid=parse_bool(row["Valid"], f"{path.name}:Valid"),
                phase_rad=parse_finite(row["Phase_rad"], f"{path.name}:Phase_rad"),
                frequency_rad_s=parse_finite(
                    row["Frequency_rad_s"], f"{path.name}:Frequency_rad_s"
                ),
                amplitude_rad=parse_finite(
                    row["Amplitude_rad"], f"{path.name}:Amplitude_rad"
                ),
                acquisition_elapsed_s=parse_finite(
                    row["AcquisitionElapsed_s"],
                    f"{path.name}:AcquisitionElapsed_s",
                ),
            )
            samples.append(
                DatasetSample(
                    time_s=time_s,
                    theta_rad=parse_finite(
                        row["Theta_rad"], f"{path.name}:Theta_rad"
                    ),
                    simscape=outputs,
                )
            )
    require(bool(samples), f"dataset contains no samples: {path}")
    return samples


def load_golden_outputs(path: Path, samples: Sequence[DatasetSample]) -> list[EstimatorOutput]:
    outputs: list[EstimatorOutput] = []
    required = {
        "sample_index",
        "time_s",
        "theta_rad",
        "replay_valid",
        "replay_phi_rad",
        "replay_omega_rad_s",
        "replay_amplitude_rad",
        "replay_acquisition_elapsed_s",
    }
    with path.open("r", newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        require(reader.fieldnames is not None, f"missing CSV header: {path}")
        require(required.issubset(reader.fieldnames), f"missing columns in {path}")
        rows = list(reader)
    require(len(rows) == len(samples), f"row count mismatch in {path.name}")
    for index, (row, sample) in enumerate(zip(rows, samples)):
        require(int(row["sample_index"]) == index, f"sample index mismatch in {path}")
        require(
            parse_finite(row["time_s"], f"{path.name}:time_s") == sample.time_s,
            f"timestamp mismatch in {path.name} at sample {index}",
        )
        require(
            parse_finite(row["theta_rad"], f"{path.name}:theta_rad")
            == sample.theta_rad,
            f"input angle mismatch in {path.name} at sample {index}",
        )
        outputs.append(
            EstimatorOutput(
                valid=parse_bool(row["replay_valid"], f"{path.name}:replay_valid"),
                phase_rad=parse_finite(
                    row["replay_phi_rad"], f"{path.name}:replay_phi_rad"
                ),
                frequency_rad_s=parse_finite(
                    row["replay_omega_rad_s"], f"{path.name}:replay_omega_rad_s"
                ),
                amplitude_rad=parse_finite(
                    row["replay_amplitude_rad"],
                    f"{path.name}:replay_amplitude_rad",
                ),
                acquisition_elapsed_s=parse_finite(
                    row["replay_acquisition_elapsed_s"],
                    f"{path.name}:replay_acquisition_elapsed_s",
                ),
            )
        )
    return outputs


def load_c_outputs(
    path: Path,
    samples: Sequence[DatasetSample],
) -> list[COutput]:
    outputs: list[COutput] = []
    required = {
        "sample_index",
        "time_s",
        "theta_input_rad",
        "theta_used_rad",
        "phi_rad",
        "omega_rad_s",
        "valid",
        "amplitude_rad",
        "acquisition_elapsed_s",
    }
    with path.open("r", newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        require(reader.fieldnames is not None, f"missing CSV header: {path}")
        require(required.issubset(reader.fieldnames), f"missing columns in {path}")
        rows = list(reader)
    require(len(rows) == len(samples), f"row count mismatch in {path.name}")
    for index, (row, sample) in enumerate(zip(rows, samples)):
        require(int(row["sample_index"]) == index, f"sample index mismatch in {path}")
        time_s = parse_finite(row["time_s"], f"{path.name}:time_s")
        theta_input = parse_finite(
            row["theta_input_rad"], f"{path.name}:theta_input_rad"
        )
        require(time_s == sample.time_s, f"timestamp mismatch in {path.name}")
        require(theta_input == sample.theta_rad, f"input mismatch in {path.name}")
        outputs.append(
            COutput(
                sample_index=index,
                time_s=time_s,
                theta_input_rad=theta_input,
                theta_used_rad=parse_finite(
                    row["theta_used_rad"], f"{path.name}:theta_used_rad"
                ),
                estimate=EstimatorOutput(
                    valid=parse_bool(row["valid"], f"{path.name}:valid"),
                    phase_rad=parse_finite(row["phi_rad"], f"{path.name}:phi_rad"),
                    frequency_rad_s=parse_finite(
                        row["omega_rad_s"], f"{path.name}:omega_rad_s"
                    ),
                    amplitude_rad=parse_finite(
                        row["amplitude_rad"], f"{path.name}:amplitude_rad"
                    ),
                    acquisition_elapsed_s=parse_finite(
                        row["acquisition_elapsed_s"],
                        f"{path.name}:acquisition_elapsed_s",
                    ),
                ),
            )
        )
    return outputs


def _rmse(values: Sequence[float]) -> float | None:
    return math.sqrt(sum(value * value for value in values) / len(values)) if values else None


def _mean(values: Sequence[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _max_abs(values: Sequence[float]) -> float | None:
    return max((abs(value) for value in values), default=None)


def _preacquisition_match(
    reference: Sequence[EstimatorOutput],
    estimate: Sequence[EstimatorOutput],
) -> bool:
    reference_first_valid = first_valid_index(reference)
    preacquisition_end = (
        len(reference) if reference_first_valid is None else reference_first_valid
    )
    for reference_output, estimate_output in zip(
        reference[:preacquisition_end], estimate[:preacquisition_end]
    ):
        if (
            reference_output.valid
            or estimate_output.valid
            or reference_output.phase_rad != estimate_output.phase_rad
            or reference_output.frequency_rad_s != estimate_output.frequency_rad_s
            or reference_output.amplitude_rad != estimate_output.amplitude_rad
            or reference_output.acquisition_elapsed_s
            != estimate_output.acquisition_elapsed_s
        ):
            return False
    return True


def compare_outputs(
    reference: Sequence[EstimatorOutput],
    estimate: Sequence[EstimatorOutput],
    times_s: Sequence[float],
) -> dict:
    require(
        len(reference) == len(estimate) == len(times_s),
        "comparison arrays have different lengths",
    )
    mismatches = sum(
        ref.valid != candidate.valid for ref, candidate in zip(reference, estimate)
    )
    reference_first = first_valid_index(reference)
    estimate_first = first_valid_index(estimate)
    acquisition_sample_exact = reference_first == estimate_first
    acquisition_time_difference = None
    if reference_first is not None and estimate_first is not None:
        acquisition_time_difference = abs(
            times_s[estimate_first] - times_s[reference_first]
        )

    phase_errors_deg: list[float] = []
    frequency_errors: list[float] = []
    amplitude_errors_deg: list[float] = []
    elapsed_errors_s: list[float] = []
    for ref, candidate in zip(reference, estimate):
        if ref.valid and candidate.valid:
            phase_errors_deg.append(
                wrapped_phase_difference_deg(candidate.phase_rad, ref.phase_rad)
            )
            frequency_errors.append(candidate.frequency_rad_s - ref.frequency_rad_s)
            amplitude_errors_deg.append(
                math.degrees(candidate.amplitude_rad - ref.amplitude_rad)
            )
            elapsed_errors_s.append(
                candidate.acquisition_elapsed_s - ref.acquisition_elapsed_s
            )

    phase_rmse = _rmse(phase_errors_deg)
    phase_max = _max_abs(phase_errors_deg)
    frequency_max = _max_abs(frequency_errors)
    amplitude_max = _max_abs(amplitude_errors_deg)
    preacquisition_match = _preacquisition_match(reference, estimate)
    criteria = {
        "validity_exact": mismatches == 0,
        "acquisition_sample_exact": acquisition_sample_exact,
        "acquisition_time_within_5ms": (
            acquisition_time_difference is not None
            and acquisition_time_difference <= CRITERIA[
                "acquisition_time_difference_s_max"
            ]
        ),
        "wrapped_phase_rmse_within_0_5deg": (
            phase_rmse is not None
            and phase_rmse <= CRITERIA["wrapped_phase_rmse_deg_max"]
        ),
        "wrapped_phase_max_within_1deg": (
            phase_max is not None
            and phase_max <= CRITERIA["wrapped_phase_max_abs_deg_max"]
        ),
        "frequency_max_within_0_01rad_s": (
            frequency_max is not None
            and frequency_max <= CRITERIA["frequency_max_abs_error_rad_s"]
        ),
        "amplitude_max_within_0_1deg": (
            amplitude_max is not None
            and amplitude_max <= CRITERIA["amplitude_max_abs_error_deg"]
        ),
        "preacquisition_outputs_exact": preacquisition_match,
    }
    return {
        "validity_mismatches": mismatches,
        "reference_first_valid_sample": reference_first,
        "estimate_first_valid_sample": estimate_first,
        "acquisition_sample_exact": acquisition_sample_exact,
        "acquisition_time_difference_s": acquisition_time_difference,
        "valid_sample_comparison_count": len(phase_errors_deg),
        "phase_rmse_deg": phase_rmse,
        "phase_mean_error_deg": _mean(phase_errors_deg),
        "phase_max_abs_error_deg": phase_max,
        "frequency_rmse_rad_s": _rmse(frequency_errors),
        "frequency_mean_error_rad_s": _mean(frequency_errors),
        "frequency_max_abs_error_rad_s": frequency_max,
        "amplitude_rmse_deg": _rmse(amplitude_errors_deg),
        "amplitude_mean_error_deg": _mean(amplitude_errors_deg),
        "amplitude_max_abs_error_deg": amplitude_max,
        "acquisition_elapsed_max_abs_error_s": _max_abs(elapsed_errors_s),
        "preacquisition_samples": (
            len(reference)
            if reference_first is None
            else reference_first
        ),
        "preacquisition_outputs_match": preacquisition_match,
        "candidate_criteria": criteria,
        "candidate_tolerances_pass": all(criteria.values()),
    }


def _child_environment() -> dict[str, str]:
    environment = os.environ.copy()
    compiler_bin = str(COMPILER.parent)
    environment["PATH"] = compiler_bin + os.pathsep + environment.get("PATH", "")
    return environment


def _run_checked(command: Sequence[str], env: dict[str, str]) -> str:
    completed = subprocess.run(
        list(command),
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    if completed.returncode != 0:
        raise RuntimeError(
            "command failed (exit "
            f"{completed.returncode}): {' '.join(command)}\n"
            f"stdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
        )
    return completed.stdout.strip()


def compiler_identity(env: dict[str, str]) -> dict:
    require(COMPILER.is_file(), f"compiler not found: {COMPILER}")
    version_output = _run_checked([str(COMPILER), "--version"], env)
    target = _run_checked([str(COMPILER), "-dumpmachine"], env)
    version_line = version_output.splitlines()[0]
    require("14.2.0" in version_line, f"unexpected compiler version: {version_line}")
    require(
        target == "x86_64-w64-mingw32",
        f"unexpected compiler target: {target}",
    )
    return {
        "path": str(COMPILER),
        "version": version_line,
        "target": target,
        "runtime_path_setup": (
            "Compiler bin directory is prepended to the child-process PATH only; "
            "no persistent environment variables are changed."
        ),
    }


def build_executable(
    precision: str,
    define_value: str,
    build_dir: Path,
    env: dict[str, str],
) -> tuple[Path, list[str]]:
    executable = build_dir / f"adaptive_pll_{precision}.exe"
    command = [
        str(COMPILER),
        *BUILD_FLAGS,
        f"-DPLL_SINGLE_PRECISION={define_value}",
        f"-I{STAGE_DIR}",
        str(STAGE_DIR / "adaptive_pll.c"),
        str(STAGE_DIR / "c_replay.c"),
        "-lm",
        "-o",
        str(executable),
    ]
    _run_checked(command, env)
    require(executable.is_file(), f"compiler did not create {executable}")
    return executable, command


def run_c_self_tests(executable: Path, env: dict[str, str]) -> dict:
    output = _run_checked([str(executable), "--self-test"], env)
    passed_lines = [line for line in output.splitlines() if line.startswith("PASS ")]
    failed_lines = [line for line in output.splitlines() if line.startswith("FAIL ")]
    require(
        len(passed_lines) == C_TESTS_EXPECTED and not failed_lines,
        f"unexpected C self-test result:\n{output}",
    )
    return {
        "passed": len(passed_lines),
        "failed": len(failed_lines),
        "output": output,
    }


def run_python_self_tests(env: dict[str, str]) -> dict:
    command = [
        sys.executable,
        "-m",
        "unittest",
        "discover",
        "-s",
        str(STAGE_DIR),
        "-p",
        "test_*.py",
        "-v",
    ]
    test_environment = env.copy()
    test_environment["PYTHONDONTWRITEBYTECODE"] = "1"
    completed = subprocess.run(
        command,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=test_environment,
    )
    output = (completed.stdout + completed.stderr).strip()
    if completed.returncode != 0:
        raise RuntimeError(
            f"Python Stage 1C tests failed (exit {completed.returncode}):\n{output}"
        )
    match = re.search(r"Ran (\d+) tests? in ", output)
    require(match is not None, f"could not determine Python test count:\n{output}")
    return {
        "command": command,
        "passed": int(match.group(1)),
        "failed": 0,
        "output": output,
    }


def run_c_replay(
    executable: Path,
    dataset_path: Path,
    output_path: Path,
    env: dict[str, str],
) -> None:
    _run_checked(
        [
            str(executable),
            str(dataset_path),
            str(output_path),
        ],
        env,
    )
    require(output_path.is_file(), f"C replay output missing: {output_path}")


def write_csv(path: Path, rows: Sequence[dict], fieldnames: Sequence[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames, extrasaction="raise")
        writer.writeheader()
        writer.writerows(rows)


def comparison_rows(
    samples: Sequence[DatasetSample],
    python_outputs: Sequence[EstimatorOutput],
    double_outputs: Sequence[COutput],
    single_outputs: Sequence[COutput],
) -> list[dict]:
    rows: list[dict] = []
    for index, sample in enumerate(samples):
        ref = sample.simscape
        py = python_outputs[index]
        double = double_outputs[index].estimate
        single = single_outputs[index].estimate
        row = {
            "sample_index": index,
            "time_s": sample.time_s,
            "theta_input_rad": sample.theta_rad,
            "theta_double_used_rad": double_outputs[index].theta_used_rad,
            "theta_single_used_rad": single_outputs[index].theta_used_rad,
            "simscape_valid": int(ref.valid),
            "python_valid": int(py.valid),
            "c_double_valid": int(double.valid),
            "c_single_valid": int(single.valid),
            "simscape_phase_rad": ref.phase_rad,
            "python_phase_rad": py.phase_rad,
            "c_double_phase_rad": double.phase_rad,
            "c_single_phase_rad": single.phase_rad,
            "simscape_frequency_rad_s": ref.frequency_rad_s,
            "python_frequency_rad_s": py.frequency_rad_s,
            "c_double_frequency_rad_s": double.frequency_rad_s,
            "c_single_frequency_rad_s": single.frequency_rad_s,
            "simscape_amplitude_rad": ref.amplitude_rad,
            "python_amplitude_rad": py.amplitude_rad,
            "c_double_amplitude_rad": double.amplitude_rad,
            "c_single_amplitude_rad": single.amplitude_rad,
            "simscape_acquisition_elapsed_s": ref.acquisition_elapsed_s,
            "python_acquisition_elapsed_s": py.acquisition_elapsed_s,
            "c_double_acquisition_elapsed_s": double.acquisition_elapsed_s,
            "c_single_acquisition_elapsed_s": single.acquisition_elapsed_s,
        }
        comparisons = {
            "double_vs_simscape": (double, ref),
            "single_vs_simscape": (single, ref),
            "double_vs_python": (double, py),
            "single_vs_python": (single, py),
        }
        for label, (candidate, reference) in comparisons.items():
            both_valid = candidate.valid and reference.valid
            row[f"{label}_valid_match"] = int(candidate.valid == reference.valid)
            row[f"{label}_phase_error_wrapped_deg"] = (
                wrapped_phase_difference_deg(candidate.phase_rad, reference.phase_rad)
                if both_valid
                else ""
            )
            row[f"{label}_frequency_error_rad_s"] = (
                candidate.frequency_rad_s - reference.frequency_rad_s
                if both_valid
                else ""
            )
            row[f"{label}_amplitude_error_deg"] = (
                math.degrees(candidate.amplitude_rad - reference.amplitude_rad)
                if both_valid
                else ""
            )
            row[f"{label}_acquisition_elapsed_error_s"] = (
                candidate.acquisition_elapsed_s
                - reference.acquisition_elapsed_s
                if both_valid
                else ""
            )
        both_c_valid = double.valid and single.valid
        row["single_minus_double_phase_wrapped_deg"] = (
            wrapped_phase_difference_deg(single.phase_rad, double.phase_rad)
            if both_c_valid
            else ""
        )
        row["single_minus_double_frequency_rad_s"] = (
            single.frequency_rad_s - double.frequency_rad_s
            if both_c_valid
            else ""
        )
        row["single_minus_double_amplitude_deg"] = (
            math.degrees(single.amplitude_rad - double.amplitude_rad)
            if both_c_valid
            else ""
        )
        rows.append(row)
    return rows


def _as_series(outputs: Sequence[COutput]) -> list[EstimatorOutput]:
    return [output.estimate for output in outputs]


def _comparison_metric_row(
    dataset: str,
    row_count: int,
    metadata: dict,
    label: str,
    metrics: dict,
) -> dict:
    row = {
        "dataset": dataset,
        "scenario": metadata.get("scenario", ""),
        "quantized_input": metadata.get("quantized", ""),
        "rows": row_count,
        "comparison": label,
    }
    row.update(metrics)
    return row


def _precision_metric_row(
    dataset: str,
    row_count: int,
    metadata: dict,
    metrics: dict,
) -> dict:
    row = {
        "dataset": dataset,
        "scenario": metadata.get("scenario", ""),
        "quantized_input": metadata.get("quantized", ""),
        "rows": row_count,
        "comparison": "single_vs_double",
    }
    row.update(metrics)
    return row


def _svg_path_segments(
    values: Sequence[float | None],
    times: Sequence[float],
    x_map,
    y_map,
) -> Iterable[str]:
    segment: list[str] = []
    for time_s, value in zip(times, values):
        if value is None or not math.isfinite(value):
            if segment:
                yield " ".join(segment)
                segment = []
            continue
        segment.append(f"{x_map(time_s):.1f},{y_map(value):.1f}")
    if segment:
        yield " ".join(segment)


def write_svg_plot(
    path: Path,
    title: str,
    times: Sequence[float],
    panels: Sequence[tuple[str, str, Sequence[tuple[str, str, Sequence[float | None]]]]],
    acquisition_time_s: float | None,
) -> None:
    width = 1240
    panel_height = 220
    top_margin = 60
    height = top_margin + panel_height * len(panels) + 28
    plot_left = 90
    plot_right = width - 30
    colors = ["#0072B2", "#009E73", "#E69F00", "#D55E00"]
    x_min = times[0] if times else 0.0
    x_max = times[-1] if times else 1.0
    if x_max == x_min:
        x_max = x_min + 1.0
    esc = html.escape
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        f'<text x="{width / 2:.0f}" y="28" text-anchor="middle" '
        f'font-family="sans-serif" font-size="19">{esc(title)}</text>',
    ]
    for panel_index, (panel_title, unit, series) in enumerate(panels):
        top = top_margin + panel_index * panel_height
        plot_top = top + 26
        plot_bottom = top + panel_height - 34
        values = [
            value
            for _, _, samples in series
            for value in samples
            if value is not None and math.isfinite(value)
        ]
        if not values:
            values = [0.0, 1.0]
        y_min = min(values)
        y_max = max(values)
        if y_max == y_min:
            padding = max(abs(y_max) * 0.05, 1e-6)
        else:
            padding = (y_max - y_min) * 0.08
        y_min -= padding
        y_max += padding

        def x_map(value: float) -> float:
            return plot_left + (value - x_min) * (plot_right - plot_left) / (x_max - x_min)

        def y_map(value: float) -> float:
            return plot_bottom - (value - y_min) * (plot_bottom - plot_top) / (y_max - y_min)

        svg.append(
            f'<text x="{plot_left}" y="{top + 16}" font-family="sans-serif" '
            f'font-size="14" font-weight="bold">{esc(panel_title)} ({esc(unit)})</text>'
        )
        if acquisition_time_s is not None:
            acquire_x = x_map(acquisition_time_s)
            svg.append(
                f'<rect x="{plot_left:.1f}" y="{plot_top:.1f}" '
                f'width="{max(0.0, acquire_x - plot_left):.1f}" '
                f'height="{plot_bottom - plot_top:.1f}" fill="#eeeeee"/>'
            )
        svg.append(
            f'<rect x="{plot_left}" y="{plot_top}" width="{plot_right - plot_left}" '
            f'height="{plot_bottom - plot_top}" fill="none" stroke="#777"/>'
        )
        svg.append(
            f'<text x="12" y="{(plot_top + plot_bottom) / 2:.1f}" '
            f'font-family="sans-serif" font-size="11" '
            f'transform="rotate(-90 12 {(plot_top + plot_bottom) / 2:.1f})">'
            f'{y_min:.4g} to {y_max:.4g}</text>'
        )
        svg.append(
            f'<text x="{plot_left}" y="{plot_bottom + 17}" font-family="sans-serif" '
            f'font-size="11">{x_min:.4g} s</text>'
        )
        svg.append(
            f'<text x="{plot_right}" y="{plot_bottom + 17}" text-anchor="end" '
            f'font-family="sans-serif" font-size="11">{x_max:.4g} s</text>'
        )
        if acquisition_time_s is not None:
            acquire_x = x_map(acquisition_time_s)
            svg.append(
                f'<line x1="{acquire_x:.1f}" y1="{plot_top}" x2="{acquire_x:.1f}" '
                f'y2="{plot_bottom}" stroke="#555" stroke-dasharray="5 4"/>'
            )
        for series_index, (label, color, samples) in enumerate(series):
            for points in _svg_path_segments(samples, times, x_map, y_map):
                svg.append(
                    f'<polyline points="{points}" fill="none" stroke="{color}" '
                    f'stroke-width="1.25"/>'
                )
            legend_x = plot_left + series_index * 220
            legend_y = top + 16
            svg.append(
                f'<line x1="{legend_x:.1f}" y1="{legend_y - 4}" '
                f'x2="{legend_x + 24:.1f}" y2="{legend_y - 4}" '
                f'stroke="{color}" stroke-width="2"/>'
            )
            svg.append(
                f'<text x="{legend_x + 30:.1f}" y="{legend_y}" '
                f'font-family="sans-serif" font-size="11">{esc(label)}</text>'
            )
    svg.append("</svg>")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(svg) + "\n", encoding="utf-8")


def _write_dataset_plots(
    dataset: str,
    samples: Sequence[DatasetSample],
    python_outputs: Sequence[EstimatorOutput],
    double_outputs: Sequence[COutput],
    single_outputs: Sequence[COutput],
) -> list[str]:
    times = [sample.time_s for sample in samples]
    reference = [sample.simscape for sample in samples]
    double = _as_series(double_outputs)
    single = _as_series(single_outputs)
    first = first_valid_index(reference)
    acquisition_time = None if first is None else times[first]
    stem = Path(dataset).stem

    def field(outputs: Sequence[EstimatorOutput], name: str) -> list[float]:
        return [float(getattr(output, name)) for output in outputs]

    output_series = [
        ("Simscape", "#0072B2", reference),
        ("Python golden", "#009E73", python_outputs),
        ("C double", "#E69F00", double),
        ("C single", "#D55E00", single),
    ]
    output_panels = []
    for label, unit, attribute in (
        ("Unwrapped phase", "rad", "phase_rad"),
        ("Frequency", "rad/s", "frequency_rad_s"),
        ("Amplitude", "rad", "amplitude_rad"),
    ):
        output_panels.append(
            (
                label,
                unit,
                [
                    (name, color, field(outputs, attribute))
                    for name, color, outputs in output_series
                ],
            )
        )
    output_plot = RESULTS_DIR / "plots" / f"{stem}_reference_vs_c.svg"
    write_svg_plot(
        output_plot,
        f"{dataset}: Simscape and C outputs",
        times,
        output_panels,
        acquisition_time,
    )

    phase_difference: list[float | None] = []
    frequency_difference: list[float | None] = []
    amplitude_difference: list[float | None] = []
    validity_difference: list[float | None] = []
    acquisition_difference: list[float | None] = []
    for double_output, single_output in zip(double, single):
        phase_difference.append(
            wrapped_phase_difference_deg(
                single_output.phase_rad, double_output.phase_rad
            )
            if double_output.valid and single_output.valid
            else None
        )
        frequency_difference.append(
            single_output.frequency_rad_s - double_output.frequency_rad_s
            if double_output.valid and single_output.valid
            else None
        )
        amplitude_difference.append(
            math.degrees(single_output.amplitude_rad - double_output.amplitude_rad)
            if double_output.valid and single_output.valid
            else None
        )
        validity_difference.append(
            float(single_output.valid != double_output.valid)
        )
        acquisition_difference.append(
            single_output.acquisition_elapsed_s
            - double_output.acquisition_elapsed_s
            if double_output.valid and single_output.valid
            else None
        )
    precision_panels = [
        ("Wrapped phase: single - double", "deg", [("single - double", "#D55E00", phase_difference)]),
        ("Frequency: single - double", "rad/s", [("single - double", "#D55E00", frequency_difference)]),
        ("Amplitude: single - double", "deg", [("single - double", "#D55E00", amplitude_difference)]),
        ("Validity mismatch", "0 or 1", [("mismatch", "#D55E00", validity_difference)]),
        ("Acquisition elapsed: single - double", "s", [("single - double", "#D55E00", acquisition_difference)]),
    ]
    precision_plot = RESULTS_DIR / "plots" / f"{stem}_single_vs_double_errors.svg"
    write_svg_plot(
        precision_plot,
        f"{dataset}: single-precision minus double-precision",
        times,
        precision_panels,
        acquisition_time,
    )
    return [
        str(output_plot.relative_to(STAGE_DIR)),
        str(precision_plot.relative_to(STAGE_DIR)),
    ]


def stage1b_snapshot() -> dict[str, str]:
    expected_paths = [
        PACKAGE_DIR / "README.md",
        PACKAGE_DIR / "harness.py",
        PACKAGE_DIR / "test_harness.py",
        PROVENANCE_PATH,
        RUN_INFO_PATH,
        SUMMARY_PATH,
    ]
    manifest = read_json(PROVENANCE_PATH)
    for dataset in manifest["datasets"]:
        dataset_name = dataset.get("name", dataset.get("file"))
        require(dataset_name is not None, "dataset manifest entry has no filename")
        expected_paths.append(DATA_DIR / dataset_name)
        expected_paths.append(
            GOLDEN_RESULTS_DIR
            / f"{Path(dataset_name).stem}_comparison.csv"
        )
    snapshot: dict[str, str] = {}
    for path in expected_paths:
        require(path.is_file(), f"required Stage 1B artifact missing: {path}")
        snapshot[str(path.relative_to(PACKAGE_DIR))] = sha256_file(path)
    return snapshot


def verify_stage1b_baseline() -> tuple[dict, dict, dict[str, str]]:
    manifest = read_json(PROVENANCE_PATH)
    reference_chart = manifest.get("referenceChart", {})
    require(
        reference_chart.get("sourceSha256") == CHART_SHA256
        and reference_chart.get("stage1AExpectedSha256") == CHART_SHA256
        and reference_chart.get("stage1AHashVerified") is True,
        "Stage 1B reference chart hash differs from the verified Stage 1A hash",
    )
    run_info = read_json(RUN_INFO_PATH)
    require(
        run_info.get("reference_chart_sha256") == CHART_SHA256,
        "Stage 1B run-info chart hash differs from the verified Stage 1A hash",
    )
    require(
        run_info.get("harness_sha256") == sha256_file(PACKAGE_DIR / "harness.py"),
        "Stage 1B Python golden harness hash does not match its run-info record",
    )
    with SUMMARY_PATH.open("r", newline="", encoding="utf-8-sig") as stream:
        summary_rows = list(csv.DictReader(stream))
    require(len(manifest.get("datasets", [])) == 10, "expected 10 Stage 1B datasets")
    require(len(summary_rows) == 10, "expected 10 Stage 1B summary rows")
    manifest_datasets = {
        dataset.get("name", dataset.get("file")): dataset["sha256"]
        for dataset in manifest["datasets"]
    }
    run_info_datasets = {
        dataset["name"]: dataset["sha256"] for dataset in run_info["datasets"]
    }
    require(
        manifest_datasets == run_info_datasets,
        "Stage 1B provenance and run-info dataset manifests differ",
    )
    require(
        all(row.get("candidate_tolerances_pass") == "True" for row in summary_rows),
        "one or more Stage 1B golden replay gates did not pass",
    )
    snapshot = stage1b_snapshot()
    return manifest, run_info, snapshot


def verify_current_reference_files(manifest: dict) -> dict:
    verified = {}
    model = manifest["model"]
    for label, path_key, hash_key in (
        ("model", "path", "localFileSha256"),
        (
            "active_data_dictionary",
            "activeDictionaryPath",
            "activeDictionaryLocalFileSha256",
        ),
    ):
        path = Path(model[path_key])
        require(path.is_file(), f"reference {label} unavailable: {path}")
        digest = sha256_file(path)
        require(
            digest == model[hash_key],
            f"reference {label} hash differs from Stage 1B provenance",
        )
        verified[label] = {
            "path": str(path),
            "sha256": digest,
            "matches_stage1b_provenance": True,
        }
    return verified


def git_repository_status(path: str, env: dict[str, str]) -> dict:
    repository = Path(path)
    require(repository.is_dir(), f"Git repository path unavailable: {repository}")
    top_level = _run_checked(
        ["git", "--no-pager", "-C", str(repository), "rev-parse", "--show-toplevel"],
        env,
    )
    branch = _run_checked(
        ["git", "--no-pager", "-C", str(repository), "branch", "--show-current"],
        env,
    )
    commit = _run_checked(
        ["git", "--no-pager", "-C", str(repository), "rev-parse", "HEAD"],
        env,
    )
    status = _run_checked(
        [
            "git",
            "--no-pager",
            "-C",
            str(repository),
            "status",
            "--short",
            "--untracked-files=all",
        ],
        env,
    )
    return {
        "path": top_level,
        "branch": branch,
        "commit": commit,
        "status_entry_count_at_run": len(status.splitlines()),
        "working_tree_clean_at_run": not bool(status),
    }


def _write_aggregate_csvs(
    comparison_summaries: Sequence[dict],
    precision_summaries: Sequence[dict],
) -> None:
    comparison_fields = [
        "dataset",
        "scenario",
        "quantized_input",
        "rows",
        "comparison",
        "validity_mismatches",
        "reference_first_valid_sample",
        "estimate_first_valid_sample",
        "acquisition_sample_exact",
        "acquisition_time_difference_s",
        "valid_sample_comparison_count",
        "phase_rmse_deg",
        "phase_mean_error_deg",
        "phase_max_abs_error_deg",
        "frequency_rmse_rad_s",
        "frequency_mean_error_rad_s",
        "frequency_max_abs_error_rad_s",
        "amplitude_rmse_deg",
        "amplitude_mean_error_deg",
        "amplitude_max_abs_error_deg",
        "acquisition_elapsed_max_abs_error_s",
        "preacquisition_samples",
        "preacquisition_outputs_match",
        "candidate_tolerances_pass",
        "candidate_criteria",
    ]
    serialized_comparisons = []
    for row in comparison_summaries:
        serialized = dict(row)
        serialized["candidate_criteria"] = json.dumps(
            serialized["candidate_criteria"], sort_keys=True
        )
        serialized_comparisons.append(serialized)
    write_csv(RESULTS_DIR / "comparison_summary.csv", serialized_comparisons, comparison_fields)

    precision_fields = [
        "dataset",
        "scenario",
        "quantized_input",
        "rows",
        "comparison",
        "validity_mismatches",
        "reference_first_valid_sample",
        "estimate_first_valid_sample",
        "acquisition_sample_exact",
        "acquisition_time_difference_s",
        "valid_sample_comparison_count",
        "phase_rmse_deg",
        "phase_mean_error_deg",
        "phase_max_abs_error_deg",
        "frequency_rmse_rad_s",
        "frequency_mean_error_rad_s",
        "frequency_max_abs_error_rad_s",
        "amplitude_rmse_deg",
        "amplitude_mean_error_deg",
        "amplitude_max_abs_error_deg",
        "single_precision_input_cast_max_abs_error_rad",
        "single_precision_input_cast_rmse_rad",
        "acquisition_elapsed_max_abs_error_s",
        "preacquisition_samples",
        "preacquisition_outputs_match",
        "candidate_tolerances_pass",
        "candidate_criteria",
    ]
    serialized_precision = []
    for row in precision_summaries:
        serialized = dict(row)
        serialized["candidate_criteria"] = json.dumps(
            serialized["candidate_criteria"], sort_keys=True
        )
        serialized_precision.append(serialized)
    write_csv(RESULTS_DIR / "precision_summary.csv", serialized_precision, precision_fields)


def run_validation() -> int:
    sys.dont_write_bytecode = True
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    manifest, stage1b_run_info, baseline_hashes = verify_stage1b_baseline()
    environment = _child_environment()
    current_reference_files = verify_current_reference_files(manifest)
    repository_baselines = {
        "thesis": git_repository_status(
            manifest["thesisRepository"]["path"], environment
        ),
        "firmware": git_repository_status(
            manifest["firmwareRepository"]["path"], environment
        ),
    }
    compiler = compiler_identity(environment)
    python_self_tests = run_python_self_tests(environment)
    source_hashes = {
        path.name: sha256_file(path)
        for path in (
            STAGE_DIR / "adaptive_pll.h",
            STAGE_DIR / "adaptive_pll.c",
            STAGE_DIR / "c_replay.c",
            STAGE_DIR / "run_validation.py",
            STAGE_DIR / "test_stage1c.py",
            STAGE_DIR / "README.md",
        )
        if path.is_file()
    }
    builds: dict[str, dict] = {}
    comparison_summaries: list[dict] = []
    precision_summaries: list[dict] = []
    dataset_records: list[dict] = []
    all_gates_pass = True

    with tempfile.TemporaryDirectory(prefix="adaptive-pll-stage1c-") as temporary:
        build_dir = Path(temporary)
        executables: dict[str, Path] = {}
        for precision, define_value in (("double", "0"), ("single", "1")):
            executable, command = build_executable(
                precision, define_value, build_dir, environment
            )
            self_tests = run_c_self_tests(executable, environment)
            executables[precision] = executable
            builds[precision] = {
                "define": f"PLL_SINGLE_PRECISION={define_value}",
                "flags": BUILD_FLAGS,
                "command": command,
                "self_tests": self_tests,
            }

        for dataset_metadata in manifest["datasets"]:
            dataset_name = dataset_metadata.get("name", dataset_metadata.get("file"))
            require(dataset_name is not None, "dataset manifest entry has no filename")
            dataset_path = DATA_DIR / dataset_name
            dataset_hash = sha256_file(dataset_path)
            require(
                dataset_hash == dataset_metadata["sha256"],
                f"archived dataset hash mismatch: {dataset_name}",
            )
            samples = load_samples(dataset_path)
            require(
                len(samples) == int(dataset_metadata["rows"]),
                f"archived row count mismatch: {dataset_name}",
            )
            python_path = (
                GOLDEN_RESULTS_DIR
                / f"{Path(dataset_name).stem}_comparison.csv"
            )
            python_outputs = load_golden_outputs(python_path, samples)
            c_outputs: dict[str, list[COutput]] = {}
            c_paths: dict[str, Path] = {}
            replay_repeatability: dict[str, bool] = {}

            for precision in ("double", "single"):
                precision_dir = RESULTS_DIR / f"c_{precision}"
                precision_dir.mkdir(parents=True, exist_ok=True)
                output_path = precision_dir / f"{Path(dataset_name).stem}_output.csv"
                run_c_replay(
                    executables[precision], dataset_path, output_path, environment
                )
                first_bytes = output_path.read_bytes()
                with tempfile.TemporaryDirectory(
                    prefix="adaptive-pll-replay-", dir=str(RESULTS_DIR)
                ) as repeat_dir:
                    repeat_path = Path(repeat_dir) / "repeat.csv"
                    run_c_replay(
                        executables[precision], dataset_path, repeat_path, environment
                    )
                    repeatability = first_bytes == repeat_path.read_bytes()
                replay_repeatability[precision] = repeatability
                require(repeatability, f"replay not byte-repeatable: {dataset_name}/{precision}")
                c_paths[precision] = output_path
                c_outputs[precision] = load_c_outputs(output_path, samples)

            simscape_outputs = [sample.simscape for sample in samples]
            times = [sample.time_s for sample in samples]
            comparison_specs = (
                ("c_double_vs_simscape", c_outputs["double"], simscape_outputs),
                ("c_single_vs_simscape", c_outputs["single"], simscape_outputs),
                ("c_double_vs_python", c_outputs["double"], python_outputs),
                ("c_single_vs_python", c_outputs["single"], python_outputs),
            )
            per_dataset_metrics: dict[str, dict] = {}
            for label, c_rows, reference in comparison_specs:
                metrics = compare_outputs(reference, _as_series(c_rows), times)
                per_dataset_metrics[label] = metrics
                comparison_summaries.append(
                    _comparison_metric_row(
                        dataset_name,
                        len(samples),
                        dataset_metadata,
                        label,
                        metrics,
                    )
                )
                all_gates_pass = all_gates_pass and metrics["candidate_tolerances_pass"]

            precision_metrics = compare_outputs(
                _as_series(c_outputs["double"]),
                _as_series(c_outputs["single"]),
                times,
            )
            precision_row = _precision_metric_row(
                dataset_name,
                len(samples),
                dataset_metadata,
                precision_metrics,
            )
            single_input_cast_errors = [
                output.theta_used_rad - sample.theta_rad
                for output, sample in zip(c_outputs["single"], samples)
            ]
            precision_row["single_precision_input_cast_max_abs_error_rad"] = (
                _max_abs(single_input_cast_errors)
            )
            precision_row["single_precision_input_cast_rmse_rad"] = _rmse(
                single_input_cast_errors
            )
            precision_summaries.append(precision_row)

            comparison_path = (
                RESULTS_DIR
                / "comparisons"
                / f"{Path(dataset_name).stem}_comparison.csv"
            )
            rows = comparison_rows(
                samples,
                python_outputs,
                c_outputs["double"],
                c_outputs["single"],
            )
            write_csv(comparison_path, rows, list(rows[0].keys()))
            plot_paths = _write_dataset_plots(
                dataset_name,
                samples,
                python_outputs,
                c_outputs["double"],
                c_outputs["single"],
            )
            dataset_records.append(
                {
                    "name": dataset_name,
                    "archived_source": dataset_metadata.get("source", ""),
                    "sha256": dataset_hash,
                    "rows": len(samples),
                    "sample_time_s": SAMPLE_TIME_S,
                    "time_range_s": dataset_metadata.get("timeRange_s", []),
                    "quantized": dataset_metadata.get("quantized", False),
                    "scenario": dataset_metadata.get("scenario", ""),
                    "python_golden_csv": str(
                        python_path.relative_to(PACKAGE_DIR)
                    ),
                    "python_golden_csv_sha256": sha256_file(python_path),
                    "c_outputs": {
                        precision: {
                            "path": str(path.relative_to(STAGE_DIR)),
                            "sha256": sha256_file(path),
                            "input_angle_cast_max_abs_error_rad": _max_abs(
                                [
                                    output.theta_used_rad - sample.theta_rad
                                    for output, sample in zip(
                                        c_outputs[precision], samples
                                    )
                                ]
                            ),
                            "repeatable_independent_replay": replay_repeatability[
                                precision
                            ],
                        }
                        for precision, path in c_paths.items()
                    },
                    "comparison_csv": str(comparison_path.relative_to(STAGE_DIR)),
                    "comparison_metrics": per_dataset_metrics,
                    "single_vs_double_metrics": precision_metrics,
                    "plots": plot_paths,
                }
            )

    _write_aggregate_csvs(comparison_summaries, precision_summaries)
    after_hashes = stage1b_snapshot()
    stage1b_unchanged = baseline_hashes == after_hashes
    require(stage1b_unchanged, "one or more Stage 1B artifacts changed during Stage 1C")

    result = {
        "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
        "stage": "1C",
        "reference": {
            "chart_path": (
                "07_Excitation_Controller/Excitation_Selection/"
                "Adaptive PLL Excitation/01_Phase_Estimation/Adaptive PLL"
            ),
            "chart_sha256": manifest["referenceChart"]["sourceSha256"],
            "stage1a_chart_sha256": CHART_SHA256,
            "chart_hash_verified": True,
            "sample_time_s": manifest["referenceChart"]["sampleTime_s"],
            "estimator_parameters": manifest["referenceChart"]["parameters"],
            "phase_convention": "theta approximately A*cos(phi); phi is unwrapped",
            "stage1b_provenance_sha256": sha256_file(PROVENANCE_PATH),
            "stage1b_python_harness_sha256": sha256_file(PACKAGE_DIR / "harness.py"),
            "stage1b_run_info_sha256": sha256_file(RUN_INFO_PATH),
            "stage1b_run_info_python_tests": manifest.get(
                "verification", {}
            ).get("harnessUnitTests", {}).get("result", "see Stage 1B provenance"),
            "stage1b_candidate_replays_passed": len(manifest["datasets"]),
            "model_path": manifest.get("model", {}).get("path"),
            "model_file_sha256": manifest.get("model", {}).get(
                "localFileSha256"
            ),
            "data_dictionary_path": manifest.get("model", {}).get(
                "activeDictionaryPath"
            ),
            "data_dictionary_sha256": manifest.get("model", {}).get(
                "activeDictionaryLocalFileSha256"
            ),
            "archived_validation_runs": manifest.get("archivedValidationRuns", []),
            "current_reference_files": current_reference_files,
        },
        "repository_baselines": {
            "stage1b_recorded": {
                "thesis": manifest.get("thesisRepository", {}),
                "firmware": manifest.get("firmwareRepository", {}),
            },
            "live_read_only_check_at_run": repository_baselines,
            "note": (
                "Stage 1C wrote only under validation/adaptive_pll/stage1c; the "
                "Thesis repository was inspected but not modified."
            ),
        },
        "compiler": {
            **compiler,
            "smoke_test": (
                "Passed before Stage 1C implementation: standalone native C "
                "compile, link, and execution."
            ),
            "build_flags": BUILD_FLAGS,
            "fast_math_enabled": False,
            "builds": builds,
        },
        "python_self_tests": python_self_tests,
        "candidate_tolerances": CRITERIA,
        "candidate_tolerances_are_provisional": True,
        "mathematical_transcription": {
            "reference": "Current nested Adaptive PLL chart; parameters unchanged.",
            "precision_policy": (
                "Each build uses the same source and constants cast to pll_real_t; "
                "trigonometric and absolute-value functions are precision-specific."
            ),
            "nonfinite_input_policy": (
                "Replay parser rejects nonfinite or malformed CSV inputs. The "
                "Simscape chart's estimator behavior for invalid input is undefined "
                "and is not assigned new estimator semantics."
            ),
        },
        "stage1b_artifact_hashes_before": baseline_hashes,
        "stage1b_artifact_hashes_after": after_hashes,
        "stage1b_artifacts_unchanged": stage1b_unchanged,
        "stage1c_source_hashes": source_hashes,
        "datasets": dataset_records,
        "aggregate_summary_csv": "results/comparison_summary.csv",
        "precision_summary_csv": "results/precision_summary.csv",
        "all_c_vs_reference_candidate_gates_pass": all_gates_pass,
        "unresolved_reference_behavior": [
            "The chart does not define behavior for nonfinite or missing angle samples.",
            "Sensor staleness and dropout/reacquisition policies are outside this stage.",
        ],
    }
    provenance_path = STAGE_DIR / "provenance.json"
    provenance_path.write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"Compiler: {compiler['version']} ({compiler['target']})")
    for precision, build in builds.items():
        test = build["self_tests"]
        print(
            f"{precision}: {test['passed']} C self-tests passed, "
            f"{test['failed']} failed"
        )
    print(
        f"Datasets: {len(dataset_records)}; C-vs-reference candidate gates: "
        f"{'PASS' if all_gates_pass else 'FAIL'}"
    )
    print(f"Stage 1B artifacts unchanged: {stage1b_unchanged}")
    print(f"Provenance: {provenance_path}")
    print(f"Results: {RESULTS_DIR}")
    return 0 if all_gates_pass else 1


if __name__ == "__main__":
    try:
        raise SystemExit(run_validation())
    except (OSError, RuntimeError, ValueError, KeyError, csv.Error) as error:
        print(f"Stage 1C validation failed: {error}", file=sys.stderr)
        raise SystemExit(2)
