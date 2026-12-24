import hashlib
import json
import struct
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import pytest

import build160_short_c as builder
import test_short_c as old_test
import verify_short_c as verifier

HERE = Path(__file__).resolve().parent
BUILD = HERE / "build160_short_c"
MANIFEST = json.loads((BUILD / "manifest.json").read_text(encoding="utf-8"))


def report():
    old_id = old_test.MANIFEST["build_identity"]
    return old_test.report().replace(
        f"STAGE8C170,mixed_softfp,{old_id},170000000,115200",
        f"STAGE8C160,mixed_softfp,{MANIFEST['build_identity']},160000000,115200",
    )


def test_linked_source_clock_changes_and_preserved_fault_vectors():
    old = (builder.OLD / "benchmark_short.c").read_text(encoding="utf-8")
    for before, after in builder.CHANGES:
        assert old.count(before) == 1
        old = old.replace(before, after)
    assert (BUILD / "benchmark_short.c").read_text(encoding="utf-8") == old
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
    disassembly = (BUILD / "disassembly.txt").read_text(encoding="utf-8")
    assert "vmul.f32" in disassembly and "vadd.f32" in disassembly


def test_characterized_frequency_envelope_and_rollover_margin():
    hsi_min = Decimal("15.88") * Decimal("0.979")
    hsi_max = Decimal("16.08") * Decimal("1.0155")
    assert hsi_min * 10 > 0
    assert hsi_max * 10 < 170
    assert Decimal("2.66") <= hsi_min / 4 < hsi_max / 4 <= 8
    assert Decimal("96") <= hsi_min * 20 < hsi_max * 20 <= 344
    assert 25000000 * 160 < 2**32


def test_short_report_uses_160mhz_and_nominal_deadline():
    result = verifier.verify(report(), old_test.REFERENCE, old_test.TOLERANCES,
                             MANIFEST["build_identity"], 160)
    assert not result["failures"] and result["computation_budget_met"] is True
    above = report().replace("T,0,9,3000,100,100,300000,0",
                             "T,0,9,3000,100,800001,1099901,1")
    result = verifier.verify(above, old_test.REFERENCE, old_test.TOLERANCES,
                             MANIFEST["build_identity"], 160)
    assert not result["failures"] and result["computation_budget_met"] is False
    with pytest.raises(ValueError):
        verifier.verify(report(), old_test.REFERENCE, old_test.TOLERANCES,
                        MANIFEST["build_identity"], 170)


def test_offline_verifier_cli_accepts_the_160mhz_manifest(tmp_path):
    log = tmp_path / "report.txt"
    log.write_text(report(), encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(HERE / "verify_short_c.py"), "--report", str(log),
         "--manifest", str(BUILD / "manifest.json"), "--clock-mhz", "160",
         "--tolerances", str(HERE / "proposed_short_c_tolerances.json")],
        capture_output=True, text=True, check=True,
    )
    parsed = json.loads(result.stdout)
    assert not parsed["failures"] and parsed["computation_budget_met"] is True
