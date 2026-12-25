"""Replay the embedded virtual edge scheduler; this does not exercise TIM6."""
import contextlib
import ctypes
import math
import os
import subprocess
import tempfile
from pathlib import Path

from test_optimized_governor_v2_workload import COMPILER, ROOT
from test_stage10_replay import build_controller, captured_samples
from test_v4_trajectory import Limits, PulseAnalysis, State as TrajectoryState, advance, build, init


class Config(ctypes.Structure):
    _fields_ = [(name, ctypes.c_uint32) for name in (
        "high", "low", "setup", "hold", "period", "max_tick", "max_age", "max_error")]


class State(ctypes.Structure):
    _fields_ = [("config", Config), ("position", ctypes.c_int32),
                ("direction", ctypes.c_int8), ("high", ctypes.c_uint8),
                ("have_rise", ctypes.c_uint8), ("have_fall", ctypes.c_uint8),
                ("have_tick", ctypes.c_uint8),
                ("last_rise", ctypes.c_uint32), ("last_fall", ctypes.c_uint32),
                ("last_dir", ctypes.c_uint32), ("last_tick", ctypes.c_uint32),
                ("fault", ctypes.c_int)]


def build_virtual(directory):
    source = ROOT / "lib" / "af_virtual_steps" / "src"
    dll = directory / "af_virtual_steps.dll"
    env = os.environ.copy()
    env["PATH"] = str(COMPILER.parent) + os.pathsep + env.get("PATH", "")
    subprocess.run(
        [str(COMPILER), "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
         "-pedantic", "-shared", f"-I{source}", str(source / "af_virtual_steps.c"),
         "-o", str(dll)],
        check=True, env=env,
    )
    lib = ctypes.CDLL(str(dll))
    lib.af_virtual_init.argtypes = [ctypes.POINTER(State), ctypes.POINTER(Config),
                                    ctypes.c_int32, ctypes.c_uint32]
    lib.af_virtual_tick.argtypes = [ctypes.POINTER(State), ctypes.c_uint32,
                                    ctypes.c_int32, ctypes.c_uint32, ctypes.c_int]
    return lib


def lag_ms(reference, actual):
    lag = max(range(-100, 101), key=lambda k: sum(
        reference[i] * actual[i + k]
        for i in range(max(0, -k), min(len(reference), len(reference) - k))))
    return lag * 5


def test_actual_v4_reversal_counterexample_is_time_spaced():
    with contextlib.ExitStack() as stack:
        directory = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="stage101-reversal-")))
        trajectory, virtual = build(directory), build_virtual(directory)
        if os.name == "nt":
            import _ctypes
            stack.callback(_ctypes.FreeLibrary, trajectory._handle)
            stack.callback(_ctypes.FreeLibrary, virtual._handle)
        continuous, state = init(trajectory), State()
        cfg = Config(5, 5, 10, 5, 20, 10, 100, 2)
        assert virtual.af_virtual_init(ctypes.byref(state), ctypes.byref(cfg), 0, 0) == 0
        ideal, rises = PulseAnalysis(), []
        for i, target in enumerate([0.03750001] + [-7.5] * 5):
            code, output = advance(trajectory, continuous, target)
            assert code == 0
            segment_start = i * 0.005
            for segment in output.segments[:output.count]:
                ideal.consume(segment, segment_start)
                segment_start += segment.duration
            segment_index, segment_start = 0, 0.0
            for substep in range(5000):
                local_time = substep / 1_000_000
                while (segment_index + 1 < output.count and
                       local_time >= segment_start + output.segments[segment_index].duration):
                    segment_start += output.segments[segment_index].duration
                    segment_index += 1
                segment = output.segments[segment_index]
                dt = local_time - segment_start
                x = segment.position + segment.velocity * dt + 0.5 * segment.acceleration * dt * dt
                now = i * 5000 + substep
                edge = virtual.af_virtual_tick(
                    ctypes.byref(state), now, math.floor(x * 40 + 0.5), now, 1)
                assert state.fault == 0
                if edge == 3:
                    rises.append((now, state.direction))
        ideal_reversals = [(b[0] - a[0]) * 1e6
                           for a, b in zip(ideal.events, ideal.events[1:]) if a[1] != b[1]]
        virtual_reversals = [b[0] - a[0]
                             for a, b in zip(rises, rises[1:]) if a[1] != b[1]]
        assert ideal_reversals and min(ideal_reversals) < 7
        assert virtual_reversals and min(virtual_reversals) >= cfg.period
        print({"ideal_reversal_gap_us": min(ideal_reversals),
               "virtual_reversal_gap_us": min(virtual_reversals)})


