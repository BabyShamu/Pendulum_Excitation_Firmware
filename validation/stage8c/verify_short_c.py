"""Verify a saved 3,000-sample Candidate C report; never opens a port."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

from verify_170_output import FIELDS, decode_double

HERE = Path(__file__).resolve().parent


def verify(text: str, reference: dict, tolerances: dict, build_id: str,
           clock_mhz: int = 170) -> dict:
    if clock_mhz not in (160, 170):
        raise ValueError("Unsupported nominal clock")
    limit = clock_mhz * 5000
    if set(tolerances) != set(FIELDS):
        raise ValueError("Provide exactly the eight numerical tolerances")
    for field in FIELDS:
        value = tolerances[field]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise ValueError(f"Invalid tolerance: {field}")
    rows = [line.strip().split(",") for line in text.splitlines() if line.strip()]
    if not rows or rows[0] != [f"STAGE8C{clock_mhz}", "mixed_softfp", build_id,
                               str(clock_mhz * 1000000), "115200"]:
        raise ValueError("Invalid candidate, build identity, clock or UART header")
    windows, numbers, timings = [], [], {}
    end = []
    for row in rows[1:]:
        if row[0] == "W" and len(row) == 6:
            windows.append(row)
        elif row[0] == "N" and len(row) == 10:
            numbers.append(row)
        elif row[0] == "T" and len(row) == 8:
            key = (int(row[1]), int(row[2]))
            if key in timings:
                raise ValueError("Duplicate timing row")
            timings[key] = row
        elif row[0] == "END" and len(row) == 6:
            end.append(row)
        else:
            raise ValueError(f"Unexpected or malformed row: {row}")
    if (len(windows) != 1 or windows[0][1] != "0" or len(numbers) != 1
            or numbers[0][1] != "0" or len(end) != 1
            or rows[-1] != end[0]
            or set(timings) != {(0, index) for index in range(11)}):
        raise ValueError("Incomplete, duplicate or unexpected workload report")
    ref = reference["milestones"]["3000"]
    counts = ref["counts"]["mixed"]
    failures: list[str] = []
    if list(map(int, windows[0][2:])) != [3000, counts["valid"], counts["limited"], counts["fallback_false"]]:
        failures.append("Host workload/branch counts differ")
    status, samples, stack, checksum, report_cycles = map(int, end[0][1:])
    if status != 0 or samples != 3000:
        failures.append(f"Completion status {status}, samples {samples}")
    if not 0 < stack < 16384:
        failures.append(f"Invalid stack watermark {stack}")
    if not 0 <= checksum <= 0xffffffff or not 0 <= report_cycles <= 0xffffffff:
        failures.append("Invalid checksum or report cycle count")
    timing_results = {}
    invalid_timing = False
    for component in range(11):
        count, minimum, maximum, total, above = map(int, timings[0, component][3:])
        expected = 1000 if component == 10 else 3000
        if (count != expected or not 0 <= minimum <= maximum <= 0xffffffff
                or not minimum * count <= total <= maximum * count
                or not 0 <= above <= count
                or (maximum > limit and above == 0)
                or (maximum <= limit and above != 0)
                or (minimum > limit and above != count)
                or total < (count - above) * minimum + above * max(minimum, limit + 1)
                or total > (count - above) * min(maximum, limit) + above * maximum):
            failures.append(f"Invalid timing aggregate for component {component}")
            invalid_timing = True
        timing_results[str(component)] = {"count": count, "min_cycles": minimum,
                                          "max_cycles": maximum, "sum_cycles": total,
                                          "over_5ms": above}
    differences = {}
    for field, raw in zip(FIELDS, numbers[0][2:]):
        value = decode_double(raw)
        delta = value - ref["final_outputs"]["mixed"][field]
        differences[field] = delta if math.isfinite(delta) else None
        if not math.isfinite(delta) or abs(delta) > tolerances[field]:
            failures.append(f"{field} differs by {delta}")
    return {"candidate": "mixed_softfp", "failures": failures, "differences": differences,
            "stack_watermark_bytes": stack, "timings": timing_results,
            "computation_budget_met": None if invalid_timing else
                all(timing_results[str(i)]["over_5ms"] == 0 for i in (8, 9)),
            "interpretation": "Mixed host milestone comparison; timing threshold uses nominal clock."}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--tolerances", type=Path, required=True)
    parser.add_argument("--reference", type=Path, default=HERE / "duration_probe_results.json")
    parser.add_argument("--manifest", type=Path, default=HERE / "build170_short_c" / "manifest.json")
    parser.add_argument("--clock-mhz", type=int, choices=(160, 170), default=170)
    args = parser.parse_args()
    result = verify(args.report.read_text(encoding="utf-8"),
                    json.loads(args.reference.read_text(encoding="utf-8")),
                    json.loads(args.tolerances.read_text(encoding="utf-8")),
                    json.loads(args.manifest.read_text(encoding="utf-8"))["build_identity"],
                    args.clock_mhz)
    print(json.dumps(result, indent=2, allow_nan=False))
    if result["failures"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
