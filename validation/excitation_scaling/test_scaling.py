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
HERE = Path(__file__).resolve().parent
SCALING = ROOT / "lib" / "excitation_scaling" / "src"
COMPENSATION = ROOT / "lib" / "actuator_compensation" / "src"
SCHEDULER = ROOT / "lib" / "fourier_scheduler" / "src"
ARCHIVED = (ROOT.parent.parent / "Thesis" / "03_MATLAB" / "Validation" / "Results"
            / "PracticalFourierScheduler_20261212_212034_649" / "interpolation_checks.csv")
ARCHIVED_HASH = "311142e5556d8f4abc037c74250c0faf7ede66eab55373f342effe8156ce72da"
DEFAULT_COMPILER = Path(
    r"C:\ProgramData\MATLAB\SupportPackages\R2026b"
    r"\3P.instrset\mingw_w64.instrset\bin\gcc.exe"
)

OK, PLL_INVALID, INVALID_FREQUENCY, INVALID_MODE, INVALID_STROKE, \
    COEFFICIENTS_UNAVAILABLE, COMPENSATION_UNAVAILABLE, INVALID_COEFFICIENTS, \
    INVALID_COMPENSATION, INVALID_PARAMETERS, OVERFLOW, INVALID_ARGUMENT = range(12)
NOMINAL_RADIUS = 6.366197723675814
NOMINAL_SPEED = 20.0
NOMINAL_ACCELERATION = 314.15926535897927
NOMINAL_MARGIN = 0.98


class ScalingInput(ctypes.Structure):
    _fields_ = [
        ("coefficients_mm", ctypes.c_float * 5),
        ("compensated_real_m", ctypes.c_float * 5),
        ("compensated_imag_m", ctypes.c_float * 5),
        ("frequency_rad_s", ctypes.c_float),
        ("stroke_mm", ctypes.c_float),
        ("pulley_radius_mm", ctypes.c_float),
        ("motor_speed_limit_rad_s", ctypes.c_float),
        ("motor_acceleration_limit_rad_s2", ctypes.c_float),
        ("actuator_tau_s", ctypes.c_float),
        ("regularizer_tau_s", ctypes.c_float),
        ("margin", ctypes.c_float),
        ("mode", ctypes.c_int),
        ("pll_valid", ctypes.c_bool),
        ("coefficients_available", ctypes.c_bool),
        ("compensation_available", ctypes.c_bool),
    ]


class ScalingOutput(ctypes.Structure):
    _fields_ = [("gain", ctypes.c_float), ("bounds", ctypes.c_float * 4),
                ("limits", ctypes.c_float * 4)]


class CompensationInput(ctypes.Structure):
    _fields_ = [("coefficients_mm", ctypes.c_float * 5), ("frequency_rad_s", ctypes.c_float),
                ("stroke_mm", ctypes.c_float), ("actuator_tau_s", ctypes.c_float),
                ("regularizer_tau_s", ctypes.c_float), ("mode", ctypes.c_int),
                ("pll_valid", ctypes.c_bool), ("coefficients_available", ctypes.c_bool)]


class Complex(ctypes.Structure):
    _fields_ = [("real_m", ctypes.c_float), ("imag_m", ctypes.c_float)]


class CompensationOutput(ctypes.Structure):
    _fields_ = [("coefficients_m", Complex * 5)]


class SchedulerOutput(ctypes.Structure):
    _fields_ = [("coefficients_mm", ctypes.c_double * 5),
                ("amplitude_clamped", ctypes.c_bool)]


def f32(value: float) -> float:
    return ctypes.c_float(value).value


def make_case(**updates: object) -> ScalingInput:
    item = ScalingInput((ctypes.c_float * 5)(1, -0.5, 0.25, 0, 0),
                        (ctypes.c_float * 5)(0.001, -0.0005, 0.00025, 0, 0),
                        (ctypes.c_float * 5)(0, 0, 0, 0, 0), 5.5, 7.5,
                        NOMINAL_RADIUS, NOMINAL_SPEED, NOMINAL_ACCELERATION,
                        0.02, 0.0001, NOMINAL_MARGIN, 5, True, True, True)
    for key, value in updates.items():
        setattr(item, key, value)
    return item


