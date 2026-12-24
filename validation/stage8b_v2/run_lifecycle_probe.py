"""Build and run disconnected adapter/pipeline lifecycle counterfactuals."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path

import evaluate
import experimental_precision
from run_reference_pipeline import ROOT, source_inventory


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    output = parser.parse_args().output_dir.resolve()
    if output.exists():
        raise RuntimeError("Output directory already exists")
    before = source_inventory()
    output.mkdir()
    results = {}
    with tempfile.TemporaryDirectory(prefix="stage8b-lifecycle-") as directory:
        temp = Path(directory)
        for high, name in ((True, "high"), (False, "mixed")):
            generated = temp / name
            generated.mkdir()
            if high:
                experimental_precision.generate(generated)
            folders = [ROOT / "lib" / module / "src" for module in evaluate.MODULES]
            sources = [(generated if high and folder.parent.name in experimental_precision.INPUTS
                        else folder) / f"{folder.parent.name}.c" for folder in folders]
            exe = temp / f"{name}.exe"
            command = [str(evaluate.CC), "-std=c11", "-O2", "-fno-fast-math",
                       "-ffp-contract=off", "-Wall", "-Wextra", "-Werror", "-pedantic",
                       f"-DPLL_SINGLE_PRECISION={int(not high)}",
                       f"-DOFFLINE_HIGH_PRECISION={int(high)}", "-I", str(evaluate.HERE)]
            if high:
                command.extend(["-I", str(generated)])
            for folder in folders:
                command.extend(["-I", str(folder)])
            command.extend([str(evaluate.HERE / "lifecycle_probe.c"),
                            str(evaluate.HERE / "offline_pipeline.c"),
                            *(str(source) for source in sources), "-o", str(exe), "-lm"])
            env = os.environ.copy()
            env["PATH"] = str(evaluate.CC.parent) + os.pathsep + env.get("PATH", "")
            print("BUILD", json.dumps(command), flush=True)
            subprocess.run(command, env=env, check=True)
            csv_path = output / f"{name}.csv"
            with csv_path.open("xb") as stream:
                subprocess.run([str(exe)], env=env, stdout=stream, check=True)
            with csv_path.open(newline="", encoding="ascii") as stream:
                rows = list(csv.DictReader(stream))
            if len(rows) != 13 * 3 * 261:
                raise RuntimeError("Lifecycle row count mismatch")
            grouped = {}
            for row in rows:
                grouped.setdefault((row["scenario"], int(row["policy"])), []).append(row)
            if len(grouped) != 39:
                raise RuntimeError("Lifecycle scenario count mismatch")
            scenarios = sorted({row["scenario"] for row in rows})
            first = {}
            for scenario in scenarios:
                zero, freeze, reset = (grouped[(scenario, p)] for p in range(3))
                for label, other in (("freeze", freeze), ("reset", reset)):
                    for field in ("previous_rho", "governor_position_m",
                                  "governor_previous_command_m", "governed_mm"):
                        first[f"{scenario}:{label}:{field}"] = next(
                            (int(a["sample"]) for a, b in zip(zero, other)
                             if (field != "governed_mm" or
                                 (a["has_output"] == "1" and b["has_output"] == "1"))
                             and float(a[field]) != float(b[field])), None)
            reacquisition = {
                scenario: next((int(row["sample"]) for row in grouped[(scenario, 0)]
                                if row["valid"] == "1"), None)
                for scenario in scenarios
            }
            if any(sample is None for sample in reacquisition.values()):
                raise RuntimeError("PLL failed to reacquire")
            results[name] = {"samples": len(rows), "scenarios": scenarios,
                             "reacquisition_samples": reacquisition,
                             "first_exact_differences": first,
                             "sha256": hashlib.sha256(csv_path.read_bytes()).hexdigest(),
                             "build_command": command}
    if source_inventory() != before:
        raise RuntimeError("Source changed during lifecycle probe; stop")
    manifest = {"source_sha256": before, "results": results,
                "policies": {"0": "advance regulator as invalid and governor with zero",
                             "1": "freeze regulator and governor for fault sample",
                             "2": "reset regulator and governor for fault sample"},
                "note": "All policies freeze protection on the fault sample as an explicit test assumption, not a physical fault policy. No output is claimed for frozen/reset fault samples."}
    with (output / "metrics.json").open("x", encoding="utf-8") as stream:
        json.dump(manifest, stream, indent=2)
        stream.write("\n")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
