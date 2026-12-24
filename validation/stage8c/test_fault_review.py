"""Static checks of the linked, non-actuating fault-reporting images."""
import hashlib
import json
import re
import struct
from pathlib import Path

import pytest

BUILD = Path(__file__).parent / "build170_fault_review"
MANIFEST = json.loads((BUILD / "manifest.json").read_text(encoding="utf-8"))
HANDLERS = ("HardFault_Handler", "MemManage_Handler", "BusFault_Handler", "UsageFault_Handler")


@pytest.mark.parametrize("candidate", ["high_soft", "mixed_soft", "mixed_softfp"])
def test_linked_fault_vectors_and_reserved_stack(candidate):
    folder = BUILD / candidate
    data = (folder / "benchmark.bin").read_bytes()
    vectors = struct.unpack_from("<7I", data)
    symbols = {}
    for line in (folder / "symbols.txt").read_text(encoding="utf-8").splitlines():
        fields = line.split()
        if len(fields) == 4:
            symbols[fields[3]] = (int(fields[0], 16), int(fields[1], 16), fields[2])
    assert vectors[0] == 0x20020000
    stack_address, stack_size, _ = symbols["fault_stack"]
    assert stack_size == 1024 and stack_address % 8 == 0
    disassembly = (folder / "disassembly.txt").read_text(encoding="utf-8")
    for index, handler in enumerate(HANDLERS, start=1):
        address, _, kind = symbols[handler]
        assert kind == "T"
        assert vectors[index + 2] == address | 1
        section = disassembly.split(f"<{handler}>:", 1)[1].split("\n\n", 1)[0]
        assert re.search(r"\bmsr\s+MSP, r0", section)
        assert re.search(rf"\bmovs\s+r0, #{index}\b", section)
        assert "<fault_report>" in section
        assert f".word\t0x{stack_address + stack_size:08x}" in section
    for name in ("benchmark_fault_code", "benchmark_fault_cfsr", "benchmark_fault_hfsr"):
        assert symbols[name][2] == "B"
    for name in ("benchmark.elf", "benchmark.bin", "disassembly.txt", "symbols.txt"):
        path = folder / name
        expected = MANIFEST["artifacts"][f"{candidate}\\{name}"]
        assert path.stat().st_size == expected["bytes"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == expected["sha256"]
