"""Disconnected checks of the stroke-only candidate against a separate Python model."""

import csv
import ctypes
import math
import os
import tempfile
from pathlib import Path

from test_predictive_governor_optimized import (
    HERE, ROOT, Input, Output, State, compile_library,
)

SOURCE = ROOT / "lib" / "predictive_governor_stroke_only" / "src"


def stroke_peak(state, command, item):
    a = 1.0 / item.actuator_tau_s
    b = 1.0 / item.regularizer_tau_s
    d = a * a * (state.regularizer_m - command) / ((a - b) ** 2)
    A = state.position_m - command - d
    B = state.velocity_m_s + b * d + a * A
    k = b - a
    L, M, N = B - a * A, -a * B, -b * d

    def f(t):
        return L + M * t + N * math.exp(-k * t)

    def z(t):
        return command + d * math.exp(-b * t) + (A + B * t) * math.exp(-a * t)

    cuts = [0.0, 1.0]
    if M and N and k and M / (k * N) > 0.0:
        turning = -math.log(M / (k * N)) / k
        if 0.0 < turning < 1.0:
            cuts.insert(1, turning)
    times = list(cuts)
    for left, right in zip(cuts, cuts[1:]):
        fl, fr = f(left), f(right)
        if fl * fr < 0:
            for _ in range(80):
                mid = (left + right) / 2.0
                fm = f(mid)
                if fm == 0.0 or mid == left or mid == right:
                    left = right = mid
                    break
                if (fl < 0) == (fm < 0):
                    left, fl = mid, fm
                else:
                    right = mid
            times.append((left + right) / 2.0)
    peak = max(abs(z(t)) for t in times)
    tail = abs(command) + abs(d) * math.exp(-b) + (abs(A) + abs(B)) * math.exp(-a)
    return max(peak, tail)


