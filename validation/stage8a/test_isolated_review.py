"""Compare separate candidate lifecycle probes with extracted chart fixtures."""
from __future__ import annotations

import csv
import ctypes
import json
import math
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "validation" / "predictive_governor"))
sys.path.insert(0, str(ROOT / "validation" / "amplitude_regulator"))
import test_amplitude_regulator as amplitude
import test_predictive_governor as governor


class IsolatedReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.reference = json.loads((HERE / "reference_metrics.json").read_text(encoding="utf-8"))
        amplitude.ReferenceTests.setUpClass()
        cls.addClassCleanup(amplitude.ReferenceTests.tearDownClass)
        governor.GovernorTests.setUpClass()
        cls.addClassCleanup(governor.GovernorTests.tearDownClass)

    def test_degree_target_changes_against_chart(self) -> None:
        state = amplitude.RegState()
        self.assertEqual(amplitude.ReferenceTests.reg_init(ctypes.byref(state)), 0)
        errors: list[float] = []
        mismatches = 0
        previous_integral = 0.0
        with (HERE / "target_sequence.csv").open(newline="", encoding="utf-8") as file:
            rows = list(csv.DictReader(file))
        self.assertEqual(len(rows), 600)
        for row in rows:
            item = amplitude.RegInput(float(row["amplitude"]), float(row["target"]),
                                      1/math.radians(15), 0.25, 1, 0.005, True, True)
            out = amplitude.RegOutput()
            before = state.integral
            self.assertEqual(amplitude.ReferenceTests.reg(ctypes.byref(state), ctypes.byref(item),
                                                          ctypes.byref(out)), 0)
            expected = [float(row[n]) for n in ("error", "requested", "rho", "integral", "previous")]
            actual = [out.error, out.requested, out.rho, state.integral, state.previous]
            errors.extend(x-y for x, y in zip(actual, expected))
            mismatches += ((out.requested in (0, 1)) != (expected[1] in (0, 1)))
            mismatches += ((state.integral != before) != (expected[3] != previous_integral))
            previous_integral = expected[3]
        maximum = max(map(abs, errors))
        rms = math.sqrt(math.fsum(e*e for e in errors)/len(errors))
        print(f"target change: samples={len(rows)}, values={len(errors)}, "
              f"max={maximum:.17g}, rms={rms:.17g}, branch mismatches={mismatches}")
        self.assertLess(maximum, 1e-12)
        self.assertEqual(mismatches, 0)

    def test_regulator_and_protection_lifecycle(self) -> None:
        reg = amplitude.ReferenceTests.reg
        kp = 1/math.radians(15)
        recoveries = []
        for bypass in (False, True):
            state, out = amplitude.RegState(), amplitude.RegOutput()
            item = amplitude.RegInput(math.radians(20), 40, kp, 0.25, 1, 0.005, True, True)
            self.assertEqual(reg(ctypes.byref(state), ctypes.byref(item), ctypes.byref(out)), 0)
            item.enabled = not bypass
            item.valid = False
            self.assertEqual(reg(ctypes.byref(state), ctypes.byref(item), ctypes.byref(out)), 0)
            self.assertEqual((state.integral, state.previous), (0, 1 if bypass else 0))
            item.enabled = item.valid = True
            self.assertEqual(reg(ctypes.byref(state), ctypes.byref(item), ctypes.byref(out)), 0)
            recoveries.append(out.rho)
        ref = self.reference["regulator_lifecycle"]
        self.assertEqual(recoveries, [ref["invalid_recovery_rho"], ref["bypass_recovery_rho"]])

        low = amplitude.ReferenceTests.low
        state, out = amplitude.LowState(), amplitude.LowOutput()
        item = amplitude.LowInput(0, math.radians(3), 0.005, 1, True)
        for _ in range(50):
            self.assertEqual(low(ctypes.byref(state), ctypes.byref(item), ctypes.byref(out)), 0)
        self.assertEqual(out.duration, self.reference["protection_lifecycle"]["dwell_before_invalid_s"])
        item.theta = math.nan
        self.assertEqual(low(ctypes.byref(state), ctypes.byref(item), ctypes.byref(out)), 0)
        self.assertFalse(out.stop)
        self.assertEqual(out.duration, 0)
        item.theta = 0
        for _ in range(201):
            self.assertEqual(low(ctypes.byref(state), ctypes.byref(item), ctypes.byref(out)), 0)
        self.assertTrue(out.stop)
        item.theta = math.nan
        self.assertEqual(low(ctypes.byref(state), ctypes.byref(item), ctypes.byref(out)), 0)
        self.assertTrue(out.stop)

    def test_governor_zero_advance_versus_unavailable_freeze(self) -> None:
        _, State, Input, Output, step, init = governor.GovernorTests.variants[0]
        states = [State(), State()]
        for state in states:
            self.assertEqual(init(ctypes.byref(state)), 0)
        def run(state, raw, available=True):
            item = Input(raw, 7.5, 6.366197723675814, 20, 314.15926535897927,
                         0.02, 0.0001, 0.005, 1, 0.98, 5, available)
            out = Output()
            status = step(ctypes.byref(state), ctypes.byref(item), ctypes.byref(out))
            return status, out
        for state in states:
            self.assertEqual(run(state, 0.0004)[0], 0)
        frozen_before = bytes(states[1])
        for _ in range(10):
            self.assertEqual(run(states[0], 0)[0], 0)
            self.assertEqual(run(states[1], 0, False)[0], 8)
            self.assertEqual(bytes(states[1]), frozen_before)
        def state_values(state):
            return [state.position_m, state.velocity_m_s,
                    state.regularizer_m, state.previous_command_m]
        ref = self.reference["governor"]
        for actual, expected in zip(state_values(states[0]), ref["zero_advance_state_before_recovery"]):
            self.assertAlmostEqual(actual, expected, delta=1e-12)
        for state, key in zip(states, ("zero_advance_recovery", "frozen_recovery")):
            status, out = run(state, 0.0002)
            self.assertEqual(status, 0)
            actual = [out.command_mm, out.lambda_, out.peak_stroke_mm, out.peak_motor_speed_rad_s,
                      out.peak_acceleration_m_s2, float(out.fallback_feasible), *state_values(state)]
            self.assertEqual(len(actual), len(ref[key]))
            for value, expected in zip(actual, ref[key]):
                self.assertAlmostEqual(value, expected, delta=1e-12)
        self.assertNotEqual(states[0].velocity_m_s, states[1].velocity_m_s)


if __name__ == "__main__":
    unittest.main()
