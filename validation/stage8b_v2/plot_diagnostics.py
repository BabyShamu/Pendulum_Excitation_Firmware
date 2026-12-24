"""Plot synchronized archived numerical replay and comparison diagnostics."""
from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from plot_replay import load, values


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--high", type=Path, required=True)
    parser.add_argument("--mixed", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    ref, high, mixed = (load(p) for p in (args.reference, args.high, args.mixed))
    if not ref or len(ref) != len(high) or len(ref) != len(mixed):
        raise RuntimeError("Reference and candidates have inconsistent lengths")
    time = values(ref, "time_s")
    if time != values(high, "time_s") or time != values(mixed, "time_s"):
        raise RuntimeError("Reference and candidates have different time grids")
    fig, axes = plt.subplots(9, 1, figsize=(14, 23), sharex=True, constrained_layout=True)
    for field, label, factor in (("theta_rad", "input angle", 1),
                                 ("amplitude_rad", "PLL amplitude", 1),
                                 ("target_deg", "target", 3.141592653589793 / 180)):
        axes[0].plot(time, values(ref, field, factor), label=label)
    for data, label in ((ref, "chart"), (high, "binary64"), (mixed, "mixed")):
        axes[1].plot(time, values(data, "governed_mm"), label=label)
        axes[2].plot(time, values(data, "raw_m", 1000), label=f"{label} raw")
        axes[2].plot(time, values(data, "governed_mm"), linestyle="--", label=f"{label} governed")
    for field, label, limit in (("peak_stroke_mm", "predicted stroke", 7.5),
                                ("peak_speed_rad_s", "predicted speed", 20),
                                ("peak_acceleration_m_s2", "predicted acceleration", 2)):
        axes[3].plot(time, values(ref, field, 1 / limit), label=label)
    axes[3].axhline(1, color="black", linestyle=":", label="nominal limit")
    axes[4].plot(time, values(ref, "governor_lambda"), label="lambda")
    axes[4].plot(time, values(ref, "fallback_feasible"), label="fallback feasible", alpha=0.7)
    axes[4].plot(time, values(ref, "protection_stop"), label="protection latch")
    axes[4].plot(time, values(ref, "pll_valid"), label="PLL valid", linestyle=":")
    for field, axis, factor, label in (("phase_rad", 5, 1, "phase"),
                                       ("frequency_rad_s", 5, 1, "frequency"),
                                       ("raw_m", 6, 1000, "raw"),
                                       ("governed_mm", 7, 1, "governed"),
                                       ("governor_lambda", 8, 1, "lambda")):
        reference = values(ref, field, factor)
        for data, kind in ((high, "binary64"), (mixed, "mixed")):
            candidate = values(data, field, factor)
            axes[axis].plot(time, [a - b for a, b in zip(candidate, reference)],
                            label=f"{kind} {label}")
    labels = ("angle [rad]", "governed [mm]", "numerical request [mm]",
              "peak / nominal limit", "status / lambda", "phase [rad], frequency [rad/s]",
              "raw error [mm]", "governed error [mm]", "lambda error")
    for axis, label in zip(axes, labels):
        axis.set_ylabel(label)
        axis.grid(True, alpha=0.3)
        axis.legend(loc="upper right", fontsize=7, ncol=3)
    axes[0].set_title("Disconnected numerical replay: predicted requests, not measured pivot motion")
    axes[-1].set_xlabel("time [s]")
    with args.output.open("xb") as stream:
        fig.savefig(stream, format="png", dpi=130)
    plt.close(fig)


if __name__ == "__main__":
    main()
