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
sys.path.insert(0, str(ROOT / "validation" / "excitation_scaling"))
import test_scaling as prior

SOURCE = ROOT / "lib" / "fourier_command" / "src"
OK, INVALID_MODE, DISABLED, PLL_INVALID, INVALID_ESTIMATE, UNAVAILABLE, \
    INVALID_INPUT, OVERFLOW, INVALID_ARGUMENT = range(9)


class Input(ctypes.Structure):
    _fields_ = [
        ("real_m", ctypes.c_float * 5), ("imag_m", ctypes.c_float * 5),
        ("amplitude_rad", ctypes.c_float), ("phase_rad", ctypes.c_float),
        ("frequency_rad_s", ctypes.c_float), ("elapsed_s", ctypes.c_float),
        ("excitation_gain", ctypes.c_float), ("stroke_mm", ctypes.c_float),
        ("ramp_time_s", ctypes.c_float), ("mode", ctypes.c_int),
        ("pll_valid", ctypes.c_bool), ("coefficients_available", ctypes.c_bool),
        ("gain_available", ctypes.c_bool),
    ]


class Output(ctypes.Structure):
    _fields_ = [("raw_m", ctypes.c_float), ("ramp", ctypes.c_float)]


def input_for(row: dict[str, str]) -> Input:
    f = lambda name: float(row[name])
    return Input(
        (ctypes.c_float * 5)(*(f("re" + n) for n in ("1", "3", "5", "7", "9"))),
        (ctypes.c_float * 5)(*(f("im" + n) for n in ("1", "3", "5", "7", "9"))),
        f("amplitude"), f("phase"), f("frequency"), f("elapsed"), f("qgain"),
        f("stroke"), f("ramp_time"), int(f("mode")), bool(int(f("valid"))), True, True,
    )


def statistics(values: list[float]) -> dict[str, float | int]:
    return {"count": len(values), "max_abs": max(map(abs, values)),
            "rms": math.sqrt(math.fsum(x*x for x in values) / len(values))}


class FourierCommandTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.temp = tempfile.TemporaryDirectory(prefix="fourier-command-")
        compiler = Path(os.environ.get("CC", str(prior.DEFAULT_COMPILER)))
        cls.env = os.environ.copy()
        cls.env["PATH"] = str(compiler.parent) + os.pathsep + cls.env.get("PATH", "")
        cls.dll = Path(cls.temp.name) / "command.dll"
        subprocess.run(
            [str(compiler), "-std=c11", "-O0", "-fno-fast-math", "-ffp-contract=off",
             "-Wall", "-Wextra", "-Werror", "-pedantic", "-shared",
             str(SOURCE / "fourier_command.c"),
             str(prior.SCALING / "excitation_scaling.c"),
             str(prior.COMPENSATION / "actuator_compensation.c"),
             "-o", str(cls.dll), "-lm"], check=True, env=cls.env,
        )
        cls.lib = ctypes.CDLL(str(cls.dll))
        cls.evaluate = cls.lib.fourier_command_evaluate
        cls.evaluate.argtypes = [ctypes.POINTER(Input), ctypes.POINTER(Output)]
        cls.evaluate.restype = ctypes.c_int
        cls.scale = cls.lib.excitation_scaling_evaluate
        cls.scale.argtypes = [ctypes.POINTER(prior.ScalingInput), ctypes.POINTER(prior.ScalingOutput)]
        cls.scale.restype = ctypes.c_int
        cls.compensate = cls.lib.actuator_compensation_evaluate
        cls.compensate.argtypes = [ctypes.POINTER(prior.CompensationInput),
                                   ctypes.POINTER(prior.CompensationOutput)]
        cls.compensate.restype = ctypes.c_int

    @classmethod
    def tearDownClass(cls) -> None:
        if os.name == "nt":
            import _ctypes
            _ctypes.FreeLibrary(cls.lib._handle)
        cls.temp.cleanup()

    def call(self, item: Input) -> tuple[int, Output]:
        output = Output(9, 9)
        status = self.evaluate(ctypes.byref(item), ctypes.byref(output))
        return status, output

    def test_matlab_chart_and_archived_samples(self) -> None:
        errors: dict[str, list[float]] = {
            "raw_float_inputs": [], "raw_original_inputs": [], "ramp": [],
            "archive_chart": [], "archive_c": [], "relative": [], "large_phase": [],
            "normal_consistent_original": [], "large_phase_original": [],
        }
        gate_mismatches = 0
        original_gate_mismatches = 0
        large_examples = []
        worst_relative = (0.0, None)
        boundary_examples = []
        with (HERE / "matlab_reference.csv").open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                item = input_for(row)
                status, output = self.call(item)
                expected = (item.mode in (3, 5) and item.stroke_mm > prior.f32(1e-6)
                            and item.pll_valid and item.amplitude_rad >= 0
                            and 2 <= item.frequency_rad_s <= 12)
                gate_mismatches += (status == OK) != expected
                original_expected = (item.mode in (3, 5) and float(row["stroke"]) > 1e-6
                                     and item.pll_valid and float(row["amplitude"]) >= 0
                                     and 2 <= float(row["frequency"]) <= 12)
                original_gate_mismatches += (status == OK) != original_expected
                self.assertIn(status, (OK, DISABLED, PLL_INVALID, INVALID_ESTIMATE))
                qraw, raw = float(row["qraw"]), float(row["raw"])
                if original_expected != (status == OK) or abs(float(row["gain"]) - item.excitation_gain) >= 1e-4:
                    boundary_examples.append([int(row["source"]), int(row["source_row"]),
                                              float(row["frequency"]), float(row["stroke"]),
                                              float(row["gain"]), item.excitation_gain, raw, output.raw_m])
                if abs(item.phase_rad) > 100:
                    errors["large_phase"].append(output.raw_m - qraw)
                    errors["large_phase_original"].append(output.raw_m - raw)
                    large_examples.append([float(row["phase"]), item.phase_rad, output.raw_m, qraw, raw])
                else:
                    errors["raw_float_inputs"].append(output.raw_m - qraw)
                    errors["raw_original_inputs"].append(output.raw_m - raw)
                    if abs(qraw) > 1e-8:
                        relative = (output.raw_m - qraw) / qraw
                        errors["relative"].append(relative)
                        if abs(relative) > worst_relative[0]:
                            worst_relative = (abs(relative), [int(row["source"]),
                                              int(row["source_row"]), qraw, output.raw_m])
                    if original_expected == (status == OK) and abs(float(row["gain"]) - item.excitation_gain) < 1e-4:
                        errors["normal_consistent_original"].append(output.raw_m - raw)
                    if int(row["source"]) > 0:
                        archived = float(row["archive_raw"])
                        errors["archive_chart"].append(raw - archived)
                        errors["archive_c"].append(output.raw_m - archived)
                errors["ramp"].append(output.ramp - float(row["qramp"]))
                self.assertEqual(bytes(output), bytes(self.call(item)[1]))
        self.assertEqual(gate_mismatches, 0)
        self.assertEqual(original_gate_mismatches, 4)
        summary = {k: statistics(v) for k, v in errors.items()}
        print("\nFourier chart comparison:", json.dumps(
            {"metrics": summary, "float_gate_mismatches": gate_mismatches,
             "original_gate_mismatches": original_gate_mismatches,
             "large_phase_examples": large_examples, "worst_relative": worst_relative,
             "boundary_examples": boundary_examples}, sort_keys=True))
        self.assertLess(summary["raw_float_inputs"]["max_abs"], 1e-7)
        self.assertLess(summary["ramp"]["max_abs"], 1e-6)

    def test_phase_periodicity_and_ramp_boundaries(self) -> None:
        with (HERE / "matlab_reference.csv").open(newline="", encoding="utf-8") as f:
            cases = {int(r["source_row"]): r for r in csv.DictReader(f) if int(r["source"]) == -1}
        zero = self.call(input_for(cases[1]))[1]
        for index in (2, 3, 4, 5):
            output = self.call(input_for(cases[index]))[1]
            reference_delta = float(cases[index]["qraw"]) - float(cases[1]["qraw"])
            self.assertLess(abs((output.raw_m - zero.raw_m) - reference_delta), 1e-8)
        self.assertEqual(self.call(input_for(cases[9]))[1].ramp, 0)
        self.assertEqual(self.call(input_for(cases[10]))[1].ramp, 0)
        self.assertEqual(self.call(input_for(cases[13]))[1].ramp, 1)
        self.assertEqual(self.call(input_for(cases[14]))[1].ramp, 1)

    def test_upstream_compensation_and_scaling_interface(self) -> None:
        errors = []
        status_counts: dict[int, int] = {}
        with (ROOT / "validation" / "excitation_scaling" / "matlab_reference.csv").open(
            newline="", encoding="utf-8"
        ) as prior_file, (HERE / "matlab_reference.csv").open(
            newline="", encoding="utf-8"
        ) as fixture:
            waveform = csv.DictReader(fixture)
            for old, row in zip(csv.DictReader(prior_file), waveform):
                self.assertEqual(int(row["source"]), 0)
                self.assertEqual(int(row["source_row"]), len(errors) + sum(status_counts.values()) + 1)
                scale = prior.make_case(
                    frequency_rad_s=float(old["frequency_rad_s"]), stroke_mm=float(old["stroke_mm"]),
                    mode=int(old["mode"]), pll_valid=bool(int(old["valid"])),
                    actuator_tau_s=float(old["tauA_s"]), regularizer_tau_s=float(old["tauR_s"]),
                    coefficients_mm=(ctypes.c_float * 5)(*(float(old["c"+n]) for n in ("1","3","5","7","9"))),
                )
                comp_in = prior.CompensationInput(scale.coefficients_mm, scale.frequency_rad_s,
                    scale.stroke_mm, scale.actuator_tau_s, scale.regularizer_tau_s, scale.mode,
                    scale.pll_valid, True)
                comp = prior.CompensationOutput()
                comp_status = self.compensate(ctypes.byref(comp_in), ctypes.byref(comp))
                scale.compensation_available = comp_status == 0
                for i, u in enumerate(comp.coefficients_m):
                    scale.compensated_real_m[i], scale.compensated_imag_m[i] = u.real_m, u.imag_m
                result = prior.ScalingOutput()
                scale_status = self.scale(ctypes.byref(scale), ctypes.byref(result))
                item = input_for(row)
                item.coefficients_available = comp_status == 0
                item.gain_available = scale_status == 0
                item.real_m = scale.compensated_real_m
                item.imag_m = scale.compensated_imag_m
                item.excitation_gain = result.gain
                status, output = self.call(item)
                if scale_status == 0 and comp_status == 0:
                    self.assertEqual(status, OK)
                    errors.append(output.raw_m - float(row["qraw"]))
                else:
                    status_counts[status] = status_counts.get(status, 0) + 1
                    self.assertNotEqual(status, OK)
                    self.assertEqual(bytes(output), bytes(Output()))
        self.assertEqual(len(errors) + sum(status_counts.values()), 10204)
        result = statistics(errors)
        print("\nDisconnected compensation/scaling/waveform:", json.dumps(
            {"errors": result, "rejected_statuses": status_counts}, sort_keys=True))
        self.assertLess(result["max_abs"], 1e-7)

    def test_external_regulation_gain_and_zero_inputs(self) -> None:
        with (HERE / "matlab_reference.csv").open(newline="", encoding="utf-8") as f:
            row = next(r for r in csv.DictReader(f) if int(r["source"]) == -1
                       and int(r["source_row"]) == 13)
        item = input_for(row)
        original = self.call(item)[1]
        item.mode = 3
        self.assertEqual(bytes(original), bytes(self.call(item)[1]))
        item.mode = 5
        item.excitation_gain *= 0.37
        regulated = self.call(item)[1]
        self.assertAlmostEqual(regulated.raw_m, original.raw_m * 0.37, delta=1e-9)
        item.excitation_gain = 0
        self.assertEqual(self.call(item)[1].raw_m, 0)
        item.excitation_gain = 1
        item.real_m = (ctypes.c_float * 5)()
        item.imag_m = (ctypes.c_float * 5)()
        self.assertEqual(self.call(item)[1].raw_m, 0)
        item.stroke_mm = 31
        self.assertEqual(self.call(item)[0], OK)

    def test_gates_and_candidate_policies(self) -> None:
        with (HERE / "matlab_reference.csv").open(newline="", encoding="utf-8") as f:
            row = next(r for r in csv.DictReader(f) if int(r["source"]) == -1)
        for field, value, expected in [
            ("mode", 4, INVALID_MODE), ("stroke_mm", 0, DISABLED),
            ("pll_valid", False, PLL_INVALID), ("phase_rad", math.nan, INVALID_ESTIMATE),
            ("amplitude_rad", -1, INVALID_ESTIMATE), ("frequency_rad_s", math.inf, INVALID_ESTIMATE),
            ("elapsed_s", math.inf, INVALID_ESTIMATE), ("coefficients_available", False, UNAVAILABLE),
            ("gain_available", False, UNAVAILABLE), ("stroke_mm", math.nan, INVALID_INPUT),
            ("ramp_time_s", 0, INVALID_INPUT), ("excitation_gain", math.inf, INVALID_INPUT),
            ("phase_rad", 3.4028234e38, OVERFLOW),
        ]:
            item = input_for(row)
            setattr(item, field, value)
            status, out = self.call(item)
            self.assertEqual(status, expected, field)
            self.assertEqual(bytes(out), bytes(Output()))
        item = input_for(row)
        item.imag_m[4] = math.nan
        self.assertEqual(self.call(item)[0], INVALID_INPUT)
        output = Output(9, 9)
        self.assertEqual(self.evaluate(None, ctypes.byref(output)), INVALID_ARGUMENT)
        self.assertEqual(bytes(output), bytes(Output()))
        self.assertEqual(self.evaluate(ctypes.byref(item), None), INVALID_ARGUMENT)

    def test_fast_math_rejected(self) -> None:
        compiler = os.environ.get("CC", str(prior.DEFAULT_COMPILER))
        result = subprocess.run(
            [compiler, "-std=c11", "-ffast-math", "-c", str(SOURCE / "fourier_command.c"),
             "-o", str(Path(self.temp.name) / "unsafe.o")],
            env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
        )
        self.assertNotEqual(result.returncode, 0)


if __name__ == "__main__":
    unittest.main()
