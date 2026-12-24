"""Create a reproducible offline lifecycle probe; no physical input is used."""
import argparse
import csv
import hashlib
import math
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    path = parser.parse_args().output.resolve()
    with path.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["time_s", "theta_rad", "target_deg", "mode", "stroke_mm",
                         "regulator_enabled", "protection_enabled", "reset"])
        for i in range(1000):
            theta = 0.2 * math.cos(5.2 * i * 0.005) if i < 400 or i >= 700 else 0.0
            target = 40 if i < 250 else 41 if i < 500 else 25
            mode = 0 if 600 <= i < 620 else 3 if i >= 800 else 5
            writer.writerow([format(i * 0.005, ".17g"), format(theta, ".17g"),
                             target, mode, 7.5, 1, 1, int(i in (0, 700))])
    print("SYNTHETIC_CASE_SHA256", hashlib.sha256(path.read_bytes()).hexdigest())


if __name__ == "__main__":
    main()
