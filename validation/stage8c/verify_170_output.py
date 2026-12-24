"""Compare a saved diagnostic report with host milestones; never opens a port."""
from __future__ import annotations

import argparse
import json
import math
import struct
from pathlib import Path

FIELDS = ("phase", "frequency", "amplitude", "scaling", "rho", "raw", "command", "lambda_")
MILESTONES = (3000, 6000, 12000)
CANDIDATES = {"high_soft": "high", "mixed_soft": "mixed", "mixed_softfp": "mixed"}


def decode_double(text: str) -> float:
    if len(text) != 16:
        raise ValueError(f"Invalid binary64 field: {text}")
    return struct.unpack(">d", int(text, 16).to_bytes(8, "big"))[0]


def verify(text: str, reference: dict, tolerances: dict, build_id: str) -> dict:
    if set(tolerances) != set(FIELDS):
        raise ValueError("Provide exactly one absolute tolerance for each numerical field")
    for field in FIELDS:
        t = tolerances[field]
        if not isinstance(t, (int, float)) or not math.isfinite(t) or t < 0:
            raise ValueError(f"Invalid tolerance for {field}")
    lines = [line.strip().split(",") for line in text.splitlines() if line.strip()]
    if not lines or len(lines[0]) != 5 or lines[0][0] != "STAGE8C170":
        raise ValueError("Missing or invalid diagnostic header")
    candidate = lines[0][1]
    if candidate not in CANDIDATES or lines[0][2:] != [build_id, "170000000", "115200"]:
        raise ValueError("Unexpected candidate, build identity or clock/baud")
    windows: dict[int, list[str]] = {}
    numbers: dict[int, list[str]] = {}
    timings: dict[tuple[int, int], list[str]] = {}
    end = None
    for row in lines[1:]:
        if row[0] == "W" and len(row) == 6:
            index = int(row[1])
            if index in windows:
                raise ValueError("Duplicate workload row")
            windows[index] = row
        elif row[0] == "N" and len(row) == 10:
            index = int(row[1])
            if index in numbers:
                raise ValueError("Duplicate numerical row")
            numbers[index] = row
        elif row[0] == "T" and len(row) == 8:
            key = (int(row[1]), int(row[2]))
            if key in timings:
                raise ValueError("Duplicate timing row")
            timings[key] = row
        elif row[0] == "END" and len(row) == 6 and end is None:
            end = row
        else:
            raise ValueError(f"Invalid or unexpected report row: {row}")
    if set(windows) != {0, 1, 2} or set(numbers) != {0, 1, 2} or end is None:
        raise ValueError("Incomplete diagnostic report")
    if set(timings) != {(i, j) for i in range(3) for j in range(11)}:
        raise ValueError("Missing or extra component timing rows")
    failures: list[str] = []
    if int(end[1]) != 0 or int(end[2]) != 12000:
        failures.append(f"completion status {end[1]}, samples {end[2]}")
    differences = {}
    path = CANDIDATES[candidate]
    for index, sample_count in enumerate(MILESTONES):
        ref = reference["milestones"][str(sample_count)]
        counts = ref["counts"][path]
        expected_counts = [sample_count, counts["valid"], counts["limited"], counts["fallback_false"]]
        observed_counts = list(map(int, windows[index][2:]))
        if observed_counts != expected_counts:
            failures.append(f"workload {index}: counts {observed_counts} != {expected_counts}")
        for component in range(11):
            row = timings[index, component]
            count, minimum, maximum, total, above = map(int, row[3:])
            expected_calls = 1000 if component == 10 else sample_count
            if (count != expected_calls or minimum > maximum or
                not minimum * count <= total <= maximum * count or above > count):
                failures.append(f"workload {index}: invalid timing row {component}")
        expected = ref["final_outputs"][path]
        values = [decode_double(x) for x in numbers[index][2:]]
        differences[str(sample_count)] = {}
        for field, value in zip(FIELDS, values):
            delta = value - expected[field]
            differences[str(sample_count)][field] = delta if math.isfinite(delta) else None
            if not math.isfinite(delta) or abs(delta) > tolerances[field]:
                failures.append(f"workload {index}: {field} differs by {delta}")
    stack = int(end[3])
    if stack <= 0 or stack >= 16384:
        failures.append(f"invalid or exhausted stack watermark: {stack}")
    return {"candidate": candidate, "failures": failures,
            "differences": differences, "stack_watermark_bytes": stack,
            "interpretation": "Host comparison only; tolerances require independent review."}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--reference", type=Path, default=Path(__file__).with_name("duration_probe_results.json"))
    parser.add_argument("--manifest", type=Path, default=Path(__file__).parent / "build170_verified" / "manifest.json")
    parser.add_argument("--tolerances", type=Path, required=True)
    args = parser.parse_args()
    result = verify(args.report.read_text(encoding="utf-8"),
                    json.loads(args.reference.read_text(encoding="utf-8")),
                    json.loads(args.tolerances.read_text(encoding="utf-8")),
                    json.loads(args.manifest.read_text(encoding="utf-8"))["build_identity"])
    print(json.dumps(result, indent=2, allow_nan=False))
    if result["failures"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
