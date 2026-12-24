"""Reproduce the first 60 seconds of the existing benchmark on the host."""
from __future__ import annotations

import ctypes
import contextlib
import argparse
import hashlib
import json
import math
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "validation" / "stage8b_v2"))
import evaluate  # noqa: E402
from run_reference_pipeline import source_inventory  # noqa: E402

DEST = HERE / "duration_probe_results.json"
FIELDS = ("phase", "frequency", "amplitude", "raw", "command", "lambda_")


def baseline() -> None:
    manifest = json.loads((HERE / "final_manifest.json").read_text(encoding="utf-8"))
    for name, entry in manifest["artifacts_excluding_self_and_caches"].items():
        data = (ROOT / name).read_bytes()
        if len(data) != entry["bytes"] or hashlib.sha256(data).hexdigest() != entry["sha256"]:
            raise RuntimeError(f"Existing Stage 8C artifact changed: {name}")


def inputs(n: int, reset: int | None = None) -> evaluate.Input:
    t = n * 0.005
    return evaluate.Input(t, 0.6 * math.cos(5.2 * t),
                          40 if n % 2000 < 1000 else 25, 7.5,
                          5 if n % 4000 < 2000 else 3,
                          int(n % 1200 >= 600), 1,
                          int(n == 0) if reset is None else reset)


def values(out: evaluate.Output) -> dict[str, object]:
    return {name: getattr(out, name) for name in (
        "phase", "frequency", "valid", "amplitude", "scaling", "rho",
        "raw", "command", "lambda_", "fallback", "stop")}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEST)
    dest = parser.parse_args().output.resolve()
    if dest.exists():
        raise RuntimeError(f"Output already exists: {dest}")
    probe_hash = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    baseline()
    before = source_inventory()
    libraries: list[ctypes.CDLL] = []
    try:
        with contextlib.ExitStack() as stack:
            directory = stack.enter_context(tempfile.TemporaryDirectory(prefix="stage8c-duration-"))
            states = []
            for name, high in (("high", True), ("mixed", False)):
                build = Path(directory) / name
                build.mkdir()
                lib = ctypes.CDLL(str(evaluate.compile_candidate(build, high)))
                libraries.append(lib)
                if os.name == "nt":
                    import _ctypes
                    stack.callback(_ctypes.FreeLibrary, lib._handle)
                lib.offline_state_size.restype = ctypes.c_size_t
                lib.offline_reset.argtypes = [ctypes.c_void_p]
                lib.offline_step.argtypes = [ctypes.c_void_p, ctypes.POINTER(evaluate.Input),
                                             ctypes.POINTER(evaluate.Output)]
                state = ctypes.create_string_buffer(lib.offline_state_size())
                if lib.offline_reset(state):
                    raise RuntimeError(f"{name} reset failed")
                states.append(state)
            counts = {name: {"valid": 0, "limited": 0, "fallback_false": 0,
                             "lp3": 0, "lp5": 0, "regulator_enabled": 0,
                             "pll_invalid_samples": 0}
                      for name in ("high", "mixed")}
            maxima = {field: {"absolute": 0.0, "sample": 0} for field in FIELDS}
            milestones = {}
            initial: list[list[tuple[list[float], list[int]]]] = [[], []]
            for n in range(12000):
                item = inputs(n)
                outputs = []
                for i, (name, lib, state) in enumerate(zip(("high", "mixed"), libraries, states)):
                    out = evaluate.Output()
                    status = lib.offline_step(state, ctypes.byref(item), ctypes.byref(out))
                    if status:
                        raise RuntimeError(f"{name} sample {n}: pipeline status {status}")
                    data = evaluate.flatten(out)
                    if not all(math.isfinite(x) for x in data):
                        raise RuntimeError(f"{name} sample {n}: nonfinite output")
                    if n < 250:
                        initial[i].append((data, [getattr(out, s) for s in evaluate.STATUSES]))
                    c = counts[name]
                    c["valid"] += int(bool(out.valid))
                    c["limited"] += int(out.lambda_ < 1)
                    c["fallback_false"] += int(not out.fallback)
                    c["lp3"] += int(item.mode == 3)
                    c["lp5"] += int(item.mode == 5)
                    c["regulator_enabled"] += item.regulator_enabled
                    c["pll_invalid_samples"] += int(not out.valid)
                    outputs.append(out)
                for field in FIELDS:
                    diff = getattr(outputs[1], field) - getattr(outputs[0], field)
                    if field == "phase":
                        diff = math.remainder(diff, 2 * math.pi)
                    if abs(diff) > maxima[field]["absolute"]:
                        maxima[field] = {"absolute": abs(diff), "sample": n}
                if n + 1 in (3000, 6000, 12000):
                    milestones[str(n + 1)] = {
                        "seconds": (n + 1) * 0.005,
                        "counts": json.loads(json.dumps(counts)),
                        "max_abs_mixed_minus_high": json.loads(json.dumps(maxima)),
                        "final_outputs": {name: values(out) for name, out in
                                          zip(("high", "mixed"), outputs)},
                    }
            reset_checks = {}
            for i, (name, lib, state) in enumerate(zip(("high", "mixed"), libraries, states)):
                saved = bytes(state)
                invalid = inputs(0, 0)
                invalid.theta_rad = math.nan
                invalid_out = evaluate.Output()
                code = lib.offline_step(state, ctypes.byref(invalid), ctypes.byref(invalid_out))
                if code != 2 or bytes(state) != saved:
                    raise RuntimeError(f"{name}: invalid-input state policy changed")
                retained = evaluate.Output()
                if lib.offline_step(state, ctypes.byref(inputs(0, 0)), ctypes.byref(retained)):
                    raise RuntimeError(f"{name}: state retention probe failed")
                for n in range(250):
                    out = evaluate.Output()
                    if lib.offline_step(state, ctypes.byref(inputs(n)), ctypes.byref(out)):
                        raise RuntimeError(f"{name}: repeated experiment failed at {n}")
                    actual = (evaluate.flatten(out), [getattr(out, s) for s in evaluate.STATUSES])
                    if actual != initial[i][n]:
                        raise RuntimeError(f"{name}: reset replay differs at {n}")
                reset_checks[name] = {
                    "nonfinite_input_status": code, "nonfinite_state_unchanged": True,
                    "retained_state_valid_at_restart_without_reset": bool(retained.valid),
                    "reset_replayed_samples_identically": 250,
                }
    finally:
        libraries.clear()
    if source_inventory() != before:
        raise RuntimeError("Stage 8B source changed; stop")
    if hashlib.sha256(Path(__file__).read_bytes()).hexdigest() != probe_hash:
        raise RuntimeError("Probe source changed; stop")
    baseline()
    result = {
        "description": "First 12000 samples of existing benchmark workload, unpaced on host",
        "sample_period_s": 0.005,
        "milestones": milestones,
        "reset_and_invalid": reset_checks,
        "limitations": [
            "Host outputs are not ARM target expectations or tolerance-qualified.",
            "C execution uses a host compiler and host math; angle generation uses Python math.",
            "Each successful pipeline call invokes eight modules by source inspection, not dynamic branch coverage.",
            "The integrated pipeline fixes regulator Ki at zero.",
            "A finite observation is not a bound or physical validation.",
        ],
        "source_sha256": before,
        "probe_sha256": probe_hash,
    }
    with dest.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
        stream.write("\n")
    print(json.dumps({"milestones": milestones, "reset_and_invalid": reset_checks}, indent=2))


if __name__ == "__main__":
    main()
