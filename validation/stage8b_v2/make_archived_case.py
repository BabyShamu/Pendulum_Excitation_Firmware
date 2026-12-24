"""Convert one hash-verified archived Simscape angle trace to replay input."""
import argparse
import csv
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if Path(args.dataset).name != args.dataset:
        raise ValueError("Dataset must be a filename")
    base = ROOT / "validation" / "adaptive_pll"
    provenance = json.loads((base / "provenance.json").read_text(encoding="utf-8"))
    matches = [x for x in provenance["datasets"] if x["file"] == args.dataset]
    if len(matches) != 1:
        raise ValueError("Dataset is not uniquely recorded in provenance")
    source = base / "data" / args.dataset
    actual = hashlib.sha256(source.read_bytes()).hexdigest()
    if actual != matches[0]["sha256"]:
        raise RuntimeError("Archived dataset hash mismatch")
    with source.open(newline="", encoding="utf-8") as src:
        rows = list(csv.DictReader(src))
    if len(rows) != matches[0]["rows"]:
        raise RuntimeError("Archived dataset row count mismatch")
    with args.output.open("x", newline="", encoding="utf-8") as dest:
        writer = csv.writer(dest, lineterminator="\n")
        writer.writerow(["time_s", "theta_rad", "target_deg", "mode", "stroke_mm",
                         "regulator_enabled", "protection_enabled", "reset"])
        for i, row in enumerate(rows):
            if abs(float(row["Time_s"]) - i * 0.005) > 1e-8:
                raise RuntimeError(f"Unexpected archived sample time at {i}")
            writer.writerow([row["Time_s"], row["Theta_rad"], 40, 5, 7.5, 0, 1, int(i == 0)])
    print("ARCHIVED_CASE", args.dataset, len(rows), actual,
          hashlib.sha256(args.output.read_bytes()).hexdigest())


if __name__ == "__main__":
    main()
