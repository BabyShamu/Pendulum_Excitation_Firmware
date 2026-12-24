"""Host-only checks of the diagnostic bypass using the unchanged pipeline."""
import contextlib
import ctypes
import math
import os
import struct
import subprocess
import tempfile
from pathlib import Path

from test_optimized_governor_v2_workload import (
    COMPILER, GOVERNORS, MODULES, ROOT, STAGE8B, Input, Output, compile_pipeline,
)
from test_stroke_only_workload import GovernorState, extrema

HERE = Path(__file__).resolve().parent


def build_bypass(directory):
    dll = directory / "v4_bypass.dll"
    env = os.environ.copy()
    env["PATH"] = str(COMPILER.parent) + os.pathsep + env.get("PATH", "")
    command = [str(COMPILER), "-std=c11", "-O2", "-fno-fast-math",
               "-ffp-contract=off", "-DPLL_SINGLE_PRECISION=1",
               "-DOFFLINE_HIGH_PRECISION=0",
               "-Dpredictive_governor_init=v4_diagnostic_bypass_init",
               "-Dpredictive_governor_step=v4_diagnostic_bypass_step",
               "-Wall", "-Wextra", "-Werror", "-pedantic", "-shared",
               "-I", str(STAGE8B), "-I", str(GOVERNORS[0])]
    sources = [STAGE8B / "offline_pipeline.c", HERE / "v4_diagnostic_bypass.c"]
    for module in MODULES:
        folder = ROOT / "lib" / module / "src"
        command.extend(["-I", str(folder)])
        sources.append(folder / f"{module}.c")
    command.extend([*(str(source) for source in sources), "-o", str(dll), "-lm"])
    subprocess.run(command, check=True, env=env)
    library = ctypes.CDLL(str(dll))
    library.offline_state_size.restype = ctypes.c_size_t
    library.offline_reset.argtypes = [ctypes.c_void_p]
    library.offline_step.argtypes = [
        ctypes.c_void_p, ctypes.POINTER(Input), ctypes.POINTER(Output)]
    return library


def test_bypass_workload_and_pll_gating():
    with contextlib.ExitStack() as stack:
        directory = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="v4-diag-")))
        reference = compile_pipeline(directory, "reference", GOVERNORS[0])
        bypass = build_bypass(directory)
        if os.name == "nt":
            import _ctypes
            stack.callback(_ctypes.FreeLibrary, reference._handle)
            stack.callback(_ctypes.FreeLibrary, bypass._handle)
        libraries = (reference, bypass)
        states = [ctypes.create_string_buffer(lib.offline_state_size()) for lib in libraries]
        assert [lib.offline_reset(state) for lib, state in zip(libraries, states)] == [0, 0]
        checksum = valid = invalid_nonzero = 0
        output_hash = 2166136261
        model = GovernorState()
        limit = (0.0075, 0.02 * 6.366197723675814, 2.0)
        maxima = [0.0, 0.0, 0.0]
        violations = [0, 0, 0]
        last = None
        for n in range(3000):
            t = n * 0.005
            item = Input(t, 0.6 * math.cos(5.2 * t),
                         40.0 if n % 2000 < 1000 else 25.0, 7.5,
                         5 if n % 4000 < 2000 else 3,
                         int(n % 1200 >= 600), 1, int(n == 0))
            outputs = [Output(), Output()]
            assert [lib.offline_step(state, ctypes.byref(item), ctypes.byref(out))
                    for lib, state, out in zip(libraries, states, outputs)] == [0, 0]
            original, candidate = outputs
            for name in ("phase", "frequency", "valid", "amplitude", "elapsed",
                         "scaling", "rho", "raw", "ramp", "stop", "dwell"):
                assert getattr(candidate, name) == getattr(original, name), (n, name)
            assert candidate.command == candidate.raw * 1000
            assert math.isnan(candidate.lambda_)
            assert math.isnan(candidate.peak_stroke)
            assert math.isnan(candidate.peak_speed)
            assert math.isnan(candidate.peak_accel)
            assert candidate.fallback == 0
            valid += bool(candidate.valid)
            invalid_nonzero += not candidate.valid and candidate.raw != 0
            checksum = ((checksum * 16777619) ^ candidate.scheduler_status ^ n) & 0xffffffff
            for byte in struct.pack("<d", candidate.command):
                output_hash = ((output_hash ^ byte) * 16777619) & 0xffffffff
            peaks = extrema(model, candidate.raw)
            for i, peak in enumerate(peaks):
                maxima[i] = max(maxima[i], peak)
                violations[i] += peak > limit[i]
            command = candidate.raw
            a, b, dt = 50.0, 10000.0, 0.005
            d = a * a * (model.regularizer - command) / (a - b) ** 2
            A = model.position - command - d
            B = model.velocity + b * d + a * A
            ea, eb = math.exp(-a * dt), math.exp(-b * dt)
            model.position = command + d * eb + (A + B * dt) * ea
            model.velocity = -b * d * eb + (B - a * (A + B * dt)) * ea
            model.regularizer = command + (model.regularizer - command) * eb
            last = candidate
        assert valid == 2818
        assert invalid_nonzero == 0
        assert violations == [0, 0, 438]
        print({"valid": valid, "invalid_pll_nonzero_requests": invalid_nonzero,
               "legacy_scheduler_checksum": checksum,
               "command_fnv1a_le_binary64": output_hash,
               "predicted_held_peak_si": maxima,
               "predicted_held_violation_windows": violations,
               "final": {key: getattr(last, key) for key in
                         ("phase", "frequency", "amplitude", "scaling", "rho", "raw", "command", "stop")}})


def test_stationary_protection():
    with contextlib.ExitStack() as stack:
        directory = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="v4-stationary-")))
        bypass = build_bypass(directory)
        if os.name == "nt":
            import _ctypes
            stack.callback(_ctypes.FreeLibrary, bypass._handle)
        state = ctypes.create_string_buffer(bypass.offline_state_size())
        assert bypass.offline_reset(state) == 0
        first_trip = None
        for n in range(2000):
            item = Input(n * 0.005, 0, 25, 7.5, 3, 0, 1, int(n == 0))
            out = Output()
            assert bypass.offline_step(state, ctypes.byref(item), ctypes.byref(out)) == 0
            if not out.valid:
                assert out.raw == 0
            if out.stop and first_trip is None:
                first_trip = n
        assert first_trip == 200
        print({"stationary_samples": 2000, "first_protection_trip_sample": first_trip})