def branch(bounds: list[float], limits: list[float], margin: float, single: bool) -> int:
    values = [1.0]
    for bound, limit in zip(bounds, limits):
        if bound <= 0:
            values.append(math.inf)
        elif single:
            values.append(f32(f32(margin * limit) / bound))
        else:
            values.append(margin * limit / bound)
    return min(range(5), key=values.__getitem__)


class ScalingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.compiler = Path(os.environ.get("CC", str(DEFAULT_COMPILER)))
        if not cls.compiler.is_file():
            raise RuntimeError(f"Existing C compiler not found: {cls.compiler}")
        cls.temp = tempfile.TemporaryDirectory(prefix="excitation-scaling-")
        dll = Path(cls.temp.name) / "scaling.dll"
        cls.env = os.environ.copy()
        cls.env["PATH"] = str(cls.compiler.parent) + os.pathsep + cls.env.get("PATH", "")
        subprocess.run(
            [str(cls.compiler), "-std=c11", "-O0", "-fno-fast-math", "-ffp-contract=off",
             "-Wall", "-Wextra", "-Werror", "-pedantic", "-shared",
             str(SCALING / "excitation_scaling.c"),
             str(COMPENSATION / "actuator_compensation.c"),
             str(SCHEDULER / "fourier_scheduler.c"), "-o", str(dll), "-lm"],
            env=cls.env, check=True,
        )
        cls.library = ctypes.CDLL(str(dll))
        cls.scale = cls.library.excitation_scaling_evaluate
        cls.scale.argtypes = [ctypes.POINTER(ScalingInput), ctypes.POINTER(ScalingOutput)]
        cls.scale.restype = ctypes.c_int
        cls.compensate = cls.library.actuator_compensation_evaluate
        cls.compensate.argtypes = [ctypes.POINTER(CompensationInput),
                                   ctypes.POINTER(CompensationOutput)]
        cls.compensate.restype = ctypes.c_int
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

    def evaluate(self, item: ScalingInput) -> tuple[int, ScalingOutput]:
        output = ScalingOutput(9, (ctypes.c_float * 4)(9, 9, 9, 9),
                               (ctypes.c_float * 4)(9, 9, 9, 9))
        status = self.scale(ctypes.byref(item), ctypes.byref(output))
        return status, output

    def compensate_case(self, item: ScalingInput) -> tuple[int, CompensationOutput]:
        source = CompensationInput(
            item.coefficients_mm, item.frequency_rad_s, item.stroke_mm,
            item.actuator_tau_s, item.regularizer_tau_s, item.mode,
            item.pll_valid, item.coefficients_available,
        )
        result = CompensationOutput()
        status = self.compensate(ctypes.byref(source), ctypes.byref(result))
        return status, result

    def apply_compensation(self, item: ScalingInput) -> int:
        status, result = self.compensate_case(item)
        item.compensation_available = status == 0
        for i, value in enumerate(result.coefficients_m):
            item.compensated_real_m[i] = value.real_m
            item.compensated_imag_m[i] = value.imag_m
        return status

    def test_reference_and_candidate_input_policies(self) -> None:
        cases = [
            (make_case(pll_valid=False), PLL_INVALID),
            (make_case(frequency_rad_s=math.nan), INVALID_FREQUENCY),
            (make_case(frequency_rad_s=math.inf), INVALID_FREQUENCY),
            (make_case(frequency_rad_s=2 - 2**-23), INVALID_FREQUENCY),
            (make_case(frequency_rad_s=12 + 2**-20), INVALID_FREQUENCY),
            (make_case(mode=4), INVALID_MODE),
            (make_case(stroke_mm=1e-6), INVALID_STROKE),
            (make_case(stroke_mm=math.nan), INVALID_STROKE),
            (make_case(stroke_mm=30 + 2**-19), INVALID_STROKE),
            (make_case(coefficients_available=False), COEFFICIENTS_UNAVAILABLE),
            (make_case(compensation_available=False), COMPENSATION_UNAVAILABLE),
            (make_case(margin=0), INVALID_PARAMETERS),
            (make_case(margin=1.01), INVALID_PARAMETERS),
            (make_case(pulley_radius_mm=math.inf), INVALID_PARAMETERS),
            (make_case(motor_speed_limit_rad_s=0), INVALID_PARAMETERS),
            (make_case(motor_acceleration_limit_rad_s2=-1), INVALID_PARAMETERS),
            (make_case(actuator_tau_s=math.nan), INVALID_PARAMETERS),
            (make_case(regularizer_tau_s=0), INVALID_PARAMETERS),
            (make_case(actuator_tau_s=3.4028234e38), OVERFLOW),
        ]
        bad_c = make_case()
        bad_c.coefficients_mm[2] = math.nan
        cases.append((bad_c, INVALID_COEFFICIENTS))
        bad_u = make_case()
        bad_u.compensated_imag_m[4] = math.inf
        cases.append((bad_u, INVALID_COMPENSATION))
        for item, expected in cases:
            with self.subTest(expected=expected):
                status, output = self.evaluate(item)
                self.assertEqual(status, expected)
                self.assertEqual(bytes(output), bytes(ScalingOutput()))
        output = ScalingOutput(9)
        self.assertEqual(self.scale(None, ctypes.byref(output)), INVALID_ARGUMENT)
        self.assertEqual(bytes(output), bytes(ScalingOutput()))
        item = make_case()
        self.assertEqual(self.scale(ctypes.byref(item), None), INVALID_ARGUMENT)

    def test_zero_and_near_zero_reference_behavior(self) -> None:
        zero = (ctypes.c_float * 5)(0, 0, 0, 0, 0)
        for magnitude in (0.0, 1e-30, 1e-40):
            item = make_case(coefficients_mm=(ctypes.c_float * 5)(magnitude, 0, 0, 0, 0),
                             compensated_real_m=zero, compensated_imag_m=zero)
            self.assertEqual(self.apply_compensation(item), 0)
            status, result = self.evaluate(item)
            self.assertEqual(status, OK)
            self.assertEqual(result.gain, 1.0)
            self.assertTrue(all(math.isfinite(v) for v in result.bounds))

    def test_mode_three_uses_all_supplied_harmonics(self) -> None:
        item = make_case(
            mode=3,
            coefficients_mm=(ctypes.c_float * 5)(1, -0.5, 0.25, 0.125, -0.0625),
        )
        self.assertEqual(self.apply_compensation(item), 0)
        status3, mode3 = self.evaluate(item)
        item.mode = 5
        status5, mode5 = self.evaluate(item)
        self.assertEqual((status3, status5), (OK, OK))
        self.assertEqual(bytes(mode3), bytes(mode5))

    def test_status_and_configuration_propagation(self) -> None:
        for amplitude, available, stroke, mode, expected in [
            (0.5, False, 7.5, 3, 2), (math.nan, True, 7.5, 3, 3),
            (0.5, True, -1, 3, 4), (0.5, True, 0, 3, 5),
            (0.5, True, 7.5, 4, 6), (0, True, 7.5, 5, 1),
            (0.5, True, 7.5, 5, 0),
        ]:
            scheduled = SchedulerOutput()
            status = self.schedule(amplitude, available, stroke, mode, ctypes.byref(scheduled))
            self.assertEqual(status, expected)
            usable = status in (0, 1)
            item = make_case(coefficients_available=usable)
            if usable:
                self.assertEqual(bool(scheduled.amplitude_clamped), status == 1)
                self.assertTrue(all(math.isfinite(value) and math.isfinite(f32(value))
                                    for value in scheduled.coefficients_mm))
                item.coefficients_mm = (ctypes.c_float * 5)(*scheduled.coefficients_mm)
                self.assertEqual(self.apply_compensation(item), 0)
            result, _ = self.evaluate(item)
            self.assertEqual(result, OK if usable else COEFFICIENTS_UNAVAILABLE)
        item = make_case(compensation_available=False)
        self.assertEqual(self.evaluate(item)[0], COMPENSATION_UNAVAILABLE)
        item = make_case(regularizer_tau_s=-1)
        self.assertNotEqual(self.apply_compensation(item), 0)
        self.assertFalse(item.compensation_available)
        self.assertEqual(self.evaluate(item)[0], COMPENSATION_UNAVAILABLE)

    def test_chart_reference_and_complete_offline_pipeline(self) -> None:
        errors: dict[str, list[float]] = {
            "pipeline_gain": [], "pipeline_qgain": [], "direct_qgain": [],
            "pipeline_gain_relative": [], "compensation_qcomplex_m": [],
        }
        for k in range(1, 5):
            errors[f"bound{k}"] = []
            errors[f"qbound{k}"] = []
            errors[f"limit{k}"] = []
            errors[f"qlimit{k}"] = []
            errors[f"bound{k}_relative"] = []
            errors[f"limit{k}_relative"] = []
        branches: dict[str, int] = {}
        branch_examples: list[dict[str, object]] = []
        simultaneous_constraints_verified = False
        near_stroke_boundary: dict[str, float] = {}
        original_gate_mismatches = 0
        chart_gate_mismatches = 0
        cases = 0
        synthetic = 0
        with (HERE / "matlab_reference.csv").open(newline="", encoding="ascii") as stream:
            for row in csv.DictReader(stream):
                cases += 1
                origin = int(row["origin"])
                mode = int(row["mode"])
                stroke = float(row["stroke_mm"])
                w = float(row["frequency_rad_s"])
                valid = bool(int(row["valid"]))
                coeff = [float(row[f"c{n}"]) for n in (1, 3, 5, 7, 9)]
                available = True
                if origin in (-1, 0):
                    scheduled = SchedulerOutput()
                    scheduler_status = self.schedule(float(row["amplitude_rad"]), True, stroke,
                                                     mode, ctypes.byref(scheduled))
                    available = scheduler_status in (0, 1)
                    self.assertEqual(scheduler_status, 5 if stroke <= 1e-6 else
                                     int(row["scheduler_clamped"]))
                    self.assertEqual(bool(scheduled.amplitude_clamped),
                                     bool(int(row["scheduler_clamped"])))
                    for actual, expected in zip(scheduled.coefficients_mm, coeff):
                        self.assertLessEqual(abs(actual - expected), 1e-12)
                    coeff = list(scheduled.coefficients_mm)
                if origin == -2:
                    synthetic += 1
                self.assertTrue(all(math.isfinite(v) and math.isfinite(f32(v)) for v in coeff))
                item = make_case(
                    coefficients_mm=(ctypes.c_float * 5)(*coeff), frequency_rad_s=w,
                    stroke_mm=stroke, mode=mode, pll_valid=valid,
                    coefficients_available=available, actuator_tau_s=float(row["tauA_s"]),
                    regularizer_tau_s=float(row["tauR_s"]),
                )
                comp_status = self.apply_compensation(item)
                for i, n in enumerate((1, 3, 5, 7, 9)):
                    actual_u = complex(item.compensated_real_m[i], item.compensated_imag_m[i])
                    matlab_u = complex(float(row[f"ure{n}"]), float(row[f"uim{n}"]))
                    errors["compensation_qcomplex_m"].append(abs(actual_u - matlab_u))
                status, result = self.evaluate(item)
                expected_status = (
                    PLL_INVALID if not valid else
                    INVALID_FREQUENCY if not math.isfinite(item.frequency_rad_s) or
                    not 2 <= item.frequency_rad_s <= 12 else
                    INVALID_MODE if mode not in (3, 5) else
                    INVALID_STROKE if not math.isfinite(item.stroke_mm) or
                    item.stroke_mm <= f32(1e-6) or item.stroke_mm > 30 else
                    COEFFICIENTS_UNAVAILABLE if not available else OK
                )
                if status != expected_status:
                    chart_gate_mismatches += 1
                self.assertEqual(status, expected_status)
                if status == OK:
                    self.assertEqual(comp_status, 0)
                repeat_status, repeat = self.evaluate(item)
                self.assertEqual(repeat_status, status)
                self.assertEqual(bytes(repeat), bytes(result))
                original_valid = valid and math.isfinite(w) and 2 <= w <= 12 and \
                    mode in (3, 5) and math.isfinite(stroke) and 1e-6 < stroke <= 30
                if original_valid != (status == OK):
                    original_gate_mismatches += 1
                    self.assertEqual(origin, -2)
                    self.assertIn(int(row["source_row"]), (4, 5, 6))
                direct = make_case(
                    coefficients_mm=item.coefficients_mm,
                    compensated_real_m=(ctypes.c_float * 5)(
                        *[float(row[f"ure{n}"]) for n in (1, 3, 5, 7, 9)]),
                    compensated_imag_m=(ctypes.c_float * 5)(
                        *[float(row[f"uim{n}"]) for n in (1, 3, 5, 7, 9)]),
                    frequency_rad_s=w, stroke_mm=stroke, mode=mode, pll_valid=valid,
                    coefficients_available=available, compensation_available=comp_status == 0,
                    actuator_tau_s=float(row["tauA_s"]),
                    regularizer_tau_s=float(row["tauR_s"]),
                )
                direct_status, direct_result = self.evaluate(direct)
                self.assertEqual(direct_status, status)
                gain, qgain = float(row["gain"]), float(row["qgain"])
                if origin == -2 and int(row["source_row"]) == 3:
                    qlimit = float(row["qlim3"])
                    self.assertGreater(qlimit, 0)
                    self.assertGreater(result.limits[2], 0)
                    self.assertGreater(qgain, 0)
                    self.assertGreater(result.gain, 0)
                    near_stroke_boundary = {
                        "q_reference_gain": qgain,
                        "c_gain": result.gain,
                        "gain_relative_error": (result.gain - qgain) / qgain,
                        "q_reference_limit_m": qlimit,
                        "c_limit_m": result.limits[2],
                        "limit_relative_error": (result.limits[2] - qlimit) / qlimit,
                    }
                if original_valid == (status == OK):
                    errors["pipeline_gain"].append(result.gain - gain)
                    if abs(gain) > 1e-12:
                        errors["pipeline_gain_relative"].append((result.gain - gain) / gain)
                errors["pipeline_qgain"].append(result.gain - qgain)
                errors["direct_qgain"].append(direct_result.gain - qgain)
                for k in range(1, 5):
                    if original_valid == (status == OK):
                        bound_ref = float(row[f"b{k}"])
                        limit_ref = float(row[f"lim{k}"])
                        bound_delta = result.bounds[k-1] - bound_ref
                        limit_delta = result.limits[k-1] - limit_ref
                        errors[f"bound{k}"].append(bound_delta)
                        errors[f"limit{k}"].append(limit_delta)
                        if abs(bound_ref) > 1e-12:
                            errors[f"bound{k}_relative"].append(bound_delta / bound_ref)
                        if abs(limit_ref) > 1e-12:
                            errors[f"limit{k}_relative"].append(limit_delta / limit_ref)
                    errors[f"qbound{k}"].append(result.bounds[k-1] - float(row[f"qb{k}"]))
                    errors[f"qlimit{k}"].append(result.limits[k-1] - float(row[f"qlim{k}"]))
                if status == OK:
                    actual_branch = branch(list(result.bounds), list(result.limits), item.margin, True)
                    reference_bounds = [float(row[f"qb{k}"]) for k in range(1, 5)]
                    reference_limits = [float(row[f"qlim{k}"]) for k in range(1, 5)]
                    reference_branch = branch(reference_bounds, reference_limits,
                                              f32(NOMINAL_MARGIN), False)
                    branches[str(actual_branch)] = branches.get(str(actual_branch), 0) + 1
                    if actual_branch != reference_branch:
                        choices = [1.0] + [
                            f32(NOMINAL_MARGIN) * limit / bound if bound > 0 else math.inf
                            for bound, limit in zip(reference_bounds, reference_limits)
                        ]
                        ordered = sorted(choices)
                        reference_gap = ordered[1] - ordered[0]
                        self.assertLess(reference_gap, 1e-6)
                        self.assertLess(abs(result.gain - qgain), 1e-6)
                        branch_examples.append({"origin": origin, "row": int(row["source_row"]),
                                                "c_branch": actual_branch,
                                                "reference_branch": reference_branch,
                                                "gain_difference": result.gain - qgain,
                                                "reference_candidate_gap": reference_gap})
                    if origin == -2 and int(row["source_row"]) == 8:
                        original_bounds = [float(row[f"b{k}"]) for k in range(1, 5)]
                        original_limits = [float(row[f"lim{k}"]) for k in range(1, 5)]
                        ratios = [NOMINAL_MARGIN * limit / bound for bound, limit
                                  in zip(original_bounds, original_limits)]
                        self.assertAlmostEqual(ratios[1], ratios[2], delta=1e-12)
                        self.assertLess(ratios[1], min(1.0, ratios[0], ratios[3]))
                        simultaneous_constraints_verified = True
        self.assertEqual(cases, 10204)
        self.assertEqual(synthetic, 12)
        self.assertEqual(original_gate_mismatches, 3)
        self.assertEqual(chart_gate_mismatches, 0)
        self.assertTrue(simultaneous_constraints_verified)
        self.assertTrue(near_stroke_boundary)
        metrics = {}
        for name, values in errors.items():
            self.assertTrue(values, name)
            metrics[name] = {"max_abs": max(map(abs, values)),
                             "rms": math.sqrt(math.fsum(v*v for v in values) / len(values)),
                             "min_signed": min(values), "max_signed": max(values),
                             "count": len(values)}
        # Provisional software-regression gates, not validated safety limits.
        self.assertLess(metrics["pipeline_qgain"]["max_abs"], 2e-6)
        self.assertLess(metrics["pipeline_gain"]["max_abs"], 2e-6)
        self.assertLess(metrics["direct_qgain"]["max_abs"], 2e-6)
        self.assertLess(metrics["compensation_qcomplex_m"]["max_abs"], 1e-7)
        for k, tolerance in enumerate((2e-8, 5e-7, 2e-8, 1e-5), 1):
            self.assertLess(metrics[f"bound{k}"]["max_abs"], tolerance)
            self.assertLess(metrics[f"qbound{k}"]["max_abs"], tolerance)
            self.assertLess(metrics[f"limit{k}"]["max_abs"], 3e-8)
            self.assertLess(metrics[f"qlimit{k}"]["max_abs"], 3e-8)
        print("\nChart comparison:", json.dumps({
            "cases": cases, "binary64_to_binary32_gate_mismatches": original_gate_mismatches,
            "float_domain_gate_mismatches": chart_gate_mismatches, "c_branches": branches,
            "simultaneous_active_constraints_verified": simultaneous_constraints_verified,
            "near_stroke_boundary": near_stroke_boundary,
            "branch_mismatches": len(branch_examples), "branch_examples": branch_examples[:12],
            "errors": metrics,
        }, sort_keys=True))

    def test_archived_scheduler_validation_scales(self) -> None:
        self.assertEqual(hashlib.sha256(ARCHIVED.read_bytes()).hexdigest(), ARCHIVED_HASH)
        differences = []
        relative = []
        with ARCHIVED.open(newline="", encoding="utf-8-sig") as stream:
            for row in csv.DictReader(stream):
                mode = int(row["Waveform"][2:])
                stroke = float(row["ExcitationAmplitude_mm"])
                scheduled = SchedulerOutput()
                schedule_status = self.schedule(float(row["EstimatedAmplitude_rad"]), True,
                                                stroke, mode, ctypes.byref(scheduled))
                available = schedule_status in (0, 1)
                self.assertEqual(schedule_status, 5 if stroke == 0 else
                                 int(row["AmplitudeClamped"]))
                item = make_case(
                    coefficients_mm=(ctypes.c_float * 5)(*scheduled.coefficients_mm),
                    frequency_rad_s=float(row["Frequency_rad_s"]), stroke_mm=stroke,
                    mode=mode, coefficients_available=available,
                )
                self.apply_compensation(item)
                status, result = self.evaluate(item)
                self.assertEqual(status, INVALID_STROKE if stroke == 0 else OK)
                reference = float(row["Scale"])
                delta = result.gain - reference
                differences.append(delta)
                if abs(reference) > 1e-12:
                    relative.append(delta / reference)
        self.assertEqual(len(differences), 13440)
        maximum = max(map(abs, differences))
        self.assertLess(maximum, 2e-6)
        print("\nArchived scale comparison:", json.dumps({
            "cases": len(differences), "max_abs": maximum,
            "min_signed": min(differences), "max_signed": max(differences),
            "rms": math.sqrt(math.fsum(x*x for x in differences) / len(differences)),
            "max_relative": max(map(abs, relative)),
            "relative_rms": math.sqrt(math.fsum(x*x for x in relative) / len(relative)),
        }, sort_keys=True))

    def test_fast_math_build_is_rejected(self) -> None:
        target = Path(self.temp.name) / "fast-math.o"
        result = subprocess.run(
            [str(self.compiler), "-std=c11", "-ffast-math", "-c",
             str(SCALING / "excitation_scaling.c"), "-o", str(target)],
            capture_output=True, text=True, env=self.env,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("requires nonfinite-input checks", result.stderr)


if __name__ == "__main__":
    unittest.main()
