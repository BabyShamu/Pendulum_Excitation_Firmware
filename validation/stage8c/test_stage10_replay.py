"""Host-only replay; no generated edge is connected to hardware."""
import contextlib
import csv
import ctypes
import hashlib
import json
import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from test_optimized_governor_v2_workload import COMPILER, MODULES, ROOT
from test_v4_trajectory import PulseAnalysis, advance, build, init
from stage10_stop_model import StopModel

HERE = Path(__file__).resolve().parent
HOST = ROOT / "diagnostics" / "adaptive_pll_passive" / "host"
sys.path.insert(0, str(HOST))
from decode_capture import FRAME_SAMPLE, decode_capture, decode_sample  # noqa: E402

CAPTURE = ROOT / "captures" / "adaptive_pll_D2PUEW3XZXYOE5B7_dynamic02"


def build_controller(directory):
    passive = ROOT / "diagnostics" / "adaptive_pll_passive"
    names = ("practical_adaptive_fourier",) + MODULES
    dirs = [ROOT / "lib" / name / "src" for name in names]
    sources = [HERE / "stage10_replay.c", passive / "src" / "diag_pll_integration.c"]
    sources.extend(path / f"{name}.c" for path, name in zip(dirs, names))
    dll = directory / "stage10_replay.dll"
    env = os.environ.copy()
    env["PATH"] = str(COMPILER.parent) + os.pathsep + env.get("PATH", "")
    subprocess.run(
        [str(COMPILER), "-std=c11", "-O2", "-fno-fast-math", "-ffp-contract=off",
         "-Wall", "-Wextra", "-Werror", "-pedantic", "-shared",
         f"-I{passive / 'include'}", *(f"-I{path}" for path in dirs),
         *(str(path) for path in sources), "-o", str(dll), "-lm"],
        env=env, check=True,
    )
    lib = ctypes.CDLL(str(dll))
    lib.stage10_replay_sample.argtypes = [
        ctypes.c_uint64, ctypes.c_uint32, ctypes.c_float,
        ctypes.POINTER(ctypes.c_float), ctypes.POINTER(ctypes.c_int),
    ]
    return lib


def captured_samples():
    raw = CAPTURE.with_suffix(".bin").read_bytes()
    report = json.loads(CAPTURE.with_suffix(".report.json").read_text())
    metadata = json.loads(CAPTURE.with_suffix(".bin.metadata.json").read_text())
    digest = hashlib.sha256(raw).hexdigest()
    assert digest == report["raw_capture_sha256"]
    assert report["provenance"]["verified"]
    integrity = report["measurement_integrity"]
    assert integrity["status"] == "no_detected_loss"
    start = metadata["measurement_start_raw_offset"]
    end = metadata["measurement_end_raw_offset"]
    assert (start, end) == (integrity["measurement_start_raw_offset"],
                            integrity["measurement_end_raw_offset"])
    decoded = decode_capture(raw)
    samples = [decode_sample(frame.payload) for frame in decoded.frames
               if frame.frame_type == FRAME_SAMPLE and start <= frame.offset
               and frame.offset + len(frame.raw) <= end]
    with CAPTURE.with_suffix(".csv").open(newline="", encoding="utf-8") as file:
        rows = {int(row["offset"]): row for row in csv.DictReader(file)
                if row["frame_type"] == "2"}
    frames = [frame for frame in decoded.frames if frame.frame_type == FRAME_SAMPLE
              and start <= frame.offset and frame.offset + len(frame.raw) <= end]
    assert len(samples) == integrity["sample_count"] == len(frames)
    for frame, sample in zip(frames, samples):
        row = rows[frame.offset]
        assert int(row["actual_time_offset_us"]) == sample["actual_time_offset_us"]
        assert float(row["theta_rad"]) == sample["theta_rad"]
        assert sample["measurement_valid"] and sample["timing_accepted"]
    for a, b in zip(samples, samples[1:]):
        assert b["attempt_index"] == a["attempt_index"] + 1
        assert b["schedule_index"] == a["schedule_index"] + 1
        assert abs(b["actual_time_offset_us"] - a["actual_time_offset_us"] - 5000) <= 60
    return samples


