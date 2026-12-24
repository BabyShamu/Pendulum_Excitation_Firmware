"""Plot a disconnected chart replay and its two numerical candidates."""
import argparse
import csv
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt


def load(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def values(rows: list[dict[str, str]], name: str, scale: float = 1.0) -> list[float]:
    return [float(row[name]) * scale for row in rows]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--high", type=Path, required=True)
    parser.add_argument("--mixed", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    reference, high, mixed = (load(p) for p in (args.reference, args.high, args.mixed))
    if not reference or len(reference) != len(high) or len(reference) != len(mixed):
        raise RuntimeError("Reference and candidates have inconsistent lengths")
    time = values(reference, "time_s")
    if time != values(high, "time_s") or time != values(mixed, "time_s"):
        raise RuntimeError("Reference and candidate time grids differ")
    fig, axes = plt.subplots(7, 1, figsize=(12, 17), sharex=True, constrained_layout=True)
    axes[0].plot(time, values(reference, "theta_rad"), label="input angle [rad]")
    axes[0].plot(time, values(reference, "amplitude_rad"), label="PLL amplitude [rad]")
    axes[0].plot(time, values(reference, "target_deg", 3.141592653589793 / 180), label="target [rad]")
    for data, label in ((reference, "reference"), (high, "binary64"), (mixed, "mixed")):
        axes[1].plot(time, values(data, "phase_rad"), label=f"{label} phase")
        axes[2].plot(time, values(data, "frequency_rad_s"), label=f"{label} frequency")
        axes[3].plot(time, values(data, "scaling_gain"), label=f"{label} scaling")
        axes[4].plot(time, values(data, "raw_m", 1000), label=f"{label} raw")
        axes[4].plot(time, values(data, "governed_mm"), linestyle="--", label=f"{label} governed")
    axes[3].plot(time, values(reference, "reg_gain"), color="black", linestyle=":", label="regulator")
    for name in ("governor_lambda", "peak_stroke_mm", "peak_speed_rad_s",
                 "peak_acceleration_m_s2", "fallback_feasible"):
        axes[5].plot(time, values(reference, name), label=name)
    axes[6].plot(time, values(reference, "protection_stop"), label="protection stop")
    axes[6].plot(time, values(reference, "protection_dwell_s"), label="dwell [s]")
    axes[6].plot(time, values(reference, "reset"), label="reset")
    axes[0].set_title("Offline computational replay; not an actuator command")
    axes[1].set_ylabel("phase [rad]")
    axes[2].set_ylabel("frequency [rad/s]")
    axes[3].set_ylabel("gain")
    axes[4].set_ylabel("request [mm]")
    axes[5].set_ylabel("governor")
    axes[6].set_ylabel("protection")
    axes[6].set_xlabel("time [s]; PLL-path delay is commented through")
    for axis in axes:
        axis.grid(True, alpha=0.3)
        axis.legend(loc="upper right", fontsize=7, ncol=3)
    with args.output.open("xb") as stream:
        fig.savefig(stream, format="png", dpi=120)
    plt.close(fig)


if __name__ == "__main__":
    main()
