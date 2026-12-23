"""Host-only replay of the Simscape Adaptive_PLL MATLAB Function chart."""

from __future__ import annotations

import argparse
import csv
import hashlib
import html
import json
import math
import statistics
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence


SAMPLE_TIME_S = 0.005
KP = 3.535533905932738
KI = 6.25
KA = 1.5
MIN_OMEGA_RAD_S = 2.0
MAX_OMEGA_RAD_S = 12.0
MIN_AMPLITUDE_RAD = math.pi / 180.0
MAX_AMPLITUDE_RAD = math.pi
TIME_GRID_TOLERANCE_S = 1e-8

EXPECTED_CHART_SHA256 = (
    "ca74c8448ed08e77e1f0cbbf3be4a9b02ba9f89f4eb0b999785646c391b44666"
)

CANDIDATE_TOLERANCES = {
    "validity_exact": True,
    "acquisition_sample_exact": True,
    "acquisition_time_difference_s_max": SAMPLE_TIME_S,
    "wrapped_phase_rmse_deg_max": 0.5,
    "wrapped_phase_max_abs_deg_max": 1.0,
    "frequency_max_abs_error_rad_s": 0.01,
    "amplitude_max_abs_error_deg": 0.1,
}

REQUIRED_COLUMNS = (
    "Time_s",
    "Theta_rad",
    "Phase_rad",
    "Frequency_rad_s",
    "Valid",
    "Amplitude_rad",
    "AcquisitionElapsed_s",
)


@dataclass(frozen=True)
class Estimate:
    phi_rad: float
    omega_rad_s: float
    valid: bool
    amplitude_rad: float
    acquisition_elapsed_s: float


@dataclass(frozen=True)
class Sample:
    index: int
    time_s: float
    theta_rad: float
    reference_phi_rad: float
    reference_omega_rad_s: float
    reference_valid: bool
    reference_amplitude_rad: float
    reference_acquisition_elapsed_s: float


class AdaptivePLL:
    """Double-precision, sample-for-sample transcription of the chart logic."""

    def __init__(self) -> None:
        self.reset()

    @property
    def sample_count(self) -> int:
        return self._sample_count

    def reset(self) -> None:
        self._locked = False
        self._last_cross = math.nan
        self._last_direction = 0.0
        self._peak = 0.0
        self._previous_theta = math.nan
        self._phase_state = 0.0
        self._frequency_state = 0.0
        self._amplitude_state = MIN_AMPLITUDE_RAD
        self._sample_count = 0
        self._acquisition_time = math.nan

    def step(self, theta_rad: float) -> Estimate:
        """Process one finite angle sample; invalid-input policy is harness-only."""
        if not math.isfinite(theta_rad):
            raise ValueError("theta_rad must be finite; the chart defines no such policy")

        t = self._sample_count * SAMPLE_TIME_S
        self._sample_count += 1

        if not self._locked:
            self._peak = max(self._peak, abs(theta_rad))
            direction = 0.0

            if self._previous_theta > 0.0 and theta_rad <= 0.0:
                direction = -1.0
            elif self._previous_theta < 0.0 and theta_rad >= 0.0:
                direction = 1.0

            if direction != 0.0:
                crossing_time = (
                    t
                    - SAMPLE_TIME_S
                    + SAMPLE_TIME_S
                    * self._previous_theta
                    / (self._previous_theta - theta_rad)
                )

                if (
                    math.isfinite(self._last_cross)
                    and direction != self._last_direction
                ):
                    candidate = math.pi / (crossing_time - self._last_cross)
                    if (
                        MIN_OMEGA_RAD_S <= candidate <= MAX_OMEGA_RAD_S
                        and self._peak >= MIN_AMPLITUDE_RAD
                    ):
                        self._frequency_state = candidate
                        self._amplitude_state = min(
                            MAX_AMPLITUDE_RAD,
                            max(MIN_AMPLITUDE_RAD, self._peak),
                        )

                        if direction == -1.0:
                            self._phase_state = math.pi / 2.0
                        else:
                            self._phase_state = 3.0 * math.pi / 2.0

                        self._phase_state += self._frequency_state * (
                            t - crossing_time
                        )
                        self._locked = True
                        self._acquisition_time = t

                self._last_cross = crossing_time
                self._last_direction = direction

        self._previous_theta = theta_rad

        if not self._locked:
            return Estimate(0.0, 0.0, False, 0.0, 0.0)

        # The MATLAB Function block outputs current states before updating them.
        phi = self._phase_state
        omega = self._frequency_state
        amplitude = self._amplitude_state
        acquisition_elapsed = t - self._acquisition_time

        theta_estimated = amplitude * math.cos(phi)
        residual = theta_rad - theta_estimated
        phase_error = (
            -2.0 * residual / max(amplitude, MIN_AMPLITUDE_RAD) * math.sin(phi)
        )

        self._phase_state = phi + SAMPLE_TIME_S * (
            omega + KP * phase_error
        )
        self._frequency_state = min(
            MAX_OMEGA_RAD_S,
            max(
                MIN_OMEGA_RAD_S,
                omega + SAMPLE_TIME_S * KI * phase_error,
            ),
        )
        self._amplitude_state = min(
            MAX_AMPLITUDE_RAD,
            max(
                MIN_AMPLITUDE_RAD,
                amplitude
                + SAMPLE_TIME_S * 2.0 * KA * residual * math.cos(phi),
            ),
        )

        return Estimate(phi, omega, True, amplitude, acquisition_elapsed)