def pulse_violations(events, high_us, low_us, hold_us, setup_us):
    """Check ideal crossings, not a physical or scheduled pulse waveform."""
    assert min(high_us, low_us, hold_us, setup_us) > 0
    violations = []
    for previous, current in zip(events, events[1:]):
        gap_us = (current[0] - previous[0]) * 1e6
        required = high_us + low_us
        if current[1] != previous[1]:
            required = max(required, high_us + hold_us + setup_us)
        if gap_us < required:
            violations.append((gap_us, required))
    return violations


def test_pulse_checker_reports_unsafe_reversal():
    assert not pulse_violations([(0, 1), (0.0001, -1)], 5, 5, 5, 10)
    assert pulse_violations([(0, 1), (0.000014, -1)], 5, 5, 5, 10)
    assert pulse_violations([(0, 1), (0.000009, 1)], 5, 5, 5, 10)


def test_ideal_model_reversal_fails_timing_check():
    with contextlib.ExitStack() as stack:
        directory = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="stage10-reversal-")))
        trajectory = build(directory)
        if os.name == "nt":
            import _ctypes
            stack.callback(_ctypes.FreeLibrary, trajectory._handle)
        state = init(trajectory)
        pulses = PulseAnalysis()
        for n, target in enumerate([0.03750001] + [-7.5] * 5):
            code, output = advance(trajectory, state, target)
            assert code == 0
            start_s = n * 0.005
            for segment in output.segments[:output.count]:
                pulses.consume(segment, start_s)
                start_s += segment.duration
        reversal_gaps = [(b[0] - a[0]) * 1e6
                         for a, b in zip(pulses.events, pulses.events[1:])
                         if a[1] != b[1]]
        assert reversal_gaps
        print({"counterexample_reversal_gap_us": min(reversal_gaps)})
        assert pulse_violations(pulses.events, 5, 5, 5, 10)


def test_disconnected_stopping_policy():
    with contextlib.ExitStack() as stack:
        directory = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="stage10-stop-")))
        trajectory = build(directory)
        if os.name == "nt":
            import _ctypes
            stack.callback(_ctypes.FreeLibrary, trajectory._handle)
        for reason in ("normal", "stale", "sensor", "pll", "timing_rejection",
                       "deadline", "uart_discontinuity"):
            state = init(trajectory)
            model = StopModel(-7.5, 7.5, 2000)
            for _ in range(10):
                model.command(7.5)
                assert advance(trajectory, state, model.pending_command)[0] == 0
            model.stop(reason, state.position, state.velocity, trustworthy=True)
            assert model.pending_command is None
            assert model.state == ("normal_braking" if reason == "normal" else "fault_braking")
            for _ in range(100):
                target = model.braking_target(state.position, state.velocity, trustworthy=True)
                assert target is not None
                assert advance(trajectory, state, target)[0] == 0
                if abs(state.velocity) < 1e-9:
                    break
            assert abs(state.velocity) < 1e-9
            try:
                model.command(-7.5)
            except RuntimeError:
                pass
            else:
                raise AssertionError("stopped model accepted a new command")
            assert model.fault == (None if reason == "normal" else reason)
        for reason in ("limit", "estop", "watchdog", "timing_source_loss"):
            model = StopModel(-7.5, 7.5, 2000)
            model.command(1)
            model.stop(reason, 0, 10, trustworthy=True, independent=True)
            assert model.state == "safety_request" and model.pending_command is None
            assert model.fault == reason and model.safety_reason == reason
            model.stop("normal", 0, 0, trustworthy=True)
            assert model.state == "safety_request"
        for position, velocity, trusted in ((7.49, 100, True), (0, 10, False)):
            model = StopModel(-7.5, 7.5, 2000)
            model.stop("sensor", position, velocity, trustworthy=trusted)
            assert model.state == "safety_request" and model.fault == "sensor"
        model = StopModel(-7.5, 7.5, 2000)
        model.stop("normal", 0, 10, trustworthy=True)
        assert model.braking_target(0, 10, trustworthy=False) is None
        assert model.state == "safety_request"
        model = StopModel(-7.5, 7.5, 2000)
        model.stop("normal", 0, 10, trustworthy=True)
        model.stop("limit", 0, 10, trustworthy=True, independent=True)
        assert model.state == "safety_request" and model.fault == "limit"


