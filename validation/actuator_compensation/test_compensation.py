from __future__ import annotations

import csv
import ctypes
import hashlib
import json
import math
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LIBRARY = ROOT / "lib" / "actuator_compensation" / "src"
SCHEDULER = ROOT / "lib" / "fourier_scheduler" / "src"
HERE = Path(__file__).resolve().parent
ARCHIVE = (ROOT.parent.parent / "Thesis" / "03_MATLAB" / "Validation" / "Results"
           / "PracticalFourierSimscape_20261212_224026_219")
DEFAULT_COMPILER = Path(
    r"C:\ProgramData\MATLAB\SupportPackages\R2026b"
    r"\3P.instrset\mingw_w64.instrset\bin\gcc.exe"
)

OK, PLL_INVALID, INVALID_FREQUENCY, INVALID_MODE, INVALID_STROKE, UNAVAILABLE, \
    INVALID_COEFFICIENTS, INVALID_PARAMETERS, OVERFLOW, INVALID_ARGUMENT = range(10)


class Input(ctypes.Structure):
    _fields_ = [
        ("coefficients_mm", ctypes.c_float * 5),
        ("frequency_rad_s", ctypes.c_float),
        ("stroke_mm", ctypes.c_float),
        ("actuator_tau_s", ctypes.c_float),
        ("regularizer_tau_s", ctypes.c_float),
        ("mode", ctypes.c_int),
        ("pll_valid", ctypes.c_bool),
        ("coefficients_available", ctypes.c_bool),
    ]


class Complex(ctypes.Structure):
    _fields_ = [("real_m", ctypes.c_float), ("imag_m", ctypes.c_float)]


class Output(ctypes.Structure):
    _fields_ = [("coefficients_m", Complex * 5)]


class SchedulerOutput(ctypes.Structure):
    _fields_ = [("coefficients_mm", ctypes.c_double * 5),
                ("amplitude_clamped", ctypes.c_bool)]


def input_case(**updates: object) -> Input:
    case = Input((ctypes.c_float * 5)(1, -0.5, 0.25, -0.125, 0.0625),
                 5.5, 7.5, 0.02, 0.0001, 5, True, True)
    for key, value in updates.items():
        setattr(case, key, value)
    return case


def f32(value: float) -> float:
    return ctypes.c_float(value).value


class CompensationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.compiler = Path(os.environ.get("CC", str(DEFAULT_COMPILER)))
        if not cls.compiler.is_file():
            raise RuntimeError(f"Existing C compiler not found: {cls.compiler}")
        cls.temp = tempfile.TemporaryDirectory(prefix="actuator-compensation-")
        dll = Path(cls.temp.name) / "compensation.dll"
        cls.env = os.environ.copy()
        cls.env["PATH"] = str(cls.compiler.parent) + os.pathsep + cls.env.get("PATH", "")
        subprocess.run(
            [str(cls.compiler), "-std=c11", "-O0", "-fno-fast-math",
             "-ffp-contract=off", "-Wall", "-Wextra", "-Werror", "-pedantic",
             "-shared", str(LIBRARY / "actuator_compensation.c"),
             str(SCHEDULER / "fourier_scheduler.c"), "-o", str(dll), "-lm"],
            check=True, env=cls.env,
        )
        cls.library = ctypes.CDLL(str(dll))
        cls.evaluate = cls.library.actuator_compensation_evaluate
        cls.evaluate.argtypes = [ctypes.POINTER(Input), ctypes.POINTER(Output)]
        cls.evaluate.restype = ctypes.c_int
        cls.schedule = cls.library.fourier_scheduler_evaluate
        cls.schedule.argtypes = [ctypes.c_double, ctypes.c_bool, ctypes.c_double,
                                 ctypes.c_int, ctypes.POINTER(SchedulerOutput)]
        cls.schedule.restype = ctypes.c_int

    @classmethod
    def tearDownClass(cls) -> None:
        if os.name == "nt":
            import _ctypes
            _ctypes.FreeLibrary(cls.library._handle)
        cls.temp.cleanup()

    def evaluate_case(self, case: Input) -> tuple[int, Output]:
        output = Output((Complex * 5)(*[Complex(9, -9) for _ in range(5)]))
        status = self.evaluate(ctypes.byref(case), ctypes.byref(output))
        return status, output

    def assert_rejected(self, case: Input, expected: int) -> None:
        status, output = self.evaluate_case(case)
        self.assertEqual(status, expected)
        self.assertTrue(all(x.real_m == 0 and x.imag_m == 0
                            for x in output.coefficients_m))

    def test_reference_gates_and_candidate_policies(self) -> None:
        cases = [
            (input_case(pll_valid=False), PLL_INVALID),
            (input_case(frequency_rad_s=math.nan), INVALID_FREQUENCY),
            (input_case(frequency_rad_s=math.inf), INVALID_FREQUENCY),
            (input_case(frequency_rad_s=2 - 2**-23), INVALID_FREQUENCY),
            (input_case(frequency_rad_s=12 + 2**-20), INVALID_FREQUENCY),
            (input_case(mode=4), INVALID_MODE),
            (input_case(stroke_mm=math.nan), INVALID_STROKE),
            (input_case(stroke_mm=math.inf), INVALID_STROKE),
            (input_case(stroke_mm=1e-6), INVALID_STROKE),
            (input_case(stroke_mm=30 + 2**-19), INVALID_STROKE),
            (input_case(coefficients_available=False), UNAVAILABLE),
            (input_case(actuator_tau_s=math.nan), INVALID_PARAMETERS),
            (input_case(actuator_tau_s=0), INVALID_PARAMETERS),
            (input_case(regularizer_tau_s=-0.1), INVALID_PARAMETERS),
            (input_case(regularizer_tau_s=math.inf), INVALID_PARAMETERS),
            (input_case(actuator_tau_s=3.4028234e38), OVERFLOW),
        ]
        for case, expected in cases:
            with self.subTest(expected=expected):
                self.assert_rejected(case, expected)
        for value in (math.nan, math.inf, -math.inf):
            case = input_case()
            case.coefficients_mm[3] = value
            self.assert_rejected(case, INVALID_COEFFICIENTS)
        output = Output((Complex * 5)(*[Complex(9, -9) for _ in range(5)]))
        self.assertEqual(self.evaluate(None, ctypes.byref(output)), INVALID_ARGUMENT)
        self.assertEqual(bytes(output), bytes(Output()))
        case = input_case()
        self.assertEqual(self.evaluate(ctypes.byref(case), None), INVALID_ARGUMENT)
        for w in (2, 12):
            self.assertEqual(self.evaluate_case(input_case(frequency_rad_s=w))[0], OK)
        for z in (f32(1e-6) + 2**-43, 30):
            self.assertEqual(self.evaluate_case(input_case(stroke_mm=z))[0], OK)

    def test_float_boundary_narrowing_is_not_double_domain_validation(self) -> None:
        below = 2.0 - 1e-8
        above = 30.0 + 1e-7
        self.assertLess(below, 2.0)
        self.assertGreater(above, 30.0)
        self.assertEqual(f32(below), 2.0)
        self.assertEqual(f32(above), 30.0)
        self.assertEqual(self.evaluate_case(input_case(frequency_rad_s=below))[0], OK)
        self.assertEqual(self.evaluate_case(input_case(stroke_mm=above))[0], OK)

    def test_signed_coefficients_all_five_and_repeatability(self) -> None:
        case = input_case(mode=3)
        status, first = self.evaluate_case(case)
        self.assertEqual(status, OK)
        self.assertNotEqual(first.coefficients_m[3].real_m, 0)
        self.assertNotEqual(first.coefficients_m[4].imag_m, 0)
        for coefficient, actual in zip(case.coefficients_mm, first.coefficients_m):
            self.assertEqual(math.copysign(1, actual.imag_m), math.copysign(1, coefficient))
        for _ in range(100):
            status, again = self.evaluate_case(case)
            self.assertEqual(status, OK)
            self.assertEqual(bytes(again), bytes(first))
        zero = input_case(coefficients_mm=(ctypes.c_float * 5)(0, 0, 0, 0, 0))
        status, result = self.evaluate_case(zero)
        self.assertEqual(status, OK)
        self.assertTrue(all(x.real_m == 0 and x.imag_m == 0
                            for x in result.coefficients_m))

    def test_scheduler_rejection_and_clamping_propagation_candidate(self) -> None:
        for amplitude, available, stroke, mode, expected_scheduler in [
            (0.5, False, 7.5, 3, 2), (math.nan, True, 7.5, 3, 3),
            (0.5, True, -1, 3, 4), (0.5, True, 0, 3, 5),
            (0.5, True, 7.5, 4, 6), (0.0, True, 7.5, 5, 1),
            (0.5, True, 7.5, 5, 0),
        ]:
            scheduled = SchedulerOutput()
            status = self.schedule(amplitude, available, stroke, mode, ctypes.byref(scheduled))
            self.assertEqual(status, expected_scheduler)
            # Candidate caller policy: accept OK and clamped, retain the clamp
            # warning separately, and never consume coefficients on errors.
            usable = status in (0, 1)
            if usable:
                self.assertEqual(bool(scheduled.amplitude_clamped), status == 1)
                self.assertTrue(all(math.isfinite(x) and math.isfinite(f32(x))
                                    for x in scheduled.coefficients_mm))
            case = input_case(coefficients_available=usable)
            result, _ = self.evaluate_case(case)
            self.assertEqual(result, OK if usable else UNAVAILABLE)

    def test_matlab_reference_and_archived_scheduler_composition(self) -> None:
        errors: dict[str, list[float]] = {
            "component_m": [], "real_m": [], "imag_m": [],
            "complex_m": [], "magnitude_m": [], "phase_deg": [],
            "quantized_component_m": [], "quantized_complex_m": [],
            "quantized_magnitude_m": [], "quantized_phase_deg": [],
        }
        cases = 0
        invalid = 0
        undefined_phases = 0
        archived_origins: set[int] = set()
        scheduler_statuses: set[int] = set()
        time_constant_pairs: set[tuple[float, float]] = set()
        with (HERE / "matlab_reference.csv").open(newline="", encoding="ascii") as f:
            for row in csv.DictReader(f):
                cases += 1
                origin = int(row["origin"])
                mode = int(row["mode"])
                stroke = float(row["stroke_mm"])
                valid = bool(int(row["valid"]))
                coeff = [float(row[f"c{n}"]) for n in (1, 3, 5, 7, 9)]
                available = stroke > 1e-6
                if origin <= 0:
                    scheduled = SchedulerOutput()
                    scheduler_status = self.schedule(
                        float(row["amplitude_rad"]), True, stroke, mode,
                        ctypes.byref(scheduled))
                    scheduler_statuses.add(scheduler_status)
                    self.assertEqual(scheduler_status, 5 if not available else
                                     int(row["scheduler_clamped"]))
                    self.assertEqual(bool(scheduled.amplitude_clamped),
                                     bool(int(row["scheduler_clamped"])))
                    for actual, expected in zip(scheduled.coefficients_mm, coeff):
                        self.assertLessEqual(abs(actual - expected), 1e-12)
                    coeff = list(scheduled.coefficients_mm)
                    if origin == -1:
                        time_constant_pairs.add((round(float(row["tauA_s"]), 9),
                                                 round(float(row["tauR_s"]), 9)))
                else:
                    archived_origins.add(origin)
                self.assertTrue(all(math.isfinite(x) and math.isfinite(f32(x)) for x in coeff))
                case = input_case(
                    coefficients_mm=(ctypes.c_float * 5)(*coeff),
                    frequency_rad_s=float(row["frequency_rad_s"]),
                    stroke_mm=stroke, mode=mode, pll_valid=valid,
                    actuator_tau_s=float(row["tauA_s"]),
                    regularizer_tau_s=float(row["tauR_s"]),
                    coefficients_available=available,
                )
                status, result = self.evaluate_case(case)
                repeat_status, repeat_result = self.evaluate_case(case)
                self.assertEqual(repeat_status, status)
                self.assertEqual(bytes(repeat_result), bytes(result))
                expected_status = PLL_INVALID if not valid else INVALID_STROKE if not available else OK
                self.assertEqual(status, expected_status)
                if status != OK:
                    invalid += 1
                for n, output in zip((1, 3, 5, 7, 9), result.coefficients_m):
                    actual = complex(output.real_m, output.imag_m)
                    ref = complex(float(row[f"re{n}"]), float(row[f"im{n}"]))
                    quantized = complex(float(row[f"qre{n}"]), float(row[f"qim{n}"]))
                    errors["component_m"].extend((actual.real - ref.real, actual.imag - ref.imag))
                    errors["real_m"].append(actual.real - ref.real)
                    errors["imag_m"].append(actual.imag - ref.imag)
                    errors["complex_m"].append(abs(actual - ref))
                    errors["magnitude_m"].append(abs(actual) - abs(ref))
                    errors["quantized_component_m"].extend(
                        (actual.real - quantized.real, actual.imag - quantized.imag))
                    errors["quantized_complex_m"].append(abs(actual - quantized))
                    errors["quantized_magnitude_m"].append(abs(actual) - abs(quantized))
                    if abs(ref) > 1e-12 and abs(actual) > 1e-12:
                        difference = math.atan2(
                            math.sin(math.atan2(actual.imag, actual.real) - math.atan2(ref.imag, ref.real)),
                            math.cos(math.atan2(actual.imag, actual.real) - math.atan2(ref.imag, ref.real)))
                        errors["phase_deg"].append(math.degrees(difference))
                        qdifference = math.atan2(
                            math.sin(math.atan2(actual.imag, actual.real) -
                                     math.atan2(quantized.imag, quantized.real)),
                            math.cos(math.atan2(actual.imag, actual.real) -
                                     math.atan2(quantized.imag, quantized.real)))
                        errors["quantized_phase_deg"].append(math.degrees(qdifference))
                    else:
                        undefined_phases += 1
        self.assertEqual(cases, 10192)
        self.assertEqual(archived_origins, set(range(1, 17)))
        self.assertEqual(scheduler_statuses, {0, 1, 5})
        self.assertEqual(time_constant_pairs, {
            (round(a / 1000, 9), round(r / 1000, 9))
            for a in (1, 2.5, 5, 10, 15, 20, 30, 40)
            for r in (0.025, 0.05, 0.1, 0.2, 0.5)
        })
        metrics = {}
        for name, values in errors.items():
            self.assertTrue(values)
            metrics[name] = {
                "max_abs": max(map(abs, values)),
                "rms": math.sqrt(math.fsum(v * v for v in values) / len(values)),
                "count": len(values),
            }
        # Provisional numerical-regression tolerances, not hardware acceptance limits.
        self.assertLess(metrics["complex_m"]["max_abs"], 1e-7)
        self.assertLess(metrics["phase_deg"]["max_abs"], 1e-4)
        print("\nMATLAB comparison:", json.dumps({
            "cases": cases, "gated_cases": invalid,
            "archived_simulation_cases": 112,
            "time_constant_variation_cases": 480,
            "undefined_or_near_zero_phase_count": undefined_phases,
            "scheduler_statuses": sorted(scheduler_statuses),
            "errors": metrics,
        }, sort_keys=True))

    def test_fast_math_build_is_rejected(self) -> None:
        target = Path(self.temp.name) / "fast-math.o"
        result = subprocess.run(
            [str(self.compiler), "-std=c11", "-ffast-math", "-c",
             str(LIBRARY / "actuator_compensation.c"), "-o", str(target)],
            capture_output=True, text=True, env=self.env,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("requires nonfinite-input checks", result.stderr)

    def test_archived_input_hashes(self) -> None:
        with (HERE / "matlab_reference_sources.csv").open(newline="", encoding="ascii") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(len(rows), 16)
        for row in rows:
            filename = row["filename"]
            self.assertEqual(Path(filename).name, filename)
            actual = hashlib.sha256((ARCHIVE / filename).read_bytes()).hexdigest()
            self.assertEqual(actual, row["sha256"], filename)


if __name__ == "__main__":
    unittest.main()
