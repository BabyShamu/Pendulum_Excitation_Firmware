"""Disconnected commissioning-amplitude sweep; no physical motion is authorized."""
import contextlib
import ctypes
import math
import os
import tempfile
from pathlib import Path

import pytest

from test_optimized_governor_v2_workload import (
    GOVERNORS, Input, Output, compile_pipeline,
)
from test_trajectory_audit import load_trajectory


def commissioning_request(raw_mm, limit_mm):
    if not math.isfinite(raw_mm) or not math.isfinite(limit_mm) or not 0 <= limit_mm <= 7.5:
        raise ValueError("Invalid commissioning request or limit")
    scaled = raw_mm * (limit_mm / 7.5)
    return max(-limit_mm, min(limit_mm, scaled))


def workload(pipeline):
    state = ctypes.create_string_buffer(pipeline.offline_state_size())
    assert pipeline.offline_reset(state) == 0
    raw, governed = [], []
    for n in range(3000):
        t = n * 0.005
        item = Input(t, 0.6 * math.cos(5.2 * t),
                     40.0 if n % 2000 < 1000 else 25.0, 7.5,
                     5 if n % 4000 < 2000 else 3,
                     int(n % 1200 >= 600), 1, int(n == 0))
        out = Output()
        assert pipeline.offline_step(state, ctypes.byref(item), ctypes.byref(out)) == 0
        raw.append(out.raw * 1000)
        governed.append(out.command)
    return raw, governed


def replay(trajectory, raw, limit, acceleration):
    trajectory.audit_reset(5000, acceleration)
    next_event = None
    positions, requested = [], []
    events, reversals, peak_hz = 0, 0, 0
    previous_direction = trajectory.audit_direction()
    for n, command in enumerate(raw):
        now = 5000 * n
        while next_event is not None and next_event <= now:
            trajectory.audit_event()
            events += 1
            current_direction = trajectory.audit_direction()
            reversals += current_direction != previous_direction
            previous_direction = current_direction
            peak_hz = max(peak_hz, trajectory.audit_speed())
            delay = trajectory.audit_delay()
            next_event = next_event + delay if delay else None
        positions.append(-trajectory.audit_position() / 40.0)
        request = commissioning_request(command, limit)
        requested.append(request)
        target = ctypes.c_float(-request).value
        steps = ctypes.c_float(target * 40).value
        trajectory.audit_target(int(math.copysign(math.floor(abs(steps) + 0.5), steps)))
        if next_event is None and trajectory.audit_delay():
            next_event = now + trajectory.audit_delay()
    velocities = [(b - a) / 0.005 for a, b in zip(positions, positions[1:])]
    accelerations = [(b - a) / 0.005 for a, b in zip(velocities, velocities[1:])]
    error = [x - y for x, y in zip(positions, requested)]
    lag = max(range(-100, 101), key=lambda k: sum(
        requested[i] * positions[i + k]
        for i in range(max(0, -k), min(len(requested), len(requested) - k))))
    return {
        "limit_mm": limit, "setting_steps_s2": acceleration,
        "peak_position_mm": max(map(abs, positions)),
        "peak_5ms_speed_mm_s": max(map(abs, velocities)),
        "peak_5ms_accel_m_s2": max(map(abs, accelerations)) / 1000,
        "accel_windows_over_2m_s2": sum(abs(a) > 2000 + 1e-8 for a in accelerations),
        "peak_commanded_rate_steps_s": peak_hz,
        "tracking_rms_mm": math.sqrt(sum(x * x for x in error) / len(error)),
        "tracking_max_mm": max(map(abs, error)),
        "lag_ms": 5 * lag, "timer_events": events, "direction_changes": reversals,
    }


def test_commissioning_amplitude_sweep():
    with contextlib.ExitStack() as stack:
        directory = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="commissioning-sweep-")))
        trajectory = load_trajectory(directory)
        pipeline = compile_pipeline(directory, "sweep_reference", GOVERNORS[0])
        if os.name == "nt":
            import _ctypes
            stack.callback(_ctypes.FreeLibrary, trajectory._handle)
            stack.callback(_ctypes.FreeLibrary, pipeline._handle)
        raw, _ = workload(pipeline)
        for acceleration in (600000, 80000):
            for limit in (0.1, 0.25, 0.5, 1.0, 2.0, 3.75, 7.5):
                result = replay(trajectory, raw, limit, acceleration)
                print(result)
                assert result["peak_position_mm"] <= limit + 0.0125 + 1e-9
                assert result["peak_5ms_speed_mm_s"] <= 127.32395447351627 + 1e-8


def test_small_start_and_sensor_waiting_gate():
    with contextlib.ExitStack() as stack:
        directory = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="commissioning-fault-")))
        trajectory = load_trajectory(directory)
        if os.name == "nt":
            import _ctypes
            stack.callback(_ctypes.FreeLibrary, trajectory._handle)
        trajectory.audit_reset(5000, 80000)
        trajectory.audit_target(1)
        trajectory.audit_event()
        assert trajectory.audit_speed() == 400.0
        trajectory.audit_reset(5000, 80000)
        trajectory.audit_sensor_available(0)
        trajectory.audit_target(1)
        trajectory.audit_event()
        assert trajectory.audit_delay() == 0
        assert trajectory.audit_position() == 0
        trajectory.audit_reset(5000, 80000)
        trajectory.audit_sensor_available(0)
        trajectory.audit_sensor_waiting_pending(1)
        trajectory.audit_target(1)
        trajectory.audit_event()
        assert trajectory.audit_delay() == 5
        trajectory.audit_event()
        assert trajectory.audit_position() == 1
        trajectory.audit_reset(5000, 80000)
        trajectory.audit_target(4)
        while trajectory.audit_position() < 1:
            trajectory.audit_event()
        trajectory.audit_target(-1)
        for _ in range(100):
            trajectory.audit_event()
            if trajectory.audit_delay() == 0:
                break
        assert trajectory.audit_position() == -1
        assert trajectory.audit_speed() == 0


def test_commissioning_limit_rejects_invalid_values():
    for raw, limit in ((math.nan, 0.1), (0, math.nan), (0, -0.1), (0, 7.6)):
        with pytest.raises(ValueError):
            commissioning_request(raw, limit)
