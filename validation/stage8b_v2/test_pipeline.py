from __future__ import annotations

import ctypes
import csv
import os
import tempfile
import unittest
from pathlib import Path

import evaluate


class PipelineStateTests(unittest.TestCase):
    def test_interleaved_instances_and_reset(self) -> None:
        fixture = evaluate.HERE / "fixture_synthetic_lifecycle.csv"
        with fixture.open(newline="", encoding="utf-8") as stream:
            rows = list(csv.DictReader(stream))[:250]
        for high in (True, False):
            with self.subTest(high=high), tempfile.TemporaryDirectory(prefix="stage8b-state-") as directory:
                lib = ctypes.CDLL(str(evaluate.compile_candidate(Path(directory), high)))
                lib.offline_state_size.restype = ctypes.c_size_t
                lib.offline_reset.argtypes = [ctypes.c_void_p]
                lib.offline_step.argtypes = [ctypes.c_void_p, ctypes.POINTER(evaluate.Input),
                                             ctypes.POINTER(evaluate.Output)]
                states = [ctypes.create_string_buffer(lib.offline_state_size()) for _ in range(2)]
                for state in states:
                    self.assertEqual(lib.offline_reset(state), 0)
                try:
                    for row in rows:
                        item = evaluate.Input(
                            float(row["time_s"]), float(row["theta_rad"]), float(row["target_deg"]),
                            float(row["stroke_mm"]), int(row["mode"]), int(row["regulator_enabled"]),
                            int(row["protection_enabled"]), int(row["reset"]))
                        outputs = []
                        for state in states:
                            result = evaluate.Output()
                            self.assertEqual(lib.offline_step(state, ctypes.byref(item),
                                                              ctypes.byref(result)), 0)
                            outputs.append((evaluate.flatten(result),
                                            [getattr(result, name) for name in evaluate.STATUSES]))
                        self.assertEqual(outputs[0], outputs[1])
                    self.assertEqual(lib.offline_reset(states[0]), 0)
                    self.assertEqual(lib.offline_reset(states[1]), 0)
                    self.assertEqual(bytes(states[0]), bytes(states[1]))
                finally:
                    if os.name == "nt":
                        import _ctypes
                        _ctypes.FreeLibrary(lib._handle)


if __name__ == "__main__":
    unittest.main()
