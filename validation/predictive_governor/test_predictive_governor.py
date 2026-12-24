from __future__ import annotations

import csv
import ctypes
import json
import math
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "validation" / "fourier_command"))
import test_fourier_command as waveform

SOURCE = ROOT / "lib" / "predictive_governor" / "src"
DEFAULT_COMPILER = Path(
    r"C:\ProgramData\MATLAB\SupportPackages\R2026b"
    r"\3P.instrset\mingw_w64.instrset\bin\gcc.exe"
)


def types(real: type) -> tuple[type[ctypes.Structure], type[ctypes.Structure], type[ctypes.Structure]]:
    class State(ctypes.Structure):
        _fields_ = [("position_m", real), ("velocity_m_s", real),
                    ("regularizer_m", real), ("previous_command_m", real)]

    class Input(ctypes.Structure):
        _fields_ = [(name, real) for name in (
            "raw_m", "stroke_mm", "pulley_radius_mm", "motor_speed_limit_rad_s",
            "motor_acceleration_limit_rad_s2", "actuator_tau_s", "regularizer_tau_s",
            "sample_time_s", "ramp_time_s", "margin",
        )] + [("mode", ctypes.c_int), ("raw_available", ctypes.c_bool)]

    class Output(ctypes.Structure):
        _fields_ = [(name, real) for name in (
            "command_mm", "lambda_", "peak_stroke_mm", "peak_motor_speed_rad_s",
            "peak_acceleration_m_s2",
        )] + [("fallback_feasible", ctypes.c_bool)]

    return State, Input, Output


def stats(values: list[float]) -> dict[str, float | int]:
    return {"count": len(values), "max_abs": max(map(abs, values)),
            "rms": math.sqrt(math.fsum(v*v for v in values) / len(values)),
            "min_signed": min(values), "max_signed": max(values)}


class GovernorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.temp = tempfile.TemporaryDirectory(prefix="predictive-governor-")
        compiler = Path(os.environ.get("CC", str(DEFAULT_COMPILER)))
        cls.env = os.environ.copy()
        cls.env["PATH"] = str(compiler.parent) + os.pathsep + cls.env.get("PATH", "")
        cls.variants = []
        for real, flags, name in ((ctypes.c_double, [], "double"),
                                  (ctypes.c_float, ["-DPREDICTIVE_GOVERNOR_SINGLE_PRECISION"], "float")):
            path = Path(cls.temp.name) / f"{name}.dll"
            subprocess.run(
                [str(compiler), "-std=c11", "-O0", "-fno-fast-math", "-ffp-contract=off",
                 "-Wall", "-Wextra", "-Werror", "-pedantic", "-shared", *flags,
                 str(SOURCE / "predictive_governor.c"),
                 str(ROOT / "lib" / "fourier_command" / "src" / "fourier_command.c"),
                 "-o", str(path), "-lm"],
                check=True, env=cls.env,
            )
            library = ctypes.CDLL(str(path))
            state_type, input_type, output_type = types(real)
            step = library.predictive_governor_step
            step.argtypes = [ctypes.POINTER(state_type), ctypes.POINTER(input_type),
                             ctypes.POINTER(output_type)]
            step.restype = ctypes.c_int
            init = library.predictive_governor_init
            init.argtypes = [ctypes.POINTER(state_type)]
            init.restype = ctypes.c_int
            cls.variants.append((library, state_type, input_type, output_type, step, init))

    @classmethod
    def tearDownClass(cls) -> None:
        if os.name == "nt":
            import _ctypes
            for library, *_ in cls.variants:
                _ctypes.FreeLibrary(library._handle)
        cls.temp.cleanup()

    def test_matlab_stateful_sequences(self) -> None:
        names = ("command", "lambda", "peak_z", "peak_v", "peak_a",
                 "state_z", "state_v", "state_r", "state_prev")
        results = []
        for index, (_, state_type, input_type, output_type, step, init) in enumerate(self.variants):
            errors = {name: [] for name in names}
            relative = {name: [] for name in names}
            archive = {name: [] for name in names[:5]}
            mismatch = branches = state_mismatch = 0
            examples = []
            mismatch_counts: dict[int, int] = {}
            branch_examples = []
            worst_relative_lambda = (0.0, None)
            same_state_probes = []
            sequence = 0
            state = state_type()
            status_counts: dict[int, int] = {}
            with (HERE / "matlab_reference.csv").open(newline="", encoding="utf-8") as f:
                for row in csv.DictReader(f):
                    seq = int(row["sequence"])
                    if seq != sequence:
                        self.assertEqual(init(None), 1)
                        self.assertEqual(init(ctypes.byref(state)), 0)
                        sequence = seq
                    item = input_type(*(float(row[n]) for n in (
                        "raw", "stroke", "radius", "speed_limit", "accel_limit",
                        "tau_a", "tau_r", "sample_time", "ramp_time", "margin",
                    )), int(float(row["mode"])), True)
                    before = bytes(state)
                    out = output_type()
                    status = step(ctypes.byref(state), ctypes.byref(item), ctypes.byref(out))
                    status_counts[status] = status_counts.get(status, 0) + 1
                    prefix = "q" if index else ""
                    expected_status = int(row[prefix + "status"])
                    if (status != 0) != (expected_status != 0):
                        mismatch += 1
                        mismatch_counts[seq] = mismatch_counts.get(seq, 0) + 1
                        if len(examples) < 10:
                            examples.append([seq, int(row["step"]), status, expected_status])
                        if index and mismatch_counts[seq] == 1:
                            _, dstate, dinput, doutput, dstep, _ = self.variants[0]
                            probe_state = dstate(state.position_m, state.velocity_m_s,
                                                 state.regularizer_m, state.previous_command_m)
                            probe_input = dinput(*(getattr(item, n) for n in (
                                "raw_m", "stroke_mm", "pulley_radius_mm", "motor_speed_limit_rad_s",
                                "motor_acceleration_limit_rad_s2", "actuator_tau_s", "regularizer_tau_s",
                                "sample_time_s", "ramp_time_s", "margin",
                            )), item.mode, item.raw_available)
                            probe_output = doutput()
                            probe_status = dstep(ctypes.byref(probe_state), ctypes.byref(probe_input),
                                                 ctypes.byref(probe_output))
                            same_state_probes.append([seq, int(row["step"]), status, probe_status])
                    if status != 0:
                        self.assertEqual(bytes(state), before)
                        self.assertEqual(bytes(out), bytes(output_type()))
                        continue
                    if expected_status:
                        continue
                    actual = (out.command_mm, out.lambda_, out.peak_stroke_mm,
                              out.peak_motor_speed_rad_s, out.peak_acceleration_m_s2,
                              state.position_m, state.velocity_m_s,
                              state.regularizer_m, state.previous_command_m)
                    expected = [float(row[prefix + name]) for name in names]
                    if (out.lambda_ < 1) != (expected[1] < 1):
                        branches += 1
                        branch_examples.append([seq, int(row["step"]), float(row["raw"]),
                                                out.lambda_, expected[1],
                                                out.peak_acceleration_m_s2,
                                                float(row[prefix + "peak_a"])])
                    state_mismatch += bool(out.fallback_feasible) != bool(int(float(row[prefix + "fallback"])))
                    for name, value, reference in zip(names, actual, expected):
                        errors[name].append(value - reference)
                        if abs(reference) > 1e-10:
                            rel = (value - reference) / reference
                            relative[name].append(rel)
                            if name == "lambda" and abs(rel) > worst_relative_lambda[0]:
                                worst_relative_lambda = (abs(rel), [seq, int(row["step"]), value, reference])
                    if seq <= 4 and not index:
                        for name, value in zip(names[:5], actual[:5]):
                            archive[name].append(value - float(row["archive_" + name]))
            summary = {"precision": "float" if index else "double",
                       "status_mismatches": mismatch, "branch_mismatches": branches,
                       "fallback_mismatches": state_mismatch, "status_counts": status_counts,
                       "errors": {k: stats(v) for k, v in errors.items()},
                       "relative": {k: stats(v) for k, v in relative.items() if v},
                       "archived": {k: stats(v) for k, v in archive.items() if v},
                       "mismatch_examples": examples, "mismatches_by_sequence": mismatch_counts,
                       "branch_examples": branch_examples, "worst_relative_lambda": worst_relative_lambda,
                       "same_float_state_double_probes": same_state_probes}
            print("\nGovernor comparison:", json.dumps(summary, sort_keys=True))
            results.append(summary)
        double = results[0]
        self.assertEqual(double["status_mismatches"], 0)
        self.assertEqual(double["branch_mismatches"], 0)
        self.assertEqual(double["fallback_mismatches"], 0)
        self.assertLess(double["errors"]["command"]["max_abs"], 1e-9)
        self.assertLess(double["errors"]["lambda"]["max_abs"], 1e-8)
        self.assertLess(double["errors"]["peak_a"]["max_abs"], 1e-9)

    def test_reset_assertions_and_candidate_policies(self) -> None:
        _, state_type, input_type, output_type, step, init = self.variants[0]
        state = state_type()
        item = input_type(0.005, 7.5, 6.366197723675814, 20, 314.15926535897927,
                          0.02, 0.0001, 0.005, 1, 0.98, 5, True)
        out = output_type()
        self.assertEqual(step(ctypes.byref(state), ctypes.byref(item), ctypes.byref(out)), 0)
        self.assertNotEqual(state.previous_command_m, 0)
        before = bytes(state)
        item.stroke_mm = 0
        self.assertEqual(step(ctypes.byref(state), ctypes.byref(item), ctypes.byref(out)), 4)
        self.assertEqual(bytes(state), before)
        item.mode = 0
        item.raw_m = math.nan
        self.assertEqual(step(ctypes.byref(state), ctypes.byref(item), ctypes.byref(out)), 0)
        self.assertEqual(bytes(state), bytes(state_type()))
        self.assertEqual(out.lambda_, 1)
        self.assertTrue(out.fallback_feasible)
        item.mode = 5
        item.stroke_mm = 7.5
        item.raw_m = 0
        item.raw_available = False
        self.assertEqual(step(ctypes.byref(state), ctypes.byref(item), ctypes.byref(out)), 8)
        self.assertEqual(bytes(state), bytes(state_type()))
        item.raw_available = True
        item.raw_m = math.nan
        self.assertEqual(step(ctypes.byref(state), ctypes.byref(item), ctypes.byref(out)), 9)
        self.assertEqual(bytes(state), bytes(state_type()))
        self.assertEqual(step(None, ctypes.byref(item), ctypes.byref(out)), 1)
        self.assertEqual(bytes(out), bytes(output_type()))
        self.assertEqual(step(ctypes.byref(state), ctypes.byref(item), None), 1)
        init(ctypes.byref(state))

    def test_reference_assertion_categories(self) -> None:
        expected = {3: 2, 4: 3, 6: 4, 7: 6, 8: 5}
        with (HERE / "matlab_reference.csv").open(newline="", encoding="utf-8") as f:
            rows = [r for r in csv.DictReader(f) if int(r["sequence"]) == 5]
        self.assertEqual(len(rows), 10)
        for index, (_, state_type, input_type, output_type, step, init) in enumerate(self.variants):
            state = state_type()
            init(ctypes.byref(state))
            for row in rows:
                n = int(row["step"])
                item = input_type(*(float(row[k]) for k in (
                    "raw", "stroke", "radius", "speed_limit", "accel_limit",
                    "tau_a", "tau_r", "sample_time", "ramp_time", "margin",
                )), int(float(row["mode"])), True)
                out = output_type()
                actual = step(ctypes.byref(state), ctypes.byref(item), ctypes.byref(out))
                wanted = expected.get(n, 0)
                if index == 1 and n == 4:
                    wanted = 0
                self.assertEqual(actual, wanted, (index, n))

    def test_archived_waveform_interface(self) -> None:
        library, state_type, input_type, output_type, step, _ = self.variants[0]
        generate = library.fourier_command_evaluate
        generate.argtypes = [ctypes.POINTER(waveform.Input), ctypes.POINTER(waveform.Output)]
        generate.restype = ctypes.c_int
        reference = {}
        previous = {}
        with (HERE / "matlab_reference.csv").open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                seq, index = int(row["sequence"]), int(row["step"])
                if seq > 4:
                    continue
                reference[seq, index] = row
                if index == 1:
                    previous[seq, index] = (0, 0, 0, 0)
                else:
                    last = reference[seq, index - 1]
                    previous[seq, index] = tuple(float(last[n]) for n in
                                                  ("state_z", "state_v", "state_r", "state_prev"))
        raw_errors = []
        command_errors = []
        unavailable = branches = 0
        source_map = {3: 1, 1: 2, 7: 3, 5: 4}
        with (ROOT / "validation" / "fourier_command" / "matlab_reference.csv").open(
            newline="", encoding="utf-8"
        ) as f:
            for row in csv.DictReader(f):
                source, index = int(row["source"]), int(row["source_row"])
                if source not in source_map or index > 600:
                    continue
                seq = source_map[source]
                ref = reference[seq, index]
                state = state_type(*previous[seq, index])
                win = waveform.input_for(row)
                wout = waveform.Output()
                wstatus = generate(ctypes.byref(win), ctypes.byref(wout))
                item = input_type(*(float(ref[n]) for n in (
                    "raw", "stroke", "radius", "speed_limit", "accel_limit",
                    "tau_a", "tau_r", "sample_time", "ramp_time", "margin",
                )), int(float(ref["mode"])), wstatus == 0)
                out = output_type()
                before = bytes(state)
                if wstatus:
                    self.assertEqual(step(ctypes.byref(state), ctypes.byref(item), ctypes.byref(out)), 8)
                    self.assertEqual(bytes(state), before)
                    self.assertEqual(float(ref["raw"]), 0)
                    unavailable += 1
                    continue
                item.raw_m = wout.raw_m
                status = step(ctypes.byref(state), ctypes.byref(item), ctypes.byref(out))
                self.assertEqual(status, 0)
                raw_errors.append(item.raw_m - float(ref["raw"]))
                command_errors.append(out.command_mm - float(ref["command"]))
                branches += (out.lambda_ < 1) != (float(ref["lambda"]) < 1)
        print("\nArchived Stage 5 to governor interface:", json.dumps(
            {"raw_error_m": stats(raw_errors), "governed_error_mm": stats(command_errors),
             "unavailable_samples": unavailable, "branch_mismatches": branches}, sort_keys=True))
        self.assertGreater(len(raw_errors), 0)
        self.assertGreater(unavailable, 0)
        self.assertEqual(branches, 0)
        self.assertLess(max(map(abs, raw_errors)), 2e-8)
        self.assertLess(max(map(abs, command_errors)), 2e-5)

    def test_determinism(self) -> None:
        for _, state_type, input_type, output_type, step, init in self.variants:
            sequences = []
            for _ in range(2):
                state = state_type()
                init(ctypes.byref(state))
                samples = []
                for raw in (0, 0.002, 0.005, -0.003, -0.008, 0, 0.003):
                    item = input_type(raw, 7.5, 6.366197723675814, 20, 314.15926535897927,
                                      0.02, 0.0001, 0.005, 1, 0.98, 5, True)
                    out = output_type()
                    status = step(ctypes.byref(state), ctypes.byref(item), ctypes.byref(out))
                    samples.append((status, bytes(state), bytes(out)))
                sequences.append(samples)
            self.assertEqual(sequences[0], sequences[1])

    def test_fast_math_rejected(self) -> None:
        compiler = os.environ.get("CC", str(DEFAULT_COMPILER))
        result = subprocess.run(
            [compiler, "-std=c11", "-ffast-math", "-c", str(SOURCE / "predictive_governor.c"),
             "-o", str(Path(self.temp.name) / "unsafe.o")],
            env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
        )
        self.assertNotEqual(result.returncode, 0)


if __name__ == "__main__":
    unittest.main()
