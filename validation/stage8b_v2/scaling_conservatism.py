"""Compare existing float scaling to recorded original and narrowed chart bounds."""
from __future__ import annotations

import argparse
import csv
import ctypes
import hashlib
import json
import math
import sys
from pathlib import Path

from run_reference_pipeline import ROOT, source_inventory

sys.path.insert(0, str(ROOT / "validation" / "excitation_scaling"))
import test_scaling as stage4  # noqa: E402

FIXTURE = ROOT / "validation" / "excitation_scaling" / "matlab_reference.csv"
EXPECTED = "c1e8c0e75a354187e1a7690f1d5d048eaabec1c385d2322035898cf2c82d8ed9"
HARMONICS = (1, 3, 5, 7, 9)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    if args.output_dir.exists():
        raise RuntimeError("Output directory already exists")
    before = source_inventory()
    if hashlib.sha256(FIXTURE.read_bytes()).hexdigest() != EXPECTED:
        raise RuntimeError("Stage 4 fixture hash mismatch")
    args.output_dir.mkdir()
    comparison = args.output_dir / "scaling_residuals.csv"
    fields = ["origin", "source_row", "status", "original_gate", "candidate_gain",
              "original_gain", "narrowed_gain", "candidate_branch", "narrowed_branch"]
    fields += [f"{domain}_residual_{i}" for domain in ("original", "narrowed") for i in range(1, 5)]
    stats = {domain: [{"positive_count": 0, "positive_above_1e-15": 0,
                       "maximum": 0.0, "origin": None, "source_row": None}
                      for _ in range(4)] for domain in ("original", "narrowed")}
    counts = {"rows": 0, "candidate_accepted": 0, "original_gate_mismatches": 0,
              "narrowed_branch_mismatches": 0, "positive_gain_original": 0,
              "positive_gain_narrowed": 0}
    stage4.ScalingTests.setUpClass()
    try:
        obj = stage4.ScalingTests()
        with FIXTURE.open(newline="", encoding="utf-8") as src, \
                comparison.open("x", newline="", encoding="utf-8") as dst:
            writer = csv.DictWriter(dst, fieldnames=fields, lineterminator="\n")
            writer.writeheader()
            for row in csv.DictReader(src):
                counts["rows"] += 1
                mode = int(row["mode"])
                stroke = float(row["stroke_mm"])
                frequency = float(row["frequency_rad_s"])
                valid = bool(int(row["valid"]))
                coefficients = [float(row[f"c{n}"]) for n in HARMONICS]
                available = True
                if int(row["origin"]) in (-1, 0):
                    scheduled = stage4.SchedulerOutput()
                    sched_status = obj.schedule(float(row["amplitude_rad"]), True, stroke,
                                                mode, ctypes.byref(scheduled))
                    available = sched_status in (0, 1)
                    coefficients = list(scheduled.coefficients_mm)
                coeff = (ctypes.c_float * 5)(*coefficients)
                item = stage4.make_case(coefficients_mm=coeff, frequency_rad_s=frequency,
                                        stroke_mm=stroke, mode=mode, pll_valid=valid,
                                        coefficients_available=available,
                                        actuator_tau_s=float(row["tauA_s"]),
                                        regularizer_tau_s=float(row["tauR_s"]))
                obj.apply_compensation(item)
                status, result = obj.evaluate(item)
                if status not in (0, 1, 2, 3, 4):
                    raise RuntimeError(f"Unexpected scaling status {status} in {row['source_row']}")
                original_valid = (valid and math.isfinite(frequency) and 2 <= frequency <= 12
                                  and mode in (3, 5) and math.isfinite(stroke)
                                  and 1e-6 < stroke <= 30)
                counts["original_gate_mismatches"] += int(original_valid != (status == 0))
                entry = {key: row[key] for key in ("origin", "source_row")}
                entry.update(status=status, original_gate=int(original_valid),
                             candidate_gain=result.gain, original_gain=row["gain"],
                             narrowed_gain=row["qgain"], candidate_branch="", narrowed_branch="")
                if status == 0:
                    counts["candidate_accepted"] += 1
                    if original_valid:
                        counts["positive_gain_original"] += int(result.gain > float(row["gain"]))
                    counts["positive_gain_narrowed"] += int(result.gain > float(row["qgain"]))
                    qbounds = [float(row[f"qb{i}"]) for i in range(1, 5)]
                    qlimits = [float(row[f"qlim{i}"]) for i in range(1, 5)]
                    cb = stage4.branch(list(result.bounds), list(result.limits), item.margin, True)
                    qb = stage4.branch(qbounds, qlimits, stage4.f32(stage4.NOMINAL_MARGIN), False)
                    entry.update(candidate_branch=cb, narrowed_branch=qb)
                    counts["narrowed_branch_mismatches"] += int(cb != qb)
                    for domain, prefix, margin, enabled in (
                        ("original", "", stage4.NOMINAL_MARGIN, original_valid),
                        ("narrowed", "q", stage4.f32(stage4.NOMINAL_MARGIN), True),
                    ):
                        if not enabled:
                            continue
                        for k in range(1, 5):
                            bound = float(row[f"{prefix}b{k}"])
                            limit = float(row[f"{prefix}lim{k}"])
                            if bound <= 0:
                                continue
                            residual = result.gain * bound - margin * limit
                            entry[f"{domain}_residual_{k}"] = format(residual, ".17g")
                            stat = stats[domain][k - 1]
                            stat["positive_count"] += int(residual > 0)
                            stat["positive_above_1e-15"] += int(residual > 1e-15)
                            if residual > stat["maximum"]:
                                stat.update(maximum=residual, origin=int(row["origin"]),
                                            source_row=int(row["source_row"]))
                writer.writerow(entry)
    finally:
        stage4.ScalingTests.tearDownClass()
        if source_inventory() != before or hashlib.sha256(FIXTURE.read_bytes()).hexdigest() != EXPECTED:
            raise RuntimeError("Source or input changed during assessment; stop")
    result = {"counts": counts, "residuals_by_constraint": stats,
              "fixture_sha256": EXPECTED, "source_sha256": before,
              "output_sha256": hashlib.sha256(comparison.read_bytes()).hexdigest(),
              "note": "Positive residual means candidate gain times the recorded chart bound exceeds its margin times recorded limit; it does not prove a physical limit was exceeded."}
    with (args.output_dir / "metrics.json").open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
