"""Disconnected V4 continuous-command model tests, not hardware validation."""
import contextlib
import ctypes
import math
import os
import subprocess
import tempfile
from pathlib import Path

from test_optimized_governor_v2_workload import (
    COMPILER, GOVERNORS, Input, Output, compile_pipeline,
)

HERE = Path(__file__).resolve().parent


class Limits(ctypes.Structure):
    _fields_ = [(name, ctypes.c_double) for name in (
        "minimum", "maximum", "velocity", "acceleration", "period")]


class State(ctypes.Structure):
    _fields_ = [("limits", Limits), ("position", ctypes.c_double),
                ("velocity", ctypes.c_double), ("fault", ctypes.c_uint32)]


class Segment(ctypes.Structure):
    _fields_ = [(name, ctypes.c_double) for name in (
        "duration", "position", "velocity", "acceleration")]


class TrajectoryOutput(ctypes.Structure):
    _fields_ = [("segments", Segment * 4), ("count", ctypes.c_uint32),
                ("position", ctypes.c_double), ("velocity", ctypes.c_double),
                ("fault", ctypes.c_uint32)]


def build(directory):
    path = directory / "v4_trajectory.dll"
    env = os.environ.copy()
    env["PATH"] = str(COMPILER.parent) + os.pathsep + env.get("PATH", "")
    subprocess.run([str(COMPILER), "-std=c11", "-O2", "-fno-fast-math",
                    "-ffp-contract=off", "-Wall", "-Wextra", "-Werror", "-pedantic",
                    "-shared", str(HERE.parent.parent / "lib" / "af_virtual_steps" /
                                   "src" / "v4_trajectory.c"), "-o", str(path), "-lm"],
                   check=True, env=env)
    lib = ctypes.CDLL(str(path))
    lib.v4_init.argtypes = [ctypes.POINTER(State), ctypes.POINTER(Limits), ctypes.c_double]
    lib.v4_step.argtypes = [ctypes.POINTER(State), ctypes.c_double, ctypes.c_int,
                            ctypes.c_int, ctypes.c_int, ctypes.POINTER(TrajectoryOutput)]
    return lib


def init(lib):
    limits = Limits(-7.5, 7.5, 125.0, 2000, 0.005)
    state = State()
    assert lib.v4_init(ctypes.byref(state), ctypes.byref(limits), 0.0) == 0
    return state


def advance(lib, state, target, sensor=1, fresh=1, deadline=1):
    old_x, old_v = state.position, state.velocity
    result = TrajectoryOutput()
    status = lib.v4_step(ctypes.byref(state), target, sensor, fresh, deadline,
                         ctypes.byref(result))
    if status:
        return status, result
    assert result.count <= 4
    assert math.isclose(sum(s.duration for s in result.segments[:result.count]),
                        state.limits.period, rel_tol=0, abs_tol=1e-12)
    x, v = old_x, old_v
    for s in result.segments[:result.count]:
        assert math.isclose(s.position, x, rel_tol=0, abs_tol=1e-9)
        assert math.isclose(s.velocity, v, rel_tol=0, abs_tol=1e-9)
        assert abs(s.acceleration) <= state.limits.acceleration
        end_v = v + s.acceleration * s.duration
        assert max(abs(v), abs(end_v)) <= state.limits.velocity + 1e-9
        times = [0.0, s.duration]
        if s.acceleration and 0 < -v / s.acceleration < s.duration:
            times.append(-v / s.acceleration)
        for t in times:
            position = x + v * t + 0.5 * s.acceleration * t * t
            assert state.limits.minimum - 1e-9 <= position <= state.limits.maximum + 1e-9
        x += v * s.duration + 0.5 * s.acceleration * s.duration**2
        v = end_v
    assert math.isclose(x, result.position, rel_tol=0, abs_tol=1e-9)
    assert math.isclose(v, result.velocity, rel_tol=0, abs_tol=1e-9)
    return status, result


class PulseAnalysis:
    def __init__(self):
        self.step = 0
        self.events = []

    def consume(self, segment, start_s):
        def position(t):
            return (segment.position + segment.velocity * t +
                    0.5 * segment.acceleration * t * t)

        breaks = [0.0, segment.duration]
        if segment.acceleration:
            turn = -segment.velocity / segment.acceleration
            if 0 < turn < segment.duration:
                breaks.insert(1, turn)
        for start, end in zip(breaks, breaks[1:]):
            direction = 1 if position(end) > position(start) else -1
            while True:
                threshold = (self.step + direction * 0.5) / 40.0
                if direction * (position(end) - threshold) < 0:
                    break
                left, right = start, end
                for _ in range(40):
                    mid = (left + right) / 2
                    if direction * (position(mid) - threshold) < 0:
                        left = mid
                    else:
                        right = mid
                self.step += direction
                self.events.append((start_s + right, direction))