def wrapped_phase_difference_deg(estimate_rad: float, reference_rad: float) -> float:
    """Shortest signed angular difference, in degrees."""
    delta = estimate_rad - reference_rad
    return math.degrees(math.atan2(math.sin(delta), math.cos(delta)))


def validate_time_grid(times_s: Sequence[float]) -> None:
    if len(times_s) < 2:
        raise ValueError("at least two samples are required")
    for index, actual in enumerate(times_s):
        expected = index * SAMPLE_TIME_S
        if not math.isfinite(actual) or abs(actual - expected) > TIME_GRID_TOLERANCE_S:
            raise ValueError(
                f"sample {index} time {actual!r} is off the fixed 5 ms grid "
                f"(expected {expected:.12g} s); no resampling is performed"
            )


def _finite_float(row: dict[str, str], column: str, row_number: int) -> float:
    value = row.get(column)
    if value is None or not value.strip():
        raise ValueError(f"CSV row {row_number}: missing {column}")
    try:
        parsed = float(value)
    except ValueError as exc:
        raise ValueError(
            f"CSV row {row_number}: {column} is not numeric: {value!r}"
        ) from exc
    if not math.isfinite(parsed):
        raise ValueError(
            f"CSV row {row_number}: {column} is nonfinite; "
            "the chart's behavior is not defined by this harness"
        )
    return parsed


def load_samples(path: Path) -> list[Sample]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError(f"{path}: CSV has no header")
        missing = [column for column in REQUIRED_COLUMNS if column not in reader.fieldnames]
        if missing:
            raise ValueError(f"{path}: missing required columns: {', '.join(missing)}")

        samples: list[Sample] = []
        times: list[float] = []
        for row_number, row in enumerate(reader, start=2):
            if None in row:
                raise ValueError(f"{path}: CSV row {row_number} has extra fields")
            time_s = _finite_float(row, "Time_s", row_number)
            valid_value = _finite_float(row, "Valid", row_number)
            if valid_value not in (0.0, 1.0):
                raise ValueError(
                    f"{path}: CSV row {row_number}: Valid must be exactly 0 or 1"
                )
            times.append(time_s)
            samples.append(
                Sample(
                    index=len(samples),
                    time_s=time_s,
                    theta_rad=_finite_float(row, "Theta_rad", row_number),
                    reference_phi_rad=_finite_float(row, "Phase_rad", row_number),
                    reference_omega_rad_s=_finite_float(
                        row, "Frequency_rad_s", row_number
                    ),
                    reference_valid=valid_value == 1.0,
                    reference_amplitude_rad=_finite_float(
                        row, "Amplitude_rad", row_number
                    ),
                    reference_acquisition_elapsed_s=_finite_float(
                        row, "AcquisitionElapsed_s", row_number
                    ),
                )
            )

    validate_time_grid(times)
    return samples


