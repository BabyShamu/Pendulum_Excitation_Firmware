from __future__ import annotations

import ctypes
import json
import math
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "validation" / "stage8b_v2"))
import evaluate  # noqa: E402
import verify_170_output as verifier  # noqa: E402


class WorkloadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.temp = tempfile.TemporaryDirectory(prefix="stage8c-workload-")
        dll = Path(cls.temp.name) / "probe.dll"
        compiler = evaluate.CC
        env = os.environ.copy()
        env["PATH"] = str(compiler.parent) + os.pathsep + env.get("PATH", "")
        folders = [ROOT / "diagnostics" / "adaptive_fourier_benchmark" / "v170",
                   ROOT / "validation" / "stage8b_v2"]
        folders.extend(ROOT / "lib" / m / "src" for m in evaluate.MODULES)
        command = [str(compiler), "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
                   "-fno-fast-math", "-ffp-contract=off", "-shared",
                   *[f"-I{p}" for p in folders], str(HERE / "workload_probe.c"),
                   "-o", str(dll), "-lm"]
        subprocess.run(command, env=env, check=True)
        cls.lib = ctypes.CDLL(str(dll))
        cls.lib.probe_input.argtypes = [ctypes.c_uint32, ctypes.POINTER(evaluate.Input)]
        cls.lib.probe_interval.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
        cls.lib.probe_interval.restype = ctypes.c_int

    @classmethod
    def tearDownClass(cls) -> None:
        if os.name == "nt":
            import _ctypes
            _ctypes.FreeLibrary(cls.lib._handle)
        cls.temp.cleanup()

    def test_complete_reused_workload(self) -> None:
        for n in range(12000):
            item = evaluate.Input()
            self.lib.probe_input(n, ctypes.byref(item))
            t = n * 0.005
            self.assertEqual(item.time_s, t)
            self.assertLessEqual(abs(item.theta_rad - 0.6 * math.cos(5.2 * t)), 1e-15)
            self.assertEqual(item.target_deg, 40 if n % 2000 < 1000 else 25)
            self.assertEqual(item.stroke_mm, 7.5)
            self.assertEqual(item.mode, 5 if n % 4000 < 2000 else 3)
            self.assertEqual(item.regulator_enabled, int(n % 1200 >= 600))
            self.assertEqual(item.protection_enabled, 1)
            self.assertEqual(item.reset, int(n == 0))

    def test_interval_guard_and_rollover(self) -> None:
        self.assertEqual(self.lib.probe_interval(100, 101), 1)
        self.assertEqual(self.lib.probe_interval(0xfffffff0, 0x10), 1)
        self.assertEqual(self.lib.probe_interval(0, 24999999), 1)
        self.assertEqual(self.lib.probe_interval(0, 25000000), 0)


class ReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.reference = json.loads((HERE / "duration_probe_results.json").read_text(encoding="utf-8"))
        cls.tolerances = {name: 0.0 for name in verifier.FIELDS}

    def report(self, candidate: str) -> str:
        lines = [f"STAGE8C170,{candidate},test-build,170000000,115200"]
        path = verifier.CANDIDATES[candidate]
        for index, count in enumerate(verifier.MILESTONES):
            milestone = self.reference["milestones"][str(count)]
            counts = milestone["counts"][path]
            lines.append(f"W,{index},{count},{counts['valid']},{counts['limited']},{counts['fallback_false']}")
            for component in range(11):
                calls = 1000 if component == 10 else count
                lines.append(f"T,{index},{component},{calls},100,100,{calls * 100},0")
            fields = milestone["final_outputs"][path]
            values = [struct.pack(">d", fields[name]).hex() for name in verifier.FIELDS]
            lines.append(f"N,{index}," + ",".join(values))
        lines.append("END,0,12000,3000,123,150")
        return "\n".join(lines)

    def test_exact_synthetic_reports(self) -> None:
        for candidate in verifier.CANDIDATES:
            with self.subTest(candidate=candidate):
                result = verifier.verify(self.report(candidate), self.reference, self.tolerances, "test-build")
                self.assertEqual(result["failures"], [])

    def test_failure_and_incomplete_report_are_rejected(self) -> None:
        text = self.report("high_soft").replace("END,0,12000", "END,24,12000")
        self.assertTrue(verifier.verify(text, self.reference, self.tolerances, "test-build")["failures"])
        with self.assertRaises(ValueError):
            verifier.verify(self.report("high_soft").replace("W,0,", "X,0,", 1),
                            self.reference, self.tolerances, "test-build")
        with self.assertRaises(ValueError):
            verifier.verify(self.report("high_soft"), self.reference, {}, "test-build")


if __name__ == "__main__":
    unittest.main()