def test_stroke_only_fixture_predictions():
    rows = 0
    successful = 0
    worst_peak_error = 0.0
    worst_residual = -math.inf
    first_limited = None
    max_lambda_error = 0.0
    max_command_error_mm = 0.0
    max_state_error = 0.0
    with tempfile.TemporaryDirectory(prefix="stroke-only-") as directory:
        lib = compile_library(Path(directory), "stroke_only", SOURCE / "predictive_governor.c")
        try:
            state = State()
            sequence = None
            with (HERE / "matlab_reference.csv").open(newline="", encoding="utf-8") as file:
                for row in csv.DictReader(file):
                    rows += 1
                    if sequence != row["sequence"]:
                        state = State()
                        sequence = row["sequence"]
                    item = Input(
                        *(float(row[name]) for name in (
                            "raw", "stroke", "radius", "speed_limit", "accel_limit",
                            "tau_a", "tau_r", "sample_time", "ramp_time", "margin",
                        )),
                        int(float(row["mode"])), True,
                    )
                    before = State.from_buffer_copy(state)
                    output = Output()
                    status = lib.predictive_governor_step(
                        ctypes.byref(state), ctypes.byref(item), ctypes.byref(output)
                    )
                    if status:
                        assert bytes(state) == bytes(before)
                        continue
                    successful += 1
                    if item.mode == 0 or item.stroke_mm <= 1e-6:
                        continue
                    assert math.isnan(output.peak_motor_speed_rad_s)
                    assert math.isnan(output.peak_acceleration_m_s2)
                    limit = item.stroke_mm / 1000.0 - 1e-9
                    def feasible(command):
                        return abs(command) <= limit and stroke_peak(before, command, item) <= limit
                    assert feasible(before.previous_command_m)
                    if feasible(item.raw_m):
                        expected_lambda = 1.0
                    else:
                        lo, hi = 0.0, 1.0
                        for _ in range(28):
                            mid = (lo + hi) / 2.0
                            candidate = before.previous_command_m + mid * (
                                item.raw_m - before.previous_command_m)
                            if feasible(candidate):
                                lo = mid
                            else:
                                hi = mid
                        expected_lambda = lo
                    expected_command = before.previous_command_m + expected_lambda * (
                        item.raw_m - before.previous_command_m)
                    max_lambda_error = max(max_lambda_error, abs(expected_lambda - output.lambda_))
                    max_command_error_mm = max(
                        max_command_error_mm, abs(expected_command * 1000 - output.command_mm))
                    a, b = 1 / item.actuator_tau_s, 1 / item.regularizer_tau_s
                    d = a * a * (before.regularizer_m - expected_command) / (a - b) ** 2
                    A = before.position_m - expected_command - d
                    B = before.velocity_m_s + b * d + a * A
                    ea, eb = math.exp(-a * item.sample_time_s), math.exp(-b * item.sample_time_s)
                    position = expected_command + d * eb + (A + B * item.sample_time_s) * ea
                    velocity = -b * d * eb + (B - a * (A + B * item.sample_time_s)) * ea
                    regularizer = expected_command + (before.regularizer_m - expected_command) * eb
                    max_state_error = max(max_state_error, abs(position - state.position_m),
                                          abs(velocity - state.velocity_m_s),
                                          abs(regularizer - state.regularizer_m),
                                          abs(expected_command - state.previous_command_m))
                    peak = stroke_peak(before, output.command_mm / 1000.0, item) * 1000.0
                    worst_peak_error = max(worst_peak_error, abs(peak - output.peak_stroke_mm))
                    worst_residual = max(worst_residual, peak - (item.stroke_mm - 1e-6))
                    if output.lambda_ < 1.0 and first_limited is None:
                        first_limited = (row["sequence"], row["step"])
        finally:
            if os.name == "nt":
                import _ctypes
                _ctypes.FreeLibrary(lib._handle)
    print({"rows": rows, "successful": successful, "max_peak_error_mm": worst_peak_error,
           "max_stroke_residual_mm": worst_residual, "first_limited": first_limited,
           "max_lambda_error": max_lambda_error, "max_command_error_mm": max_command_error_mm,
           "max_state_error_si": max_state_error})
    assert rows == 2440
    assert worst_peak_error < 1e-9
    assert worst_residual <= 1e-10
    assert max_lambda_error < 1e-8
    assert max_command_error_mm < 1e-9
    assert max_state_error < 1e-12


def test_internal_extremum_and_error_policies():
    item = Input(0.0, 7.5, 6.366197723675814, 20.0, 314.15926535897927,
                 0.02, 0.0001, 0.005, 1.0, 0.98, 5, True)
    state = State(0.0, 1.0, 0.0, 0.0)
    assert abs(stroke_peak(state, 0.0, item) - 0.02 / math.e) < 1e-15
    with tempfile.TemporaryDirectory(prefix="stroke-boundary-") as directory:
        lib = compile_library(Path(directory), "stroke_only", SOURCE / "predictive_governor.c")
        try:
            output = Output()
            status = lib.predictive_governor_step(
                ctypes.byref(state), ctypes.byref(item), ctypes.byref(output))
            assert status == 0
            assert abs(output.peak_stroke_mm - 20.0 / math.e) < 1e-10
            state = State(0.0, 2.0, 0.0, 0.0)
            before = bytes(state)
            status = lib.predictive_governor_step(
                ctypes.byref(state), ctypes.byref(item), ctypes.byref(output))
            assert status == 6
            assert bytes(state) == before
            item.raw_m = math.nan
            status = lib.predictive_governor_step(
                ctypes.byref(state), ctypes.byref(item), ctypes.byref(output))
            assert status == 9
            assert bytes(state) == before
            item.mode = 0
            status = lib.predictive_governor_step(
                ctypes.byref(state), ctypes.byref(item), ctypes.byref(output))
            assert status == 0
            assert bytes(state) == bytes(State())
            assert output.lambda_ == 1 and output.fallback_feasible
        finally:
            if os.name == "nt":
                import _ctypes
                _ctypes.FreeLibrary(lib._handle)
