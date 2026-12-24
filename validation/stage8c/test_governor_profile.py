from __future__ import annotations

import csv
import ctypes
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
PROJECT = ROOT / "diagnostics" / "adaptive_fourier_benchmark" / "pio_160_profile"
GENERATED = PROJECT / ".pio" / "build" / "governor_profile_160_softfp" / "profile_generated"
GOVERNOR = ROOT / "lib" / "predictive_governor" / "src"
sys.path.insert(0, str(ROOT / "validation" / "predictive_governor"))
from test_predictive_governor import DEFAULT_COMPILER, types  # noqa: E402


class Totals(ctypes.Structure):
    _fields_ = [(name, ctypes.c_uint64) for name in (
        "calls", "held", "root_calls", "root_iterations", "exp_calls", "log_calls",
        "governor_cycles", "held_cycles", "root_cycles", "exp_cycles", "log_cycles",
    )] + [("max_governor_cycles", ctypes.c_uint32)]


def test_profiled_governor_preserves_fixture_results_and_counts():
    compiler = Path(os.environ.get("CC", str(DEFAULT_COMPILER)))
    env = os.environ.copy()
    env["PATH"] = str(compiler.parent) + os.pathsep + env.get("PATH", "")
    state_type, input_type, output_type = types(ctypes.c_double)
    with tempfile.TemporaryDirectory(prefix="stage8c-profile-") as directory:
        libraries = []
        try:
            for name, sources in (
                ("original", [GOVERNOR / "predictive_governor.c"]),
                ("profile", [GENERATED / "governor_generated.c",
                             HERE / "profile_test_support" / "fake_dwt.c"]),
            ):
                path = Path(directory) / (name + ".dll")
                subprocess.run([
                    str(compiler), "-std=c11", "-Os", "-fno-fast-math", "-ffp-contract=off",
                    "-Wall", "-Wextra", "-Werror", "-shared",
                    "-I" + str(HERE / "profile_test_support"), "-I" + str(PROJECT),
                    "-I" + str(PROJECT / "include"), "-I" + str(GOVERNOR),
                    *(str(source) for source in sources), "-o", str(path), "-lm",
                ], check=True, env=env)
                lib = ctypes.CDLL(str(path))
                lib.predictive_governor_step.argtypes = [ctypes.POINTER(state_type),
                                                          ctypes.POINTER(input_type),
                                                          ctypes.POINTER(output_type)]
                lib.predictive_governor_step.restype = ctypes.c_int
                libraries.append(lib)
            states = [state_type(), state_type()]
            sequence = None
            rows = 0
            with (ROOT / "validation" / "predictive_governor" / "matlab_reference.csv").open(
                encoding="utf-8", newline=""
            ) as file:
                for row in csv.DictReader(file):
                    if row["sequence"] != sequence:
                        states = [state_type(), state_type()]
                        sequence = row["sequence"]
                    item = input_type(*(float(row[name]) for name in (
                        "raw", "stroke", "radius", "speed_limit", "accel_limit",
                        "tau_a", "tau_r", "sample_time", "ramp_time", "margin",
                    )), int(float(row["mode"])), True)
                    outputs = [output_type(), output_type()]
                    statuses = [lib.predictive_governor_step(ctypes.byref(state), ctypes.byref(item),
                                                             ctypes.byref(out))
                                for lib, state, out in zip(libraries, states, outputs)]
                    assert statuses[0] == statuses[1], (sequence, row["step"])
                    assert bytes(states[0]) == bytes(states[1]), (sequence, row["step"])
                    assert bytes(outputs[0]) == bytes(outputs[1]), (sequence, row["step"])
                    rows += 1
            totals = (Totals * 3).in_dll(libraries[1], "governor_profile_totals")
            assert rows == 2440
            assert sum(item.calls for item in totals) == rows
            assert totals[1].calls > 0
            assert totals[1].held == 31 * totals[1].calls
            assert sum(item.root_iterations for item in totals) > 0
            assert sum(item.exp_calls for item in totals) > 0
        finally:
            if os.name == "nt":
                import _ctypes
                for lib in libraries:
                    _ctypes.FreeLibrary(lib._handle)