def _rmse(values: Sequence[float]) -> float | None:
    if not values:
        return None
    return math.sqrt(statistics.fmean(value * value for value in values))


def _max_abs(values: Sequence[float]) -> float | None:
    if not values:
        return None
    return max(abs(value) for value in values)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def replay_dataset(path: Path, output_dir: Path) -> dict[str, object]:
    samples = load_samples(path)
    pll = AdaptivePLL()
    estimates = [pll.step(sample.theta_rad) for sample in samples]

    comparison_path = output_dir / f"{path.stem}_comparison.csv"
    phase_errors: list[float] = []
    frequency_errors: list[float] = []
    amplitude_errors_deg: list[float] = []
    acquisition_elapsed_errors: list[float] = []
    validity_mismatches = 0
    preacquisition_zero_match = True
    reference_valid_indices: list[int] = []
    estimate_valid_indices: list[int] = []

    with comparison_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            (
                "sample_index",
                "time_s",
                "theta_rad",
                "reference_valid",
                "replay_valid",
                "valid_match",
                "reference_phi_rad",
                "replay_phi_rad",
                "wrapped_phase_error_deg",
                "reference_omega_rad_s",
                "replay_omega_rad_s",
                "frequency_error_rad_s",
                "reference_amplitude_rad",
                "replay_amplitude_rad",
                "amplitude_error_deg",
                "reference_acquisition_elapsed_s",
                "replay_acquisition_elapsed_s",
                "acquisition_elapsed_error_s",
                "preacquisition_zero_match",
            )
        )

        for sample, estimate in zip(samples, estimates):
            valid_match = sample.reference_valid == estimate.valid
            if not valid_match:
                validity_mismatches += 1
            if sample.reference_valid:
                reference_valid_indices.append(sample.index)
            if estimate.valid:
                estimate_valid_indices.append(sample.index)

            phase_error: float | str = ""
            frequency_error: float | str = ""
            amplitude_error_deg: float | str = ""
            acq_elapsed_error: float | str = ""
            if sample.reference_valid and estimate.valid:
                phase_error = wrapped_phase_difference_deg(
                    estimate.phi_rad, sample.reference_phi_rad
                )
                frequency_error = (
                    estimate.omega_rad_s - sample.reference_omega_rad_s
                )
                amplitude_error_deg = math.degrees(
                    estimate.amplitude_rad - sample.reference_amplitude_rad
                )
                acq_elapsed_error = (
                    estimate.acquisition_elapsed_s
                    - sample.reference_acquisition_elapsed_s
                )
                phase_errors.append(phase_error)
                frequency_errors.append(frequency_error)
                amplitude_errors_deg.append(amplitude_error_deg)
                acquisition_elapsed_errors.append(acq_elapsed_error)

            preacquisition_match: bool | str = ""
            if not sample.reference_valid:
                preacquisition_match = (
                    not estimate.valid
                    and sample.reference_phi_rad == 0.0
                    and sample.reference_omega_rad_s == 0.0
                    and sample.reference_amplitude_rad == 0.0
                    and sample.reference_acquisition_elapsed_s == 0.0
                    and estimate.phi_rad == 0.0
                    and estimate.omega_rad_s == 0.0
                    and estimate.amplitude_rad == 0.0
                    and estimate.acquisition_elapsed_s == 0.0
                )
                preacquisition_zero_match = (
                    preacquisition_zero_match and preacquisition_match
                )

            writer.writerow(
                (
                    sample.index,
                    f"{sample.time_s:.12g}",
                    f"{sample.theta_rad:.17g}",
                    int(sample.reference_valid),
                    int(estimate.valid),
                    int(valid_match),
                    f"{sample.reference_phi_rad:.17g}",
                    f"{estimate.phi_rad:.17g}",
                    "" if phase_error == "" else f"{phase_error:.12g}",
                    f"{sample.reference_omega_rad_s:.17g}",
                    f"{estimate.omega_rad_s:.17g}",
                    "" if frequency_error == "" else f"{frequency_error:.12g}",
                    f"{sample.reference_amplitude_rad:.17g}",
                    f"{estimate.amplitude_rad:.17g}",
                    "" if amplitude_error_deg == "" else f"{amplitude_error_deg:.12g}",
                    f"{sample.reference_acquisition_elapsed_s:.17g}",
                    f"{estimate.acquisition_elapsed_s:.17g}",
                    "" if acq_elapsed_error == "" else f"{acq_elapsed_error:.12g}",
                    "" if preacquisition_match == "" else int(preacquisition_match),
                )
            )

    reference_first_valid = (
        reference_valid_indices[0] if reference_valid_indices else None
    )
    estimate_first_valid = estimate_valid_indices[0] if estimate_valid_indices else None
    reference_acquisition_time = (
        samples[reference_first_valid].time_s
        if reference_first_valid is not None
        else None
    )
    estimate_acquisition_time = (
        samples[estimate_first_valid].time_s
        if estimate_first_valid is not None
        else None
    )
    acquisition_time_difference = (
        abs(estimate_acquisition_time - reference_acquisition_time)
        if reference_acquisition_time is not None
        and estimate_acquisition_time is not None
        else None
    )

    phase_rmse = _rmse(phase_errors)
    phase_max = _max_abs(phase_errors)
    frequency_max = _max_abs(frequency_errors)
    amplitude_max = _max_abs(amplitude_errors_deg)
    acquisition_elapsed_max = _max_abs(acquisition_elapsed_errors)

    candidate_results = {
        "validity_exact": validity_mismatches == 0,
        "acquisition_sample_exact": reference_first_valid == estimate_first_valid,
        "acquisition_time_within_5ms": (
            acquisition_time_difference is not None
            and acquisition_time_difference <= SAMPLE_TIME_S
        ),
        "wrapped_phase_rmse_within_0_5deg": (
            phase_rmse is not None and phase_rmse <= 0.5
        ),
        "wrapped_phase_max_within_1deg": phase_max is not None and phase_max <= 1.0,
        "frequency_max_within_0_01rad_s": (
            frequency_max is not None and frequency_max <= 0.01
        ),
        "amplitude_max_within_0_1deg": (
            amplitude_max is not None and amplitude_max <= 0.1
        ),
        "preacquisition_outputs_zero_match": preacquisition_zero_match,
    }

    summary: dict[str, object] = {
        "dataset": path.name,
        "dataset_sha256": _sha256(path),
        "rows": len(samples),
        "sample_time_s": SAMPLE_TIME_S,
        "time_start_s": samples[0].time_s,
        "time_end_s": samples[-1].time_s,
        "reference_valid_samples": len(reference_valid_indices),
        "replay_valid_samples": len(estimate_valid_indices),
        "validity_mismatch_samples": validity_mismatches,
        "reference_first_valid_sample_index": reference_first_valid,
        "replay_first_valid_sample_index": estimate_first_valid,
        "reference_acquisition_time_s": reference_acquisition_time,
        "replay_acquisition_time_s": estimate_acquisition_time,
        "acquisition_time_difference_s": acquisition_time_difference,
        "valid_sample_comparison_count": len(phase_errors),
        "wrapped_phase_rmse_deg": phase_rmse,
        "wrapped_phase_mean_error_deg": (
            statistics.fmean(phase_errors) if phase_errors else None
        ),
        "wrapped_phase_max_abs_error_deg": phase_max,
        "frequency_rmse_rad_s": _rmse(frequency_errors),
        "frequency_mean_error_rad_s": (
            statistics.fmean(frequency_errors) if frequency_errors else None
        ),
        "frequency_max_abs_error_rad_s": frequency_max,
        "amplitude_rmse_deg": _rmse(amplitude_errors_deg),
        "amplitude_mean_error_deg": (
            statistics.fmean(amplitude_errors_deg)
            if amplitude_errors_deg
            else None
        ),
        "amplitude_max_abs_error_deg": amplitude_max,
        "acquisition_elapsed_max_abs_error_s": acquisition_elapsed_max,
        "preacquisition_samples": (
            reference_first_valid if reference_first_valid is not None else len(samples)
        ),
        "preacquisition_outputs_zero_match": preacquisition_zero_match,
        "candidate_tolerance_results": candidate_results,
        "candidate_tolerances_pass": all(candidate_results.values()),
        "criteria_are_provisional_not_previously_validated": True,
        "comparison_csv": comparison_path.name,
    }

    summary_path = output_dir / f"{path.stem}_summary.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )

    _write_plots(path.stem, samples, estimates, output_dir)
    return summary


