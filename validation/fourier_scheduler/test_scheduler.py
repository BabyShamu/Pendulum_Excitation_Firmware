from __future__ import annotations

import bisect
import csv
import ctypes
import hashlib
import math
import os
import random
import subprocess
import tempfile
import unittest
from pathlib import Path

from export_tables import load_values, render

ROOT = Path(__file__).resolve().parents[2]
THESIS = ROOT.parent.parent / "Thesis"
DICTIONARY = THESIS / "04_Simscape" / "Parameters" / "Pendulum_Parameters.sldd"
SOURCE_CSV = (THESIS / "03_MATLAB" / "Validation" / "Results"
              / "PracticalStrokeAdaptiveFourier_20261212_194203_068"
              / "coefficient_schedule.csv")
LIBRARY = ROOT / "lib" / "fourier_scheduler" / "src"
DEFAULT_COMPILER = Path(
    r"C:\ProgramData\MATLAB\SupportPackages\R2026b"
    r"\3P.instrset\mingw_w64.instrset\bin\gcc.exe"
)


class Output(ctypes.Structure):
    _fields_ = [("coefficients_mm", ctypes.c_double * 5),
                ("amplitude_clamped", ctypes.c_bool)]


class SchedulerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.values = load_values(DICTIONARY, SOURCE_CSV)
        compiler = Path(os.environ.get("CC", str(DEFAULT_COMPILER)))
        if not compiler.is_file():
            raise RuntimeError(f"Existing C compiler not found: {compiler}")
        cls.compiler = compiler
        cls.temp = tempfile.TemporaryDirectory(prefix="fourier-scheduler-")
        dll = Path(cls.temp.name) / "fourier_scheduler.dll"
        env = os.environ.copy()
        env["PATH"] = str(compiler.parent) + os.pathsep + env.get("PATH", "")
        subprocess.run(
            [str(compiler), "-std=c11", "-O0", "-fno-fast-math", "-Wall",
             "-Wextra", "-Werror", "-pedantic", "-shared",
             str(LIBRARY / "fourier_scheduler.c"), "-o", str(dll), "-lm"],
            check=True, env=env,
        )
        cls.library = ctypes.CDLL(str(dll))
        cls.evaluate = cls.library.fourier_scheduler_evaluate
        cls.evaluate.argtypes = [ctypes.c_double, ctypes.c_bool, ctypes.c_double,
                                 ctypes.c_int, ctypes.POINTER(Output)]
        cls.evaluate.restype = ctypes.c_int

    @classmethod
    def tearDownClass(cls) -> None:
        if os.name == "nt":
            import _ctypes
            _ctypes.FreeLibrary(cls.library._handle)
        cls.temp.cleanup()

    def reference(self, amplitude: float, stroke: float, mode: int) -> tuple[list[float], bool]:
        a = self.values["Fourier_Amplitude_Grid_rad"]
        z = self.values["Fourier_Stroke_Grid_mm"]
        if stroke <= 1e-6:
            return [0.0] * 5, False
        clamped_amplitude = min(max(amplitude, a[0]), a[-1])
        i = min(bisect.bisect_right(a, clamped_amplitude) - 1, len(a) - 2)
        k = min(bisect.bisect_right(z, stroke) - 1, len(z) - 2)
        f = (clamped_amplitude - a[i]) / (a[i + 1] - a[i])
        g = (stroke - z[k]) / (z[k + 1] - z[k])
        table = self.values[f"Fourier_LP{mode}_Table"]
        result = [0.0] * 5
        for h in range(mode):
            base = i + len(a) * k + len(a) * len(z) * h
            low = table[base] * (1 - g) + table[base + len(a)] * g
            high = table[base + 1] * (1 - g) + table[base + len(a) + 1] * g
            result[h] = low * (1 - f) + high * f
        return result, clamped_amplitude != amplitude

    def evaluate_case(self, amplitude: float, stroke: float, mode: int) -> tuple[int, Output]:
        output = Output()
        status = self.evaluate(amplitude, True, stroke, mode, ctypes.byref(output))
        return status, output

    def test_exact_export_matches_archived_inputs(self) -> None:
        self.assertEqual((LIBRARY / "fourier_scheduler_tables.h").read_bytes(),
                         render(self.values).encode("ascii"))

    def test_all_knots_midpoints_and_clamped_amplitudes(self) -> None:
        amplitudes = self.values["Fourier_Amplitude_Grid_rad"]
        strokes = self.values["Fourier_Stroke_Grid_mm"]
        av = sorted(amplitudes + [(a + b) / 2 for a, b in zip(amplitudes, amplitudes[1:])]
                    + [0.0, amplitudes[0] / 2, amplitudes[-1] + 0.1])
        zv = sorted(strokes + [(a + b) / 2 for a, b in zip(strokes, strokes[1:])])
        for mode in (3, 5):
            for amplitude in av:
                for stroke in zv:
                    expected, clamped = self.reference(amplitude, stroke, mode)
                    status, actual = self.evaluate_case(amplitude, stroke, mode)
                    self.assertEqual(status, 5 if stroke == 0 else int(clamped))
                    self.assertEqual(actual.amplitude_clamped, clamped)
                    for got, want in zip(actual.coefficients_mm, expected):
                        self.assertLessEqual(abs(got - want), 1e-12)

    def test_invalid_inputs_and_candidate_unavailable_policy_clear_outputs(self) -> None:
        cases = [
            (math.nan, True, 7.5, 3, 3),
            (math.inf, True, 7.5, 3, 3),
            (-0.1, True, 7.5, 3, 3),
            (0.5, True, -0.1, 3, 4),
            (0.5, True, math.nan, 3, 4),
            (0.5, True, math.inf, 3, 4),
            (0.5, True, 30.000001, 3, 4),
            (0.5, True, 0.0, 3, 5),
            (0.5, True, 1e-6, 3, 5),
            (0.5, True, 7.5, 0, 6),
            (0.5, True, 7.5, 4, 6),
            (0.5, False, 7.5, 3, 2),
        ]
        for amplitude, available, stroke, mode, expected_status in cases:
            with self.subTest(amplitude=amplitude, stroke=stroke, mode=mode):
                output = Output((ctypes.c_double * 5)(*[9.0] * 5), True)
                status = self.evaluate(amplitude, available, stroke, mode, ctypes.byref(output))
                self.assertEqual(status, expected_status)
                self.assertEqual(list(output.coefficients_mm), [0.0] * 5)
                self.assertFalse(output.amplitude_clamped)
        self.assertEqual(self.evaluate(0.5, True, 7.5, 3, None), 7)
        self.assertEqual(self.evaluate_case(0.5, 1.000001e-6, 3)[0], 0)
        self.assertEqual(self.evaluate_case(0.5, 30.0, 5)[0], 0)

    def test_deterministic_interior_points(self) -> None:
        rng = random.Random(20261223)
        amplitude_grid = self.values["Fourier_Amplitude_Grid_rad"]
        for mode in (3, 5):
            for _ in range(512):
                amplitude = rng.uniform(0.0, amplitude_grid[-1] + 0.1)
                stroke = rng.uniform(0.001, 30.0)
                expected, clamped = self.reference(amplitude, stroke, mode)
                status, actual = self.evaluate_case(amplitude, stroke, mode)
                self.assertEqual(status, int(clamped))
                for got, want in zip(actual.coefficients_mm, expected):
                    self.assertLessEqual(abs(got - want), 1e-12)

    def test_rejects_fast_math(self) -> None:
        env = os.environ.copy()
        env["PATH"] = str(self.compiler.parent) + os.pathsep + env.get("PATH", "")
        for flag in ("-ffast-math", "-ffinite-math-only"):
            with self.subTest(flag=flag):
                result = subprocess.run(
                    [str(self.compiler), "-std=c11", flag, "-c",
                     str(LIBRARY / "fourier_scheduler.c"), "-o",
                     str(Path(self.temp.name) / "unsafe.o")],
                    capture_output=True, text=True, env=env,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("requires nonfinite-input checks", result.stderr)

    def test_matlab_interp2_reference(self) -> None:
        reference = Path(os.environ.get(
            "FOURIER_MATLAB_REFERENCE",
            str(Path(__file__).with_name("matlab_interp2_reference.csv")),
        ))
        self.assertEqual(
            hashlib.sha256(reference.read_bytes()).hexdigest(),
            "af5f20bd8ccfbaa789dbeb1554b746ff94399ff9c46e08b432c59c6547af1f38",
        )
        count = 0
        maximum = 0.0
        with reference.open(newline="", encoding="utf-8") as stream:
            for row in csv.DictReader(stream):
                mode = int(row["mode"])
                stroke = float(row["stroke_mm"])
                status, actual = self.evaluate_case(float(row["amplitude_rad"]), stroke, mode)
                clamped = bool(int(row["clamped"]))
                self.assertEqual(actual.amplitude_clamped, clamped)
                self.assertEqual(status, 5 if stroke == 0 else int(clamped))
                for index, name in enumerate(("c1", "c3", "c5", "c7", "c9")):
                    error = abs(actual.coefficients_mm[index] - float(row[name]))
                    maximum = max(maximum, error)
                    self.assertLessEqual(error, 1e-12)
                count += 1
        self.assertEqual(count, 1920)
        print(f"MATLAB interp2 comparisons: {count}; maximum error {maximum:.17g} mm")


if __name__ == "__main__":
    unittest.main()
