import csv
import ctypes
import importlib.util
import math
import os
import subprocess
from pathlib import Path

import test_scaling
from test_scaling import (
    HERE, INVALID_FREQUENCY, OK, OVERFLOW, PLL_INVALID,
    ROOT, SCALING, ScalingInput, ScalingOutput,
    SchedulerOutput, branch, make_case,
)

PROJECT = ROOT / "diagnostics" / "adaptive_fourier_benchmark" / "pio_160_profile"


def test_v41_fixture_equivalence():
    spec = importlib.util.spec_from_file_location("v41_generate", PROJECT / "v41_generate.py")
    generator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(generator)
    test_scaling.ScalingTests.setUpClass()
    test = test_scaling.ScalingTests("test_chart_reference_and_complete_offline_pipeline")
    library = None
    try:
        generated = Path(test.temp.name) / "excitation_scaling.c"
        generated.write_text(generator.scaling_source(
            (SCALING / "excitation_scaling.c").read_text()), encoding="utf-8")
        dll = Path(test.temp.name) / "v41.dll"
        subprocess.run(
            [str(test.compiler), "-std=c11", "-O0", "-fno-fast-math", "-ffp-contract=off",
             "-Wall", "-Wextra", "-Werror", "-pedantic", "-shared", "-I", str(SCALING),
             str(generated), "-o", str(dll), "-lm"], env=test.env, check=True)
        library = ctypes.CDLL(str(dll))
        candidate = library.excitation_scaling_evaluate
        candidate.argtypes = [ctypes.POINTER(ScalingInput), ctypes.POINTER(ScalingOutput)]
        candidate.restype = ctypes.c_int
        library.v41_scaling_table_init.restype = ctypes.c_int
        output = ScalingOutput()
        item = make_case()
        assert candidate(ctypes.byref(item), ctypes.byref(output)) == OVERFLOW
        item.pll_valid = False
        assert candidate(ctypes.byref(item), ctypes.byref(output)) == PLL_INVALID
        item.pll_valid = True
        item.frequency_rad_s = math.nan
        assert candidate(ctypes.byref(item), ctypes.byref(output)) == INVALID_FREQUENCY
        assert library.v41_scaling_table_init() == 0

        reference = test.scale
        cases = valid = 0
        max_residual = [-math.inf] * 4
        with (HERE / "matlab_reference.csv").open(newline="", encoding="ascii") as stream:
            for row in csv.DictReader(stream):
                mode, stroke = int(row["mode"]), float(row["stroke_mm"])
                coeff = [float(row[f"c{n}"]) for n in (1, 3, 5, 7, 9)]
                available = True
                if int(row["origin"]) in (-1, 0):
                    scheduled = SchedulerOutput()
                    status = test.schedule(float(row["amplitude_rad"]), True, stroke,
                                           mode, ctypes.byref(scheduled))
                    available = status in (0, 1)
                    coeff = list(scheduled.coefficients_mm)
                item = make_case(
                    coefficients_mm=(ctypes.c_float * 5)(*coeff),
                    frequency_rad_s=float(row["frequency_rad_s"]), stroke_mm=stroke,
                    mode=mode, pll_valid=bool(int(row["valid"])),
                    coefficients_available=available, actuator_tau_s=float(row["tauA_s"]),
                    regularizer_tau_s=float(row["tauR_s"]))
                test.apply_compensation(item)
                a, b = ScalingOutput(), ScalingOutput()
                ra = reference(ctypes.byref(item), ctypes.byref(a))
                rb = candidate(ctypes.byref(item), ctypes.byref(b))
                assert ra == rb and bytes(a) == bytes(b), f"fixture {cases}"
                if ra == OK:
                    valid += 1
                    assert branch(list(a.bounds), list(a.limits), item.margin, True) == \
                           branch(list(b.bounds), list(b.limits), item.margin, True)
                    for k in range(4):
                        residual = b.gain * b.bounds[k] - item.margin * b.limits[k]
                        max_residual[k] = max(max_residual[k], residual)
                cases += 1
        assert cases == 10204
        print(f"\nV4.1 fixtures: {cases}, valid={valid}, identical statuses/gain/bounds/"
              f"limits/branches; max numerical residuals={max_residual}")
        test.scale = candidate
        test.test_reference_and_candidate_input_policies()
        test.test_chart_reference_and_complete_offline_pipeline()
        assert library.v41_scaling_table_init() == 0
    finally:
        if os.name == "nt" and library is not None:
            import _ctypes
            _ctypes.FreeLibrary(library._handle)
        test_scaling.ScalingTests.tearDownClass()