def _write_plots(
    stem: str,
    samples: Sequence[Sample],
    estimates: Sequence[Estimate],
    output_dir: Path,
) -> None:
    times = [sample.time_s for sample in samples]
    first_valid = next(
        (sample.time_s for sample in samples if sample.reference_valid), None
    )
    preacquisition_count = next(
        (index for index, sample in enumerate(samples) if sample.reference_valid),
        len(samples),
    )
    replay_phase_error: list[float | None] = []
    replay_frequency_error: list[float | None] = []
    replay_amplitude_error: list[float | None] = []
    acquisition_elapsed_error: list[float | None] = []
    valid_mismatch: list[float | None] = []

    for sample, estimate in zip(samples, estimates):
        is_valid_pair = sample.reference_valid and estimate.valid
        if is_valid_pair:
            replay_phase_error.append(
                wrapped_phase_difference_deg(
                    estimate.phi_rad, sample.reference_phi_rad
                )
            )
            replay_frequency_error.append(
                estimate.omega_rad_s - sample.reference_omega_rad_s
            )
            replay_amplitude_error.append(
                math.degrees(estimate.amplitude_rad - sample.reference_amplitude_rad)
            )
            acquisition_elapsed_error.append(
                estimate.acquisition_elapsed_s
                - sample.reference_acquisition_elapsed_s
            )
        else:
            replay_phase_error.append(None)
            replay_frequency_error.append(None)
            replay_amplitude_error.append(None)
            acquisition_elapsed_error.append(None)
        valid_mismatch.append(
            0.0 if sample.reference_valid == estimate.valid else 1.0
        )

    output_panels = [
        (
            "Sampled angle",
            "rad",
            [("theta", "#555555", [sample.theta_rad for sample in samples])],
        ),
        (
            "Unwrapped phase",
            "rad",
            [
                ("Simscape", "#0072B2", [s.reference_phi_rad for s in samples]),
                ("Replay", "#D55E00", [e.phi_rad for e in estimates]),
            ],
        ),
        (
            "Frequency",
            "rad/s",
            [
                ("Simscape", "#0072B2", [s.reference_omega_rad_s for s in samples]),
                ("Replay", "#D55E00", [e.omega_rad_s for e in estimates]),
            ],
        ),
        (
            "Amplitude",
            "rad",
            [
                ("Simscape", "#0072B2", [s.reference_amplitude_rad for s in samples]),
                ("Replay", "#D55E00", [e.amplitude_rad for e in estimates]),
            ],
        ),
    ]
    error_panels = [
        ("Wrapped phase difference", "deg", [("Replay - Simscape", "#7A3E9D", replay_phase_error)]),
        ("Frequency difference", "rad/s", [("Replay - Simscape", "#00865A", replay_frequency_error)]),
        ("Amplitude difference", "deg", [("Replay - Simscape", "#C64E00", replay_amplitude_error)]),
        ("Acquisition elapsed-time difference", "s", [("Replay - Simscape", "#5D6D7E", acquisition_elapsed_error)]),
        ("Validity mismatch (0 = match)", "flag", [("Mismatch", "#B22222", valid_mismatch)]),
    ]

    _write_svg(
        output_dir / f"{stem}_outputs.svg",
        f"{stem}: Simscape outputs and host replay",
        times,
        output_panels,
        preacquisition_count,
        first_valid,
    )
    _write_svg(
        output_dir / f"{stem}_errors.svg",
        f"{stem}: sample-aligned diagnostic differences",
        times,
        error_panels,
        preacquisition_count,
        first_valid,
    )


