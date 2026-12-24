"""Host-only replay of production timer logic; no GPIO or hardware access."""
import contextlib
import ctypes
import math
import os
import subprocess
import tempfile
from pathlib import Path

from test_optimized_governor_v2_workload import (
    COMPILER, GOVERNORS, ROOT, Input, Output, compile_pipeline,
)

HERE = Path(__file__).resolve().parent
MAIN = ROOT / "src" / "main.c"


def section(source, start, end):
    if source.count(start) != 1 or source.count(end) != 1:
        raise RuntimeError(f"Cannot uniquely find production function: {start}")
    return start + source.split(start, 1)[1].split(end, 1)[0]


def load_trajectory(directory):
    source = MAIN.read_text(encoding="utf-8")
    timer = section(source, "static void ParametricV2OnTimer(void)\n{",
                    "\nstatic void ClosedLoopActuatorOnTimer(void)\n{")
    kick = section(source, "static void ClosedLoopActuatorKick(void)\n{",
                   "\nstatic void ClosedLoopStepTimerInit(void)\n{")
    for token, expected in {
        "PARAMETRIC_V2_START_HZ": "150.0f",
        "CLOSED_LOOP_STEP_PULSE_US": "5U",
        "CLOSED_LOOP_DIR_SETUP_US": "10U",
    }.items():
        if f"#define {token}" not in source or expected not in next(
                line for line in source.splitlines() if line.startswith(f"#define {token} ")):
            raise RuntimeError(f"Production constant changed: {token}")
    (directory / "trajectory_under_test.inc").write_text(timer + "\n" + kick, encoding="utf-8")
    path = directory / "trajectory.dll"
    env = os.environ.copy()
    env["PATH"] = str(COMPILER.parent) + os.pathsep + env.get("PATH", "")
    subprocess.run([str(COMPILER), "-std=c11", "-O2", "-fno-fast-math",
                    "-Wall", "-Wextra", "-Werror", "-shared", f"-I{directory}",
                    str(HERE / "trajectory_audit_stub.c"), "-o", str(path), "-lm"],
                   check=True, env=env)
    lib = ctypes.CDLL(str(path))
    lib.audit_reset.argtypes = [ctypes.c_float, ctypes.c_float]
    lib.audit_target.argtypes = [ctypes.c_int32]
    lib.audit_upper_limit.argtypes = [ctypes.c_uint8]
    lib.audit_delay.restype = ctypes.c_uint32
    lib.audit_position.restype = ctypes.c_int32
    lib.audit_speed.restype = ctypes.c_float
    lib.audit_direction.restype = ctypes.c_uint8
    lib.audit_fault.restype = ctypes.c_uint8
    return lib


def test_actual_timer_start_and_limit_switch():
    with contextlib.ExitStack() as stack:
        directory = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="trajectory-audit-")))
        lib = load_trajectory(directory)
        if os.name == "nt":
            import _ctypes
            stack.callback(_ctypes.FreeLibrary, lib._handle)
        lib.audit_reset(5000, 600000)
        lib.audit_target(100)
        assert lib.audit_delay() == 1
        lib.audit_event()
        assert lib.audit_speed() == 4150.0
        assert lib.audit_delay() == 5
        lib.audit_reset(5000, 80000)
        lib.audit_target(100)
        lib.audit_event()
        assert math.isclose(lib.audit_speed(), 683.3333, rel_tol=1e-6)
        lib.audit_reset(5000, 600000)
        lib.audit_upper_limit(1)
        lib.audit_target(100)
        lib.audit_event()
        assert lib.audit_fault() == 1
        assert lib.audit_position() == 0


def test_disconnected_3000_sample_trajectory():
    with contextlib.ExitStack() as stack:
        directory = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="trajectory-replay-")))
        trajectory = load_trajectory(directory)
        pipeline = compile_pipeline(directory, "original_pipeline", GOVERNORS[0])
        if os.name == "nt":
            import _ctypes
            stack.callback(_ctypes.FreeLibrary, trajectory._handle)
            stack.callback(_ctypes.FreeLibrary, pipeline._handle)
        state = ctypes.create_string_buffer(pipeline.offline_state_size())
        assert pipeline.offline_reset(state) == 0
        trajectory.audit_reset(5000, 600000)
        target_next_us = None
        trajectory_position = []
        governed = []
        raw = []
        peak_rate = 0.0
        limited = 0
        valid = 0
        timer_events = 0
        for n in range(3000):
            now_us = n * 5000
            while target_next_us is not None and target_next_us <= now_us:
                trajectory.audit_event()
                timer_events += 1
                peak_rate = max(peak_rate, trajectory.audit_speed())
                delay = trajectory.audit_delay()
                target_next_us = target_next_us + delay if delay else None
            t = n * 0.005
            item = Input(t, 0.6 * math.cos(5.2 * t),
                         40.0 if n % 2000 < 1000 else 25.0, 7.5,
                         5 if n % 4000 < 2000 else 3,
                         int(n % 1200 >= 600), 1, int(n == 0))
            out = Output()
            assert pipeline.offline_step(state, ctypes.byref(item), ctypes.byref(out)) == 0
            limited += out.lambda_ < 1
            valid += bool(out.valid)
            governed.append(out.command)
            raw_mm = out.raw * 1000.0
            raw.append(raw_mm)
            trajectory_position.append(-trajectory.audit_position() / 40.0)
            # Emulate only the existing +/-7.5 mm target envelope and calibrated
            # step conversion. Available physical travel is not known here.
            target_mm = ctypes.c_float(max(-7.5, min(7.5, -raw_mm))).value
            scaled = ctypes.c_float(target_mm * 40).value
            trajectory.audit_target(int(math.copysign(math.floor(abs(scaled) + 0.5), scaled)))
            if target_next_us is None and trajectory.audit_delay():
                target_next_us = now_us + trajectory.audit_delay()
        difference = [a - b for a, b in zip(trajectory_position, governed)]
        velocities = [(trajectory_position[i] - trajectory_position[i - 1]) / 0.005
                      for i in range(1, len(trajectory_position))]
        accelerations = [(velocities[i] - velocities[i - 1]) / 0.005
                         for i in range(1, len(velocities))]
        lag = max(range(-100, 101), key=lambda k: sum(
            governed[i] * trajectory_position[i + k]
            for i in range(max(0, -k), min(len(governed), len(governed) - k))))
        result = {
            "samples": 3000, "valid": valid, "full_governor_limited": limited,
            "max_commanded_position_mm": max(map(abs, trajectory_position)),
            "max_5ms_finite_difference_speed_mm_s": max(map(abs, velocities)),
            "max_5ms_finite_difference_acceleration_mm_s2": max(map(abs, accelerations)),
            "peak_commanded_rate_steps_s": peak_rate,
            "max_error_vs_full_governor_mm": max(map(abs, difference)),
            "rms_error_vs_full_governor_mm": math.sqrt(sum(x * x for x in difference) / 3000),
            "raw_max_mm": max(map(abs, raw)), "best_correlation_lag_ms": lag * 5,
            "timer_events": timer_events,
            "speed_violation_windows": sum(abs(x) > 127.32395447351627 for x in velocities),
            "acceleration_violation_windows": sum(abs(x) > 2000 + 1e-8 for x in accelerations),
        }
        print(result)
        assert valid == 2818
        assert limited == 460
        assert max(map(abs, trajectory_position)) <= 7.5
