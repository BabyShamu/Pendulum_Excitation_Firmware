"""Reproduce early precision differences and benchmark workload on the host."""
from __future__ import annotations

import ctypes
import hashlib
import json
import math
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
STAGE = ROOT / "validation" / "stage8b_v2"
sys.path.insert(0, str(STAGE))
import evaluate  # noqa: E402
from run_reference_pipeline import source_inventory  # noqa: E402


def main() -> None:
    destination = HERE / "host_probe_results.json"
    if destination.exists():
        raise RuntimeError("Host probe result already exists")
    before = source_inventory()
    metrics = {}
    with tempfile.TemporaryDirectory(prefix="stage8c-host-") as directory:
        libs = []
        try:
            for high in (True, False):
                temp = Path(directory) / ("high" if high else "mixed")
                temp.mkdir()
                lib = ctypes.CDLL(str(evaluate.compile_candidate(temp, high)))
                libs.append(lib)
                lib.offline_state_size.restype = ctypes.c_size_t
                lib.offline_reset.argtypes = [ctypes.c_void_p]
                lib.offline_step.argtypes = [ctypes.c_void_p, ctypes.POINTER(evaluate.Input),
                                             ctypes.POINTER(evaluate.Output)]
            states = [ctypes.create_string_buffer(lib.offline_state_size()) for lib in libs]
            for lib, state in zip(libs, states):
                if lib.offline_reset(state):
                    raise RuntimeError("Reset failed")
            fields = ("phase", "frequency", "amplitude", "raw", "command", "lambda_")
            first = {field: None for field in fields}
            first_branch = None
            for n in range(4000):
                t = n * 0.005
                inp = evaluate.Input(t, 0.6 * math.cos(5.2 * t), 40, 7.5, 5, 0, 1, int(n == 0))
                outputs = []
                for lib, state in zip(libs, states):
                    out = evaluate.Output()
                    status = lib.offline_step(state, ctypes.byref(inp), ctypes.byref(out))
                    if status:
                        raise RuntimeError(f"Phase probe status {status} at {n}")
                    outputs.append(out)
                for field in fields:
                    value = getattr(outputs[1], field) - getattr(outputs[0], field)
                    if first[field] is None and abs(value) > 1e-11:
                        first[field] = {"sample": n, "mixed_minus_high": value}
                if first_branch is None and (outputs[0].lambda_ < 1) != (outputs[1].lambda_ < 1):
                    first_branch = {"sample": n, "high": outputs[0].lambda_,
                                    "mixed": outputs[1].lambda_}
            metrics["phase_first_abs_gt_1e-11"] = first
            metrics["phase_first_governor_limited_branch_difference"] = first_branch
            metrics["benchmark_workload"] = {}
            for lib, state, name in zip(libs, states, ("high", "mixed")):
                if lib.offline_reset(state):
                    raise RuntimeError("Reset failed")
                valid, limited = 0, 0
                for n in (*range(4000), 30000):
                    t = n * 0.005
                    inp = evaluate.Input(t, 0.6 * math.cos(5.2 * t),
                                         40 if n % 2000 < 1000 else 25, 7.5,
                                         5 if n % 4000 < 2000 else 3,
                                         int(n % 1200 >= 600), 1,
                                         int(n == 0 or (n > 0 and n % 30000 == 0)))
                    out = evaluate.Output()
                    status = lib.offline_step(state, ctypes.byref(inp), ctypes.byref(out))
                    if status:
                        raise RuntimeError(f"{name} workload status {status} at {n}")
                    valid += int(out.valid)
                    limited += int(out.lambda_ < 1)
                    if n == 30000 and out.valid:
                        raise RuntimeError("Explicit reset did not restart PLL acquisition")
                if valid == 0 or limited == 0:
                    raise RuntimeError(f"{name} did not exercise acquisition and limiting")
                metrics["benchmark_workload"][name] = {
                    "steps": 4001, "valid": valid, "limited": limited,
                    "reset_reentered_acquisition": True,
                }
        finally:
            if os.name == "nt":
                import _ctypes
                for lib in libs:
                    _ctypes.FreeLibrary(lib._handle)
    if source_inventory() != before:
        raise RuntimeError("Stage 8B source changed during host probe; stop")
    metrics["stage8b_source_sha256"] = before
    metrics["probe_source_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    metrics["note"] = "Host behavior is not ARM runtime or hardware validation."
    with destination.open("x", encoding="utf-8") as stream:
        json.dump(metrics, stream, indent=2)
        stream.write("\n")
    print(json.dumps({key: value for key, value in metrics.items()
                      if key not in ("stage8b_source_sha256",)}, indent=2))


if __name__ == "__main__":
    main()
