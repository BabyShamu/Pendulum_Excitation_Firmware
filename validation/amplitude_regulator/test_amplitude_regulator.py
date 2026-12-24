from __future__ import annotations

import csv
import ctypes
import math
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
DEFAULT_CC = Path(r"C:\ProgramData\MATLAB\SupportPackages\R2026b\3P.instrset\mingw_w64.instrset\bin\gcc.exe")


class RegState(ctypes.Structure):
    _fields_ = [("integral", ctypes.c_double), ("previous", ctypes.c_double)]


class RegInput(ctypes.Structure):
    _fields_ = [(x, ctypes.c_double) for x in ("a", "target", "kp", "ki", "rate", "ts")] + [
        ("enabled", ctypes.c_bool), ("valid", ctypes.c_bool)]


class RegOutput(ctypes.Structure):
    _fields_ = [(x, ctypes.c_double) for x in ("error", "requested", "rho")]


class LowState(ctypes.Structure):
    _fields_ = [("samples", ctypes.c_double), ("tripped", ctypes.c_bool)]


class LowInput(ctypes.Structure):
    _fields_ = [(x, ctypes.c_double) for x in ("theta", "threshold", "ts", "confirmation")] + [
        ("enabled", ctypes.c_bool)]


class LowOutput(ctypes.Structure):
    _fields_ = [("stop", ctypes.c_bool), ("duration", ctypes.c_double)]


class ReferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.temp = tempfile.TemporaryDirectory(prefix="amplitude-test-")
        cc = Path(os.environ.get("CC", str(DEFAULT_CC)))
        env = os.environ.copy()
        env["PATH"] = str(cc.parent) + os.pathsep + env.get("PATH", "")
        cls.library_path = Path(cls.temp.name) / "amplitude.dll"
        subprocess.run([str(cc), "-std=c11", "-O0", "-fno-fast-math", "-ffp-contract=off",
                        "-Wall", "-Wextra", "-Werror", "-pedantic", "-shared",
                        str(ROOT / "lib" / "amplitude_regulator" / "src" / "amplitude_regulator.c"),
                        str(ROOT / "lib" / "low_amplitude_protection" / "src" / "low_amplitude_protection.c"),
                        "-o", str(cls.library_path), "-lm"], check=True, env=env)
        cls.library = ctypes.CDLL(str(cls.library_path))
        cls.reg = cls.library.amplitude_regulator_step
        cls.reg.argtypes = [ctypes.POINTER(RegState), ctypes.POINTER(RegInput), ctypes.POINTER(RegOutput)]
        cls.reg.restype = ctypes.c_int
        cls.reg_init = cls.library.amplitude_regulator_init
        cls.reg_init.argtypes = [ctypes.POINTER(RegState)]
        cls.reg_init.restype = ctypes.c_int
        cls.low = cls.library.low_amplitude_step
        cls.low.argtypes = [ctypes.POINTER(LowState), ctypes.POINTER(LowInput), ctypes.POINTER(LowOutput)]
        cls.low.restype = ctypes.c_int
        cls.low_init = cls.library.low_amplitude_init
        cls.low_init.argtypes = [ctypes.POINTER(LowState)]
        cls.low_init.restype = ctypes.c_int

    @classmethod
    def tearDownClass(cls) -> None:
        if os.name == "nt":
            import _ctypes
            _ctypes.FreeLibrary(cls.library._handle)
        cls.temp.cleanup()

    def test_reference_regulator(self) -> None:
        errors: list[float] = []
        state_errors: list[float] = []
        count = 0
        last_seq = 0
        state = RegState()
        branches = 0
        integration_changes = 0
        reference_integration_changes = 0
        previous_reference_integral = 0.0
        gain_errors: list[float] = []
        with (HERE / "matlab_reference.csv").open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                seq = int(row["sequence"])
                if seq != last_seq:
                    state = RegState()
                    last_seq = seq
                    previous_reference_integral = 0.0
                inp = RegInput(*(float(row[n]) for n in ("a", "target", "kp", "ki", "rate", "ts")),
                               bool(int(row["enabled"])), bool(int(row["valid"])))
                out = RegOutput()
                before_integral = state.integral
                self.assertEqual(self.reg(ctypes.byref(state), ctypes.byref(inp), ctypes.byref(out)), 0)
                reference_integral = float(row["integral"])
                actual_change = state.integral != before_integral
                reference_change = reference_integral != previous_reference_integral
                integration_changes += actual_change
                reference_integration_changes += reference_change
                branches += actual_change != reference_change
                branches += (out.requested in (0, 1)) != (float(row["requested"]) in (0, 1))
                previous_reference_integral = reference_integral
                errors.extend(getattr(out, n) - float(row[n]) for n in ("error", "requested", "rho"))
                if seq <= 2:
                    gain_errors.append(out.rho * float(row["kappa"]) - float(row["gain"]))
                state_errors.extend((state.integral - float(row["integral"]),
                                     state.previous - float(row["previous"])))
                count += 1
        self.assertEqual(count, 21402)
        maximum = max(map(abs, errors))
        rms = math.sqrt(math.fsum(x*x for x in errors)/len(errors))
        state_max = max(map(abs, state_errors))
        print(f"regulator samples={count} max={maximum:.17g} rms={rms:.17g} "
              f"state_max={state_max:.17g} branch_mismatches={branches} "
              f"integral_changes={integration_changes}/{reference_integration_changes} "
              f"archived_gain_max={max(map(abs,gain_errors)):.17g}")
        self.assertLess(maximum, 1e-10)
        self.assertLess(state_max, 1e-10)
        self.assertEqual(branches, 0)
        self.assertLess(max(map(abs, gain_errors)), 1e-10)

    def test_reference_protection(self) -> None:
        max_error = 0.0
        count = 0
        state = LowState()
        last_seq = 0
        with (HERE / "protection_reference.csv").open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                seq = int(row["sequence"])
                if seq != last_seq:
                    state = LowState()
                    last_seq = seq
                inp = LowInput(*(float(row[n]) for n in ("theta", "threshold", "ts", "confirmation")),
                               bool(int(row["enabled"])))
                out = LowOutput()
                self.assertEqual(self.low(ctypes.byref(state), ctypes.byref(inp), ctypes.byref(out)), 0)
                self.assertEqual(out.stop, bool(int(row["stop"])), (seq, row["step"]))
                self.assertEqual(state.tripped, bool(int(row["tripped"])))
                self.assertEqual(state.samples, float(row["samples"]))
                max_error = max(max_error, abs(out.duration-float(row["duration"])))
                count += 1
        print(f"protection samples={count} duration_max={max_error:.17g} status/branch mismatches=0")
        self.assertEqual(count, 2250)
        self.assertLess(max_error, 1e-12)

    def test_invalid_and_reset_policies(self) -> None:
        rs = RegState(0.3, 0.4)
        self.assertEqual(self.reg_init(None), 1)
        self.assertEqual(self.reg_init(ctypes.byref(rs)), 0)
        self.assertEqual((rs.integral, rs.previous), (0, 0))
        rs = RegState(0.3, 0.4)
        inp = RegInput(0.2, 0, 3.8, 0.25, 1, 0.005, True, False)
        out = RegOutput()
        before = bytes(rs)
        self.assertEqual(self.reg(ctypes.byref(rs), ctypes.byref(inp), ctypes.byref(out)), 2)
        self.assertEqual(bytes(rs), before)
        inp.enabled = False
        self.assertEqual(self.reg(ctypes.byref(rs), ctypes.byref(inp), ctypes.byref(out)), 0)
        self.assertEqual((rs.integral, rs.previous, out.rho), (0, 1, 1))
        inp.enabled = True
        inp.target = 40
        self.assertEqual(self.reg(ctypes.byref(rs), ctypes.byref(inp), ctypes.byref(out)), 0)
        self.assertEqual((rs.integral, rs.previous, out.rho), (0, 0, 0))
        ls = LowState(3, True)
        self.assertEqual(self.low_init(None), 1)
        self.assertEqual(self.low_init(ctypes.byref(ls)), 0)
        self.assertEqual((ls.samples, ls.tripped), (0, False))
        ls = LowState(3, True)
        li = LowInput(math.nan, 0, 0.005, 1, True)
        lo = LowOutput()
        before = bytes(ls)
        self.assertEqual(self.low(ctypes.byref(ls), ctypes.byref(li), ctypes.byref(lo)), 2)
        self.assertEqual(bytes(ls), before)
        li.enabled = False
        self.assertEqual(self.low(ctypes.byref(ls), ctypes.byref(li), ctypes.byref(lo)), 0)
        self.assertEqual((ls.samples, ls.tripped, lo.stop), (0, False, False))

    def test_reference_parameter_assertions(self) -> None:
        with (HERE / "invalid_regulator_reference.csv").open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                state, out = RegState(), RegOutput()
                inp = RegInput(*(float(row[n]) for n in ("a", "target", "kp", "ki", "rate", "ts")),
                               bool(int(row["enabled"])), bool(int(row["valid"])))
                status = self.reg(ctypes.byref(state), ctypes.byref(inp), ctypes.byref(out))
                self.assertEqual(status, 2 if int(row["asserted"]) else 0)
        with (HERE / "invalid_protection_reference.csv").open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                state, out = LowState(), LowOutput()
                inp = LowInput(*(float(row[n]) for n in ("theta", "threshold", "ts", "confirmation")),
                               bool(int(row["enabled"])))
                status = self.low(ctypes.byref(state), ctypes.byref(inp), ctypes.byref(out))
                self.assertEqual(status, 2 if int(row["asserted"]) else 0)

    def test_determinism(self) -> None:
        def replay() -> list[tuple[bytes, bytes]]:
            state = RegState()
            trace = []
            with (HERE / "matlab_reference.csv").open(newline="", encoding="utf-8") as f:
                for row in csv.DictReader(f):
                    if int(row["sequence"]) != 3:
                        continue
                    inp = RegInput(*(float(row[n]) for n in ("a", "target", "kp", "ki", "rate", "ts")),
                                   bool(int(row["enabled"])), bool(int(row["valid"])))
                    out = RegOutput()
                    self.assertEqual(self.reg(ctypes.byref(state), ctypes.byref(inp), ctypes.byref(out)), 0)
                    trace.append((bytes(state), bytes(out)))
            return trace
        self.assertEqual(replay(), replay())

    def test_input_narrowing_characterization(self) -> None:
        def f32(value: str) -> float:
            return ctypes.c_float(float(value)).value

        reg_errors: list[float] = []
        saturation_changes = 0
        state = RegState()
        last_seq = 0
        with (HERE / "matlab_reference.csv").open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                seq = int(row["sequence"])
                if seq != last_seq:
                    state, last_seq = RegState(), seq
                inp = RegInput(*(f32(row[n]) for n in ("a", "target", "kp", "ki", "rate", "ts")),
                               bool(int(row["enabled"])), bool(int(row["valid"])))
                out = RegOutput()
                self.assertEqual(self.reg(ctypes.byref(state), ctypes.byref(inp), ctypes.byref(out)), 0)
                reg_errors.append(out.rho - float(row["rho"]))
                saturation_changes += (out.requested in (0, 1)) != (float(row["requested"]) in (0, 1))
        low_differences = 0
        state_low = LowState()
        last_seq = 0
        with (HERE / "protection_reference.csv").open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                seq = int(row["sequence"])
                if seq != last_seq:
                    state_low, last_seq = LowState(), seq
                inp = LowInput(*(f32(row[n]) for n in ("theta", "threshold", "ts", "confirmation")),
                               bool(int(row["enabled"])))
                out = LowOutput()
                self.assertEqual(self.low(ctypes.byref(state_low), ctypes.byref(inp), ctypes.byref(out)), 0)
                low_differences += out.stop != bool(int(row["stop"]))
        print(f"input-narrowing only: rho_max={max(map(abs,reg_errors)):.17g} "
              f"rho_rms={math.sqrt(math.fsum(x*x for x in reg_errors)/len(reg_errors)):.17g} "
              f"reg_saturation_changes={saturation_changes} low_stop_mismatch_rows={low_differences}")


if __name__ == "__main__":
    unittest.main()
