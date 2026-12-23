from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOST = ROOT / "host"
DEFAULT_GCC = Path(
    r"C:\ProgramData\MATLAB\SupportPackages\R2026b\3P.instrset"
    r"\mingw_w64.instrset\bin\gcc.exe"
)


def compile_and_run_c_tests() -> None:
    compiler = os.environ.get("CC") or str(DEFAULT_GCC)
    compiler_path = Path(compiler).resolve()
    child_environment = os.environ.copy()
    child_environment["PATH"] = (
        str(compiler_path.parent) + os.pathsep + child_environment.get("PATH", "")
    )
    executable_name = "host_tests.exe" if os.name == "nt" else "host_tests"
    with tempfile.TemporaryDirectory(prefix="as5600_diag_tests_") as temp_dir:
        executable = Path(temp_dir) / executable_name
        command = [
            compiler,
            "-std=c11",
            "-O0",
            "-fno-fast-math",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-pedantic",
            "-I",
            str(ROOT / "include"),
            str(ROOT / "tests" / "host_tests.c"),
            str(ROOT / "src" / "diag_protocol.c"),
            str(ROOT / "src" / "diag_sensor.c"),
            str(ROOT / "src" / "diag_scheduler.c"),
            str(ROOT / "src" / "diag_timebase.c"),
            str(ROOT / "src" / "diag_tx_stats.c"),
            "-o",
            str(executable),
        ]
        subprocess.run(command, check=True, env=child_environment)
        subprocess.run([str(executable)], check=True, env=child_environment)


def run_python_tests() -> unittest.result.TestResult:
    loader = unittest.defaultTestLoader
    suite = loader.discover(str(HOST), pattern="test_*.py")
    runner = unittest.TextTestRunner(verbosity=2)
    return runner.run(suite)


def main() -> int:
    compile_and_run_c_tests()
    result = run_python_tests()
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