def _write_svg(
    path: Path,
    title: str,
    times: Sequence[float],
    panels: Sequence[
        tuple[str, str, Sequence[tuple[str, str, Sequence[float | None]]]]
    ],
    preacquisition_count: int,
    first_valid_time: float | None,
) -> None:
    width = 1120
    panel_height = 205
    height = 86 + panel_height * len(panels)
    left = 92
    right = 26
    top = 58
    plot_width = width - left - right
    x_min = times[0]
    x_max = times[-1]
    x_span = max(x_max - x_min, 1e-12)
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">',
        "<style>text{font-family:Segoe UI,Arial,sans-serif;fill:#222}"
        ".grid{stroke:#ddd;stroke-width:1}.axis{stroke:#333;stroke-width:1}"
        ".lock{stroke:#111;stroke-width:1.5;stroke-dasharray:6 4}"
        ".pre{fill:#fff4d6}.series{fill:none;stroke-width:1.35}</style>",
        f'<text x="{left}" y="28" font-size="18" font-weight="600">{html.escape(title)}</text>',
        f'<text x="{left}" y="46" font-size="11">Shaded region: pre-acquisition; dashed line: first Simscape-valid sample'
        f'{" at " + format(first_valid_time, ".4f") + " s" if first_valid_time is not None else ""}</text>',
    ]
    if first_valid_time is not None:
        first_valid_x = left + (first_valid_time - x_min) / x_span * plot_width
    else:
        first_valid_x = left + plot_width

    for panel_index, (panel_title, unit, series) in enumerate(panels):
        panel_top = top + panel_index * panel_height
        plot_top = panel_top + 22
        plot_bottom = panel_top + panel_height - 30
        plot_height = plot_bottom - plot_top
        all_values = [
            value
            for _, _, values in series
            for value in values
            if value is not None and math.isfinite(value)
        ]
        if not all_values:
            y_min, y_max = -1.0, 1.0
        else:
            y_min = min(all_values)
            y_max = max(all_values)
            span = y_max - y_min
            padding = span * 0.08 if span else max(abs(y_min) * 0.08, 1.0)
            y_min -= padding
            y_max += padding
        y_span = max(y_max - y_min, 1e-12)

        lines.append(
            f'<text x="{left}" y="{panel_top + 14}" font-size="13" font-weight="600">'
            f"{html.escape(panel_title)} ({html.escape(unit)})</text>"
        )
        if preacquisition_count:
            pre_x = left + (
                times[min(preacquisition_count, len(times) - 1)] - x_min
            ) / x_span * plot_width
            lines.append(
                f'<rect class="pre" x="{left}" y="{plot_top}" width="{max(0, pre_x-left):.2f}" '
                f'height="{plot_height}"/>'
            )

        for tick in range(5):
            fraction = tick / 4.0
            y = plot_bottom - fraction * plot_height
            value = y_min + fraction * y_span
            lines.append(
                f'<line class="grid" x1="{left}" y1="{y:.2f}" x2="{left + plot_width}" y2="{y:.2f}"/>'
            )
            lines.append(
                f'<text x="{left - 8}" y="{y + 4:.2f}" text-anchor="end" font-size="10">'
                f"{value:.5g}</text>"
            )
        lines.append(
            f'<line class="axis" x1="{left}" y1="{plot_bottom}" x2="{left + plot_width}" y2="{plot_bottom}"/>'
        )
        lines.append(
            f'<line class="axis" x1="{left}" y1="{plot_top}" x2="{left}" y2="{plot_bottom}"/>'
        )

        if first_valid_time is not None:
            lines.append(
                f'<line class="lock" x1="{first_valid_x:.2f}" y1="{plot_top}" '
                f'x2="{first_valid_x:.2f}" y2="{plot_bottom}"/>'
            )

        legend_x = left + 12
        for name, color, values in series:
            segment: list[str] = []
            for time_s, value in zip(times, values):
                if value is None or not math.isfinite(value):
                    if segment:
                        lines.append(
                            f'<polyline class="series" stroke="{color}" points="{" ".join(segment)}"/>'
                        )
                        segment = []
                    continue
                x = left + (time_s - x_min) / x_span * plot_width
                y = plot_bottom - (value - y_min) / y_span * plot_height
                segment.append(f"{x:.2f},{y:.2f}")
            if segment:
                lines.append(
                    f'<polyline class="series" stroke="{color}" points="{" ".join(segment)}"/>'
                )
            lines.append(
                f'<line x1="{legend_x}" y1="{plot_top + 10}" x2="{legend_x + 18}" '
                f'y2="{plot_top + 10}" stroke="{color}" stroke-width="2"/>'
            )
            lines.append(
                f'<text x="{legend_x + 23}" y="{plot_top + 14}" font-size="10">'
                f"{html.escape(name)}</text>"
            )
            legend_x += 135

        lines.append(
            f'<text x="{left}" y="{plot_bottom + 19}" font-size="10">{x_min:.4g} s</text>'
        )
        lines.append(
            f'<text x="{left + plot_width}" y="{plot_bottom + 19}" text-anchor="end" '
            f'font-size="10">{x_max:.4g} s</text>'
        )

    lines.append("</svg>")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_csv(path: Path, rows: Sequence[dict[str, object]]) -> None:
    if not rows:
        return
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Replay archived 5 ms Simscape angle traces through an isolated "
            "Adaptive_PLL reference transcription."
        )
    )
    parser.add_argument(
        "--dataset",
        action="append",
        help="sample CSV basename in the adjacent data directory; repeatable",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="output directory (default: adjacent results directory)",
    )
    args = parser.parse_args(argv)

    package_dir = Path(__file__).resolve().parent
    data_dir = package_dir / "data"
    output_dir = args.output_dir or package_dir / "results"
    output_dir.mkdir(parents=True, exist_ok=True)

    if args.dataset:
        dataset_paths = [data_dir / name for name in args.dataset]
    else:
        dataset_paths = sorted(data_dir.glob("*_samples.csv"))
    if not dataset_paths:
        parser.error("no sample datasets selected or found")
    for path in dataset_paths:
        if path.parent.resolve() != data_dir.resolve() or not path.is_file():
            parser.error(f"dataset must be an existing file in {data_dir}: {path}")

    summaries = [replay_dataset(path, output_dir) for path in dataset_paths]
    summary_csv_rows: list[dict[str, object]] = []
    for summary in summaries:
        candidate_results = summary["candidate_tolerance_results"]
        if not isinstance(candidate_results, dict):
            raise TypeError("candidate tolerance results must be a mapping")
        flattened = {
            key: value
            for key, value in summary.items()
            if key != "candidate_tolerance_results"
        }
        flattened.update(candidate_results)
        summary_csv_rows.append(flattened)
    _write_csv(output_dir / "summary.csv", summary_csv_rows)

    run_info = {
        "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
        "reference_chart_sha256": EXPECTED_CHART_SHA256,
        "sample_time_s": SAMPLE_TIME_S,
        "estimator_parameters": {
            "kp": KP,
            "ki": KI,
            "kA": KA,
            "minOmega_rad_s": MIN_OMEGA_RAD_S,
            "maxOmega_rad_s": MAX_OMEGA_RAD_S,
            "minA_rad": MIN_AMPLITUDE_RAD,
            "maxA_rad": MAX_AMPLITUDE_RAD,
        },
        "candidate_tolerances": CANDIDATE_TOLERANCES,
        "candidate_tolerances_are_provisional": True,
        "harness_sha256": _sha256(Path(__file__)),
        "datasets": [
            {"name": path.name, "sha256": _sha256(path)} for path in dataset_paths
        ],
        "summaries": [
            {
                "dataset": row["dataset"],
                "candidate_tolerances_pass": row["candidate_tolerances_pass"],
            }
            for row in summaries
        ],
    }
    (output_dir / "run_info.json").write_text(
        json.dumps(run_info, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )

    for summary in summaries:
        print(
            f"{summary['dataset']}: valid "
            f"{summary['reference_valid_samples']}/{summary['replay_valid_samples']}, "
            f"acquisition index "
            f"{summary['reference_first_valid_sample_index']}/"
            f"{summary['replay_first_valid_sample_index']}, "
            f"phase RMSE={summary['wrapped_phase_rmse_deg']:.9g} deg, "
            f"max |dOmega|={summary['frequency_max_abs_error_rad_s']:.9g} rad/s, "
            f"max |dA|={summary['amplitude_max_abs_error_deg']:.9g} deg, "
            f"candidate={'PASS' if summary['candidate_tolerances_pass'] else 'FAIL'}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