def test_recorded_controller_trajectory_replay():
    samples = captured_samples()
    with contextlib.ExitStack() as stack:
        directory = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="stage10-replay-")))
        trajectory = build(directory)
        controller = build_controller(directory)
        if os.name == "nt":
            import _ctypes
            stack.callback(_ctypes.FreeLibrary, trajectory._handle)
            stack.callback(_ctypes.FreeLibrary, controller._handle)
        assert controller.stage10_replay_start() == 0
        state = init(trajectory)
        pulses = PulseAnalysis()
        origin = samples[0]["actual_time_offset_us"]
        reference, positions = [], []
        accelerations, velocities = [], []
        armed = 0
        for i, sample in enumerate(samples):
            time_us = sample["actual_time_offset_us"] - origin + 5000
            raw, lifecycle = ctypes.c_float(), ctypes.c_int()
            code = controller.stage10_replay_sample(time_us, i, sample["theta_rad"],
                                                    ctypes.byref(raw), ctypes.byref(lifecycle))
            assert code == 0, (i, code, lifecycle.value)
            if lifecycle.value != 4:
                continue
            armed += 1
            reference.append(raw.value)
            positions.append(state.position)
            result, output = advance(trajectory, state, raw.value)
            assert result == 0
            start_s = armed * 0.005
            for segment in output.segments[:output.count]:
                accelerations.append(abs(segment.acceleration))
                velocities.extend((abs(segment.velocity),
                                   abs(segment.velocity + segment.acceleration * segment.duration)))
                pulses.consume(segment, start_s)
                start_s += segment.duration
        assert armed >= 3000
        errors = [position - target for position, target in zip(positions, reference)]
        lag = max(range(-100, 101), key=lambda k: sum(
            reference[i] * positions[i + k]
            for i in range(max(0, -k), min(len(reference), len(reference) - k))))
        violations = pulse_violations(pulses.events, 5, 5, 5, 10)
        edge_gaps = [(b[0] - a[0]) * 1e6
                     for a, b in zip(pulses.events, pulses.events[1:])]
        print({"capture_sha256": hashlib.sha256(CAPTURE.with_suffix(".bin").read_bytes()).hexdigest(),
               "measured_samples": len(samples), "armed_samples": armed,
               "modeled_limits_mm_s_mm_s2": (125, 2000),
               "peak_commanded_position_mm": max(map(abs, positions)),
               "peak_segment_velocity_mm_s": max(velocities),
               "peak_segment_acceleration_mm_s2": max(accelerations),
               "first_15s_rms_error_mm": math.sqrt(
                   sum(x * x for x in errors[:3000]) / 3000),
               "first_15s_max_error_mm": max(map(abs, errors[:3000])),
               "rms_error_mm": math.sqrt(sum(x * x for x in errors) / len(errors)),
               "max_error_mm": max(map(abs, errors)), "correlation_lag_ms": lag * 5,
               "ideal_step_edges": len(pulses.events),
               "minimum_ideal_edge_gap_us": min(edge_gaps),
               "illustrative_timing_violations": len(violations)})
        assert max(map(abs, positions)) <= 7.5 + 1e-9
        assert max(accelerations) <= 2000