def test_start_reverse_boundaries_and_faults():
    with contextlib.ExitStack() as stack:
        directory = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="v4-trajectory-")))
        lib = build(directory)
        if os.name == "nt":
            import _ctypes
            stack.callback(_ctypes.FreeLibrary, lib._handle)
        state = init(lib)
        for target in [30.0] * 100 + [-30.0] * 200 + [0.0] * 100:
            status, out = advance(lib, state, target)
            assert status == 0, (status, out.fault, state.position, state.velocity)
        assert abs(state.position) < 1e-8
        assert abs(state.velocity) < 1e-8
        for _ in range(10):
            assert advance(lib, state, 7.5)[0] == 0
        for i in range(100):
            status, out = advance(lib, state, -7.5, sensor=0)
            assert status == 0 and out.fault == 1
            if abs(state.velocity) < 1e-10:
                break
        assert abs(state.velocity) < 1e-10
        assert advance(lib, state, 7.5, deadline=0)[0] == 2
        assert advance(lib, state, 7.5)[0] == 2
        for flags, expected in [((1, 0), 2), ((0, 1), 1)]:
            state = init(lib)
            status, out = advance(lib, state, 1, sensor=flags[0], fresh=flags[1])
            assert status == 0 and out.fault == expected
        state = init(lib)
        status, out = advance(lib, state, math.nan)
        assert status == 0 and out.fault == 4


def test_ideal_pulse_reversal_counterexample():
    with contextlib.ExitStack() as stack:
        directory = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="v4-reversal-")))
        lib = build(directory)
        if os.name == "nt":
            import _ctypes
            stack.callback(_ctypes.FreeLibrary, lib._handle)
        state = init(lib)
        pulses = PulseAnalysis()
        for n, target in enumerate([0.03750001] + [-7.5] * 5):
            code, out = advance(lib, state, target)
            assert code == 0
            start = n * 0.005
            for segment in out.segments[:out.count]:
                pulses.consume(segment, start)
                start += segment.duration
        reversals = [(b[0] - a[0]) * 1e6
                     for a, b in zip(pulses.events, pulses.events[1:])
                     if a[1] != b[1]]
        assert reversals
        print({"counterexample_reversal_gap_us": min(reversals)})
        assert min(reversals) < 15.0


def test_workload_continuous_constraints():
    with contextlib.ExitStack() as stack:
        directory = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="v4-workload-")))
        lib = build(directory)
        pipeline = compile_pipeline(directory, "v4_reference", GOVERNORS[0])
        if os.name == "nt":
            import _ctypes
            stack.callback(_ctypes.FreeLibrary, lib._handle)
            stack.callback(_ctypes.FreeLibrary, pipeline._handle)
        state = init(lib)
        pipeline_state = ctypes.create_string_buffer(pipeline.offline_state_size())
        assert pipeline.offline_reset(pipeline_state) == 0
        xs, vs, reference, accelerations = [], [], [], []
        pulses = PulseAnalysis()
        max_step_error = 0.0
        for n in range(3000):
            t = n * 0.005
            item = Input(t, 0.6 * math.cos(5.2 * t),
                         40.0 if n % 2000 < 1000 else 25.0, 7.5,
                         5 if n % 4000 < 2000 else 3,
                         int(n % 1200 >= 600), 1, int(n == 0))
            out = Output()
            assert pipeline.offline_step(pipeline_state, ctypes.byref(item),
                                         ctypes.byref(out)) == 0
            xs.append(state.position)
            vs.append(state.velocity)
            reference.append(out.command)
            code, trajectory = advance(lib, state, out.raw * 1000)
            assert code == 0, (n, code, trajectory.fault, state.position, state.velocity)
            accelerations.extend(abs(s.acceleration)
                                 for s in trajectory.segments[:trajectory.count])
            segment_start = t
            for s in trajectory.segments[:trajectory.count]:
                pulses.consume(s, segment_start)
                segment_start += s.duration
            max_step_error = max(max_step_error, abs(state.position - pulses.step / 40.0))
        delta = [x - y for x, y in zip(xs, reference)]
        lag = max(range(-100, 101), key=lambda k: sum(
            reference[i] * xs[i + k]
            for i in range(max(0, -k), min(len(reference), len(reference) - k))))
        gaps = [b[0] - a[0] for a, b in zip(pulses.events, pulses.events[1:])]
        reversals = [b[0] - a[0] for a, b in zip(pulses.events, pulses.events[1:])
                     if a[1] != b[1]]
        print({"peak_position_mm": max(map(abs, xs)),
               "peak_velocity_mm_s": max(map(abs, vs)),
               "peak_acceleration_mm_s2": max(accelerations),
               "rms_error_mm": math.sqrt(sum(x * x for x in delta) / len(delta)),
               "max_error_mm": max(map(abs, delta)), "lag_ms": lag * 5,
               "ideal_step_count": len(pulses.events),
               "min_ideal_rising_edge_gap_us": min(gaps) * 1e6,
               "min_reversal_edge_gap_us": min(reversals) * 1e6,
               "reversal_gaps_below_15us": sum(x < 15e-6 for x in reversals),
               "max_5ms_quantization_error_mm": max_step_error})
        assert max_step_error <= 0.0125 + 1e-9
