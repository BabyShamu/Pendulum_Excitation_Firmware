"""Convert the verified stationary passive capture to nominal-grid replay input."""
import argparse
import csv
import hashlib
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STEM = "stationary_D1EJDQO6OYXLII33_trial02"
HASHES = {
    f"{STEM}.bin": "ccd4f2c67cb5ceb300d69fb23158922cbf86c1d6fb3bea73ff9d7547a23d5100",
    f"{STEM}.bin.capture.json": "1196935d5fb74bfc21a96789e3c5fc4ae33dccf9a4505a543a061efcd76a21b5",
    f"{STEM}.csv": "1178f50d2e1af61728ba44879498700d84a43795ff1aa28ec1adf89f7a1ec1b1",
    f"{STEM}.report.json": "cde63eee00057babfe511b9d2ea3a954a85c18b60d75efcb7507ff9b53bcc44d",
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    output = parser.parse_args().output.resolve()
    captures = ROOT / "captures"
    for name, expected in HASHES.items():
        if hashlib.sha256((captures / name).read_bytes()).hexdigest() != expected:
            raise RuntimeError(f"Passive artifact hash mismatch: {name}")
    with (captures / f"{STEM}.csv").open(encoding="utf-8-sig", newline="") as stream:
        rows = [r for r in csv.DictReader(stream) if r["capture_phase"] == "measurement"]
    if not rows:
        raise RuntimeError("No passive measurement samples")
    first_schedule = int(rows[0]["schedule_index"])
    first_time = int(rows[0]["scheduled_time_us_unwrapped"])
    with output.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["time_s", "theta_rad", "target_deg", "mode", "stroke_mm",
                         "regulator_enabled", "protection_enabled", "reset"])
        for i, row in enumerate(rows):
            if (int(row["schedule_index"]) != first_schedule + i or
                    int(row["scheduled_time_us_unwrapped"]) != first_time + i * 5000 or
                    row["measurement_valid"] != "True" or row["zero_valid"] != "True"):
                raise RuntimeError(f"Discontinuous or invalid passive sample: {i}")
            angle = math.radians(float(row["angle_deg"]))
            if not math.isfinite(angle):
                raise RuntimeError(f"Nonfinite passive angle: {i}")
            writer.writerow([format(i * 0.005, ".17g"), format(angle, ".17g"),
                             40, 5, 7.5, 0, 1, int(i == 0)])
    print("PASSIVE_CASE", len(rows), hashlib.sha256(output.read_bytes()).hexdigest())


if __name__ == "__main__":
    main()
