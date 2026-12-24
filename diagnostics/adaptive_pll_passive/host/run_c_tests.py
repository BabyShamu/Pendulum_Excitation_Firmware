#!/usr/bin/env python3
"""Compile and run portable C components using the existing native compiler."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PROJECT = ROOT / "diagnostics" / "adaptive_pll_passive"
DEFAULT_COMPILER = Path(
    r"C:\ProgramData\MATLAB\SupportPackages\R2026b"
    r"\3P.instrset\mingw_w64.instrset\bin\gcc.exe"
)
SOURCES = [
    PROJECT / "host" / "test_components.c",
    PROJECT / "src" / "diag_protocol.c",
    PROJECT / "src" / "diag_sensor.c",
    PROJECT / "src" / "diag_scheduler.c",
    PROJECT / "src" / "diag_timebase.c",
    PROJECT / "src" / "diag_tx_stats.c",
    PROJECT / "src" / "diag_tx_queue.c",
    PROJECT / "src" / "diag_stats.c",
    PROJECT / "src" / "diag_pll_integration.c",
    ROOT / "lib" / "adaptive_pll" / "src" / "adaptive_pll.c",
]


def main() -> int:
    compiler = Path(os.environ.get("CC", str(DEFAULT_COMPILER)))
    if not compiler.is_file():
        raise SystemExit(f"existing C compiler not found: {compiler}")
    child_env = os.environ.copy()
    child_env["PATH"] = str(compiler.parent) + os.pathsep + child_env.get("PATH", "")
    with tempfile.TemporaryDirectory(prefix="adaptive-pll-c-tests-") as temp:
        executable = Path(temp) / "test_components.exe"
        command = [
            str(compiler),
            "-std=c11",
            "-O0",
            "-fno-fast-math",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-pedantic",
            "-DPLL_SINGLE_PRECISION=1",
            f"-I{PROJECT / 'include'}",
            f"-I{ROOT / 'lib' / 'adaptive_pll' / 'src'}",
            *(str(path) for path in SOURCES),
            "-lm",
            "-o",
            str(executable),
        ]
        result = subprocess.run(command, capture_output=True, text=True,
                                env=child_env)
        if result.stdout:
            print(result.stdout, end="")
        if result.stderr:
            print(result.stderr, end="", file=sys.stderr)
        if result.returncode:
            raise SystemExit(result.returncode)
        result = subprocess.run([str(executable)], capture_output=True, text=True,
                                env=child_env)
        if result.stdout:
            print(result.stdout, end="")
        if result.stderr:
            print(result.stderr, end="", file=sys.stderr)
        if result.returncode:
            raise SystemExit(result.returncode)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
