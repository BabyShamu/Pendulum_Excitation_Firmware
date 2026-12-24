"""Plot disconnected lifecycle state-boundary counterfactuals."""
from __future__ import annotations

import argparse
import csv
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--scenario", default="missing")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with args.input.open(newline="", encoding="utf-8") as stream:
        rows = [r for r in csv.DictReader(stream) if r["scenario"] == args.scenario]
    if not rows or {r["policy"] for r in rows} != {"0", "1", "2"}:
        raise RuntimeError("Missing lifecycle policies")
    fig, axes = plt.subplots(5, 1, figsize=(12, 12), sharex=True, constrained_layout=True)
    labels = {"0": "advance with zero", "1": "freeze", "2": "reset"}
    for policy, label in labels.items():
        group = [row for row in rows if row["policy"] == policy]
        t = [int(row["sample"]) * 0.005 for row in group]
        for axis, key, scale in ((0, "valid", 1), (1, "previous_rho", 1),
                                 (2, "governor_position_m", 1000),
                                 (3, "governor_previous_command_m", 1000),
                                 (4, "governed_mm", 1)):
            data = [float(row[key]) * scale if key != "governed_mm" or row["has_output"] == "1"
                    else float("nan") for row in group]
            axes[axis].plot(t, data, label=label)
    for axis, label in zip(axes, ("PLL valid", "regulator rho state", "governor position [mm]",
                                   "previous command [mm]", "governed request [mm]")):
        axis.set_ylabel(label)
        axis.grid(True, alpha=0.3)
        axis.legend(fontsize=8, loc="best")
    axes[0].set_title(f"Offline {args.scenario} fault at 2 s: no physical fault policy selected")
    axes[-1].set_xlabel("time [s]")
    with args.output.open("xb") as stream:
        fig.savefig(stream, format="png", dpi=130)
    plt.close(fig)


if __name__ == "__main__":
    main()
