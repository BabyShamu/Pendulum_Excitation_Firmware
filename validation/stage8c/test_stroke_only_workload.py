"""Compare disconnected stroke-only and original benchmark pipelines."""
import contextlib
import ctypes
import math
import os
import subprocess
import tempfile
from pathlib import Path

from test_optimized_governor_v2_workload import (
    COMPILER, GOVERNORS, MODULES, ROOT, STAGE8B, Input, Output, compile_pipeline,
)

V3 = ROOT / "lib" / "predictive_governor_stroke_only" / "src"


class GovernorState(ctypes.Structure):
    _fields_ = [(name, ctypes.c_double) for name in
                ("position", "velocity", "regularizer", "previous")]


def extrema(state, command):
    a, b = 50.0, 10000.0
    d = a * a * (state.regularizer - command) / (a - b) ** 2
    A = state.position - command - d
    B = state.velocity + b * d + a * A
    k = b - a

    def roots(L, M, N):
        cuts = [0.0, 1.0]
        if M and N and M / (k * N) > 0:
            t = -math.log(M / (k * N)) / k
            if 0 < t < 1:
                cuts.insert(1, t)
        result = cuts[:]
        def f(t):
            return L + M * t + N * math.exp(-k * t)
        for l, h in zip(cuts, cuts[1:]):
            fl, fh = f(l), f(h)
            if fl * fh < 0:
                for _ in range(80):
                    m = (l + h) / 2
                    fm = f(m)
                    if fm == 0 or m == l or m == h:
                        l = h = m
                        break
                    if (fm < 0) == (fl < 0):
                        l, fl = m, fm
                    else:
                        h = m
                result.append((l + h) / 2)
        return result

    def response(t):
        ea, eb = math.exp(-a * t), math.exp(-b * t)
        z = command + d * eb + (A + B * t) * ea
        v = -b * d * eb + (B - a * (A + B * t)) * ea
        acc = b * b * d * eb + (a * a * (A + B * t) - 2 * a * B) * ea
        return z, v, acc

    r0 = roots(B - a * A, -a * B, -b * d)
    r1 = roots(a * a * A - 2 * a * B, a * a * B, b * b * d)
    r2 = roots(3 * a * a * B - a ** 3 * A, -a ** 3 * B, -b ** 3 * d)
    return tuple(max(abs(response(t)[i]) for t in times)
                 for i, times in enumerate((r0, r1, r2)))


def test_stroke_only_workload():
    with contextlib.ExitStack() as stack:
        directory = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="stroke-workload-")))
        libraries = []
        for name, source in (("original", GOVERNORS[0]), ("stroke", V3)):
            lib = compile_pipeline(directory, name, source)
            libraries.append(lib)
            if os.name == "nt":
                import _ctypes
                stack.callback(_ctypes.FreeLibrary, lib._handle)
        helper = directory / "offset.dll"
        includes = [STAGE8B, V3] + [ROOT / "lib" / name / "src" for name in MODULES]
        env = os.environ.copy()
        env["PATH"] = str(COMPILER.parent) + os.pathsep + env.get("PATH", "")
        subprocess.run([str(COMPILER), "-shared", "-DPLL_SINGLE_PRECISION=1",
                        *(f"-I{path}" for path in includes),
                        str(Path(__file__).with_name("stroke_state_offset.c")),
                        "-o", str(helper)], check=True, env=env)
        offsets = ctypes.CDLL(str(helper))
        if os.name == "nt":
            stack.callback(_ctypes.FreeLibrary, offsets._handle)
        offsets.stroke_governor_offset.restype = ctypes.c_size_t
        offset = offsets.stroke_governor_offset()
        states = [ctypes.create_string_buffer(lib.offline_state_size()) for lib in libraries]
        assert [lib.offline_reset(state) for lib, state in zip(libraries, states)] == [0, 0]
        limited = [0, 0]
        valid = [0, 0]
        checksum = [0, 0]
        maximum_command_difference = 0.0
        sum_squared = 0.0
        first = None
        limits = (0.0075, 0.02 * 6.366197723675814, 2.0)
        maximum = [0.0, 0.0, 0.0]
        counts = [0, 0, 0]
        longest = [0, 0, 0]
        run = [0, 0, 0]
        worst_sample = [0, 0, 0]
        for n in range(3000):
            t = n * 0.005
            item = Input(t, 0.6 * math.cos(5.2 * t),
                         40.0 if n % 2000 < 1000 else 25.0, 7.5,
                         5 if n % 4000 < 2000 else 3,
                         int(n % 1200 >= 600), 1, int(n == 0))
            outputs = [Output(), Output()]
            state_before = GovernorState.from_buffer_copy(states[1], offset)
            statuses = [lib.offline_step(state, ctypes.byref(item), ctypes.byref(out))
                        for lib, state, out in zip(libraries, states, outputs)]
            assert statuses == [0, 0], (n, statuses)
            for i, out in enumerate(outputs):
                limited[i] += out.lambda_ < 1
                valid[i] += bool(out.valid)
                checksum[i] = ((checksum[i] * 16777619) ^ out.scheduler_status ^ n) & 0xffffffff
                assert out.fallback
            difference = outputs[1].command - outputs[0].command
            peaks = extrema(state_before, outputs[1].command / 1000)
            for i, value in enumerate(peaks):
                if value > maximum[i]:
                    maximum[i], worst_sample[i] = value, n
                violation = value > limits[i]
                counts[i] += violation
                run[i] = run[i] + 1 if violation else 0
                longest[i] = max(longest[i], run[i])
            if difference and first is None:
                first = n
            maximum_command_difference = max(maximum_command_difference, abs(difference))
            sum_squared += difference * difference
        print({"samples": 3000, "limited": limited, "valid": valid, "checksum": checksum,
               "first_command_difference": first, "max_command_difference_mm": maximum_command_difference,
               "rms_command_difference_mm": math.sqrt(sum_squared / 3000),
               "finite_horizon_peak_si": maximum, "limits_si": limits,
               "positive_residual_si": [v - limit for v, limit in zip(maximum, limits)],
               "violation_counts": counts, "longest_consecutive_samples": longest,
               "worst_sample": worst_sample,
               "v3_final": {name: getattr(outputs[1], name) for name in
                            ("phase", "frequency", "amplitude", "scaling", "rho",
                             "raw", "command", "lambda_")}})
        assert counts[0] == 0
        assert limited == [460, 0]
