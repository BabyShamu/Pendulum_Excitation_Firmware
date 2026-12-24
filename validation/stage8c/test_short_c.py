import hashlib
import json
import struct
from pathlib import Path

import pytest

import build_fault_review as previous
import verify_short_c as verifier

HERE = Path(__file__).resolve().parent
BUILD = HERE / "build170_short_c"
REFERENCE = json.loads((HERE / "duration_probe_results.json").read_text(encoding="utf-8"))
TOLERANCES = json.loads((HERE / "proposed_short_c_tolerances.json").read_text(encoding="utf-8"))
MANIFEST = json.loads((BUILD / "manifest.json").read_text(encoding="utf-8"))


def report():
    milestone = REFERENCE["milestones"]["3000"]
    counts = milestone["counts"]["mixed"]
    result = [f"STAGE8C170,mixed_softfp,{MANIFEST['build_identity']},170000000,115200",
              f"W,0,3000,{counts['valid']},{counts['limited']},{counts['fallback_false']}"]
    for component in range(11):
        count = 1000 if component == 10 else 3000
        result.append(f"T,0,{component},{count},100,100,{count * 100},0")
    values = milestone["final_outputs"]["mixed"]
    result.append("N,0," + ",".join(struct.pack(">d", values[x]).hex() for x in verifier.FIELDS))
    result.append("END,0,3000,3000,123,150")
    return "\n".join(result)


def test_short_image_is_guarded_single_loop_change_with_fault_vectors():
    old = previous.previous.SOURCE.read_text(encoding="utf-8")
    short = (BUILD / "benchmark_short.c").read_text(encoding="utf-8")
    assert old.count("n < 12000U && !failure_code") == 1
    assert short == old.replace("n < 12000U && !failure_code", "n < 3000U && !failure_code")
    for name in ("benchmark.bin", "benchmark.elf", "benchmark_short.c"):
        data = (BUILD / name).read_bytes()
        assert hashlib.sha256(data).hexdigest() == MANIFEST["artifacts"][name]["sha256"]
    vectors = struct.unpack_from("<7I", (BUILD / "benchmark.bin").read_bytes())
    symbols = {}
    for line in (BUILD / "symbols.txt").read_text(encoding="utf-8").splitlines():
        fields = line.split()
        if len(fields) == 4:
            symbols[fields[3]] = (int(fields[0], 16), fields[2])
    assert vectors[0] == 0x20020000
    for index, name in enumerate(("HardFault_Handler", "MemManage_Handler", "BusFault_Handler",
                                  "UsageFault_Handler"), 3):
        assert symbols[name][1] == "T"
        assert vectors[index] == symbols[name][0] | 1


def test_exact_report_and_deadline_exceedance_are_distinct():
    result = verifier.verify(report(), REFERENCE, TOLERANCES, MANIFEST["build_identity"])
    assert not result["failures"] and result["computation_budget_met"] is True
    text = report().replace("T,0,9,3000,100,100,300000,0",
                            "T,0,9,3000,100,850001,1149901,1")
    result = verifier.verify(text, REFERENCE, TOLERANCES, MANIFEST["build_identity"])
    assert not result["failures"] and result["computation_budget_met"] is False


@pytest.mark.parametrize("old,new", [
    ("END,0,3000", "END,24,3000"),
    ("W,0,3000,2818,460,0", "W,0,3000,2817,460,0"),
    ("T,0,9,3000,100,100,300000,0", "T,0,9,3000,-100,100,300000,0"),
    ("T,0,9,3000,100,100,300000,0", "T,0,9,3000,100,100,300000,1"),
])
def test_failed_status_count_and_invalid_timing_are_rejected(old, new):
    result = verifier.verify(report().replace(old, new), REFERENCE, TOLERANCES, MANIFEST["build_identity"])
    assert result["failures"]


def test_missing_row_and_numerical_mismatch_are_rejected():
    text = report()
    with pytest.raises(ValueError):
        verifier.verify(text.replace("W,0,", "X,0,", 1), REFERENCE, TOLERANCES, MANIFEST["build_identity"])
    current = REFERENCE["milestones"]["3000"]["final_outputs"]["mixed"]["phase"]
    modified = text.replace(struct.pack(">d", current).hex(), struct.pack(">d", current + 1).hex())
    assert verifier.verify(modified, REFERENCE, TOLERANCES, MANIFEST["build_identity"])["failures"]