def test_recorded_input_virtual_edge_tracking():
    samples = captured_samples()
    with contextlib.ExitStack() as stack:
        directory = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="stage101-")))
        trajectory, controller, virtual = build(directory), build_controller(directory), build_virtual(directory)
        if os.name == "nt":
            import _ctypes
            for library in (trajectory, controller, virtual):
                stack.callback(_ctypes.FreeLibrary, library._handle)
        assert controller.stage10_replay_start() == 0
        limits = Limits(-7.5, 7.5, 127.324, 2000, 0.005)
        continuous = TrajectoryState()
        assert trajectory.v4_init(ctypes.byref(continuous), ctypes.byref(limits), 0.0) == 0
        cfg = Config(5, 5, 10, 5, 200, 150, 5500, 2)
        state = State()
        assert virtual.af_virtual_init(ctypes.byref(state), ctypes.byref(cfg), 0, 0) == 0
        origin = samples[0]["actual_time_offset_us"]
        raw_values, continuous_values, quantized_values = [], [], []
        edges = []
        peak_tick_error = 0.0
        peak_velocity = peak_acceleration = 0.0
        tick = 0
        for i, sample in enumerate(samples):
            raw, lifecycle = ctypes.c_float(), ctypes.c_int()
            status = controller.stage10_replay_sample(
                sample["actual_time_offset_us"] - origin + 5000, i, sample["theta_rad"],
                ctypes.byref(raw), ctypes.byref(lifecycle))
            assert status == 0
            if lifecycle.value != 4:
                continue
            raw_values.append(raw.value)
            continuous_values.append(continuous.position)
            quantized_values.append(state.position / 40.0)
            code, output = advance(trajectory, continuous, raw.value)
            assert code == 0
            for segment in output.segments[:output.count]:
                peak_velocity = max(peak_velocity, abs(segment.velocity),
                                    abs(segment.velocity + segment.acceleration * segment.duration))
                peak_acceleration = max(peak_acceleration, abs(segment.acceleration))
            segment_index = 0
            segment_start = 0.0
            for substep in range(100):
                local_time = substep * 0.00005
                while (segment_index + 1 < output.count and
                       local_time >= segment_start + output.segments[segment_index].duration):
                    segment_start += output.segments[segment_index].duration
                    segment_index += 1
                segment = output.segments[segment_index]
                dt = local_time - segment_start
                position = segment.position + segment.velocity * dt + 0.5 * segment.acceleration * dt * dt
                desired = math.floor(position * 40.0 + 0.5)
                now = tick * 50
                edge = virtual.af_virtual_tick(ctypes.byref(state), now, desired, now, 1)
                assert state.fault == 0, (i, substep, state.fault, desired, state.position)
                peak_tick_error = max(peak_tick_error, abs(state.position / 40.0 - position))
                if edge:
                    edges.append((now, edge, state.position))
                tick += 1
        assert len(raw_values) >= 3000
        last_rise = last_fall = last_dir = None
        high_times, low_times, setup_times, hold_times, periods = [], [], [], [], []
        for now, edge, _ in edges:
            if edge in (1, 2):
                if last_fall is not None:
                    assert now - last_fall >= cfg.hold
                    hold_times.append(now - last_fall)
                last_dir = now
            elif edge == 3:
                assert last_dir is not None and now - last_dir >= cfg.setup
                setup_times.append(now - last_dir)
                if last_fall is not None:
                    assert now - last_fall >= cfg.low
                    low_times.append(now - last_fall)
                if last_rise is not None:
                    assert now - last_rise >= cfg.period
                    periods.append(now - last_rise)
                last_rise = now
            else:
                assert edge == 4 and last_rise is not None and now - last_rise >= cfg.high
                high_times.append(now - last_rise)
                last_fall = now
        raw_error = [a - b for a, b in zip(quantized_values, raw_values)]
        continuous_raw_error = [a - b for a, b in zip(continuous_values, raw_values)]
        quant_error = [a - b for a, b in zip(quantized_values, continuous_values)]
        raw_velocity = [(b - a) / 0.005 for a, b in zip(raw_values, raw_values[1:])]
        raw_acceleration = [(b - a) / 0.005 for a, b in zip(raw_velocity, raw_velocity[1:])]
        assert peak_tick_error <= cfg.max_error / 40.0 + 0.0125 + 1e-9
        print({"samples": len(raw_values), "virtual_edges": len(edges),
               "continuous_raw_rms_mm": math.sqrt(
                   sum(x * x for x in continuous_raw_error) / len(continuous_raw_error)),
               "continuous_raw_max_mm": max(map(abs, continuous_raw_error)),
               "raw_rms_mm": math.sqrt(sum(x * x for x in raw_error) / len(raw_error)),
               "raw_max_mm": max(map(abs, raw_error)),
               "continuous_rms_mm": math.sqrt(sum(x * x for x in quant_error) / len(quant_error)),
               "continuous_max_mm": max(map(abs, quant_error)),
               "max_tick_tracking_error_mm": peak_tick_error,
               "peak_velocity_mm_s": peak_velocity,
               "peak_acceleration_mm_s2": peak_acceleration,
               "raw_peak_5ms_velocity_mm_s": max(map(abs, raw_velocity)),
               "raw_peak_5ms_acceleration_mm_s2": max(map(abs, raw_acceleration)),
               "raw_velocity_exceedances": sum(abs(x) > 127.324 for x in raw_velocity),
               "raw_acceleration_exceedances": sum(abs(x) > 2000 for x in raw_acceleration),
               "min_high_low_setup_hold_period_us": tuple(map(min, (
                   high_times, low_times, setup_times, hold_times, periods))),
               "raw_lag_ms": lag_ms(raw_values, quantized_values),
               "continuous_lag_ms": lag_ms(continuous_values, quantized_values)})
