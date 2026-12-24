"""Check recorded governor predictions against chart thresholds, not hardware."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path

from plot_replay import load
from run_reference_pipeline import source_inventory


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--high", type=Path, required=True)
    parser.add_argument("--mixed", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    if args.output_dir.exists():
        raise RuntimeError("Output directory already exists")
    before = source_inventory()
    inputs = (args.reference, args.high, args.mixed)
    hashes = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in inputs}
    series = {name: load(path) for name, path in zip(("reference", "high", "mixed"), inputs)}
    if not series["reference"] or len({len(v) for v in series.values()}) != 1:
        raise RuntimeError("Missing or unequal replay lengths")
    radius = 6.366197723675814 / 1000
    thresholds = {"stroke_mm": 7.5 - 1e-6,
                  "speed_rad_s": 20 - 1e-8 / radius,
                  "accel_m_s2": 314.15926535897927 * radius - 1e-7,
                  "command_mm": 7.5 - 1e-6}
    cols = {"stroke_mm": "peak_stroke_mm", "speed_rad_s": "peak_speed_rad_s",
            "accel_m_s2": "peak_acceleration_m_s2", "command_mm": "governed_mm"}
    summary = {name: {key: {"positive": 0, "max_residual": None, "sample": None}
                      for key in thresholds} for name in series}
    summary.update({name + "_fallback_false": 0 for name in series})
    args.output_dir.mkdir()
    out = args.output_dir / "residuals.csv"
    fields = ["sample", "time_s", "path", *thresholds]
    with out.open("x", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for i, aligned in enumerate(zip(*series.values())):
            if len({float(row["time_s"]) for row in aligned}) != 1:
                raise RuntimeError(f"Time mismatch at sample {i}")
            for name, row in zip(series, aligned):
                if int(row["mode"]) == 0:
                    continue
                if float(row["stroke_mm"]) != 7.5:
                    raise RuntimeError("This assessment assumes the recorded 7.5 mm configuration")
                summary[name + "_fallback_false"] += int(float(row["fallback_feasible"]) != 1)
                result = {"sample": i, "time_s": row["time_s"], "path": name}
                for key, threshold in thresholds.items():
                    value = float(row[cols[key]])
                    residual = (abs(value) if key == "command_mm" else value) - threshold
                    result[key] = format(residual, ".17g")
                    stat = summary[name][key]
                    stat["positive"] += int(residual > 0)
                    if stat["max_residual"] is None or residual > stat["max_residual"]:
                        stat.update(max_residual=residual, sample=i)
                writer.writerow(result)
    if source_inventory() != before or any(
        hashlib.sha256(path.read_bytes()).hexdigest() != hashes[str(path)] for path in inputs
    ):
        raise RuntimeError("Source or input changed during governor assessment; stop")
    result = {"samples_per_path": len(series["reference"]), "thresholds": thresholds,
              "results": summary, "input_sha256": hashes, "source_sha256": before,
              "output_sha256": hashlib.sha256(out.read_bytes()).hexdigest(),
              "note": "Residuals use the already calculated candidate peaks and the chart's guarded nominal limits; this is not an independent continuous-time bound proof or a physical measurement."}
    with (args.output_dir / "metrics.json").open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")
    print(json.dumps(result["results"], indent=2))


if __name__ == "__main__":
    main()
