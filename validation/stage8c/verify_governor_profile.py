"""Verify a saved governor-profile report without opening a serial port."""
import argparse
import json
from pathlib import Path

from verify_short_c import verify

HERE = Path(__file__).resolve().parent
BUILD_ID = "governor_profile_160_v1"


def verify_profile(text: str, reference: dict, tolerances: dict) -> dict:
    benchmark_rows = []
    profile_rows = {}
    seen_header = False
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("INIT,") and not seen_header:
            continue
        if line.startswith("STAGE8C160,"):
            seen_header = True
        if line.startswith("P,"):
            fields = line.split(",")
            if len(fields) != 14:
                raise ValueError("Malformed governor profile row")
            category = int(fields[1])
            if category not in (0, 1, 2) or category in profile_rows:
                raise ValueError("Duplicate or unknown governor profile category")
            values = [int(value) for value in fields[2:]]
            if any(value < 0 for value in values):
                raise ValueError("Negative governor profile value")
            profile_rows[category] = values
        else:
            benchmark_rows.append(line)
    if set(profile_rows) != {0, 1, 2}:
        raise ValueError("Missing governor profile categories")
    result = verify("\n".join(benchmark_rows), reference, tolerances, BUILD_ID, 160)
    failures = result["failures"]
    unlim, limited, errors = profile_rows[0], profile_rows[1], profile_rows[2]
    if [unlim[0], limited[0], errors[0]] != [5080, 920, 0]:
        failures.append("Governor category counts differ from the paired host workload")
    if unlim[1] != 2 * unlim[0] or limited[1] != 31 * limited[0]:
        failures.append("Unexpected feasibility evaluation counts")
    for category, row in profile_rows.items():
        (calls, held, root_calls, iterations, exp_calls, log_calls, cycles,
         maximum, held_cycles, root_cycles, exp_cycles, log_cycles) = row
        if (held > 31 * calls or root_calls > 3 * held or iterations > 104 * root_calls
                or maximum > cycles or held_cycles > cycles or root_cycles > held_cycles
                or exp_cycles > cycles or log_cycles > cycles
                or (calls == 0 and any(row[1:]))):
            failures.append(f"Invalid governor profile aggregate {category}")
    result["profile_categories"] = profile_rows
    result["interpretation"] = (
        "Instrumented paired executions; counter and timing overhead changes timings. "
        "Not a production measurement or numerical-conservatism proof."
    )
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    result = verify_profile(
        args.report.read_text(encoding="utf-8"),
        json.loads((HERE / "duration_probe_results.json").read_text(encoding="utf-8")),
        json.loads((HERE / "proposed_short_c_tolerances.json").read_text(encoding="utf-8")),
    )
    print(json.dumps(result, indent=2, allow_nan=False))
    if result["failures"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
