import ctypes
import importlib.util
import math
import os
import subprocess
import tempfile
from pathlib import Path

from test_optimized_governor_v2_workload import (
    COMPILER, GOVERNORS, Input, MODULES, Output, ROOT, STAGE8B,
)

PROJECT = ROOT / "diagnostics" / "adaptive_fourier_benchmark"
BENCHMARK = PROJECT / "pio_160_profile"
LIVE = BENCHMARK / "live_v4"
PASSIVE = ROOT / "diagnostics" / "adaptive_pll_passive"


def test_v41_workload_and_single_pll():
    spec = importlib.util.spec_from_file_location("v41_generate", BENCHMARK / "v41_generate.py")
    generator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(generator)
    env = os.environ.copy()
    env["PATH"] = str(COMPILER.parent) + os.pathsep + env.get("PATH", "")
    with tempfile.TemporaryDirectory(prefix="v41-workload-") as directory:
        directory = Path(directory)
        scaling = ROOT / "lib" / "excitation_scaling" / "src"
        generated = directory / "excitation_scaling.c"
        generated.write_text(generator.scaling_source(
            (scaling / "excitation_scaling.c").read_text()), encoding="utf-8")
        includes = [LIVE, PASSIVE / "include", STAGE8B, GOVERNORS[0], PROJECT / "v170"]
        includes += [ROOT / "lib" / name / "src" for name in MODULES]
        common = [str(COMPILER), "-std=c11", "-O2", "-fno-fast-math", "-ffp-contract=off",
                  "-DPLL_SINGLE_PRECISION=1", "-DOFFLINE_HIGH_PRECISION=0",
                  "-Wall", "-Wextra", "-Werror", "-pedantic",
                  *(f"-I{path}" for path in includes)]
        common_sources = [LIVE / "pipeline.c", LIVE / "pll_bridge.c",
                          ROOT / "validation" / "stage8c" / "v4_diagnostic_bypass.c"]
        libraries = []
        try:
            for name in ("reference", "candidate"):
                sources = common_sources + [
                    generated if name == "candidate" and module == "excitation_scaling"
                    else ROOT / "lib" / module / "src" / f"{module}.c"
                    for module in MODULES]
                dll = directory / f"{name}.dll"
                subprocess.run(common + ["-shared"] + [str(s) for s in sources] +
                               ["-o", str(dll), "-lm"], env=env, check=True)
                lib = ctypes.CDLL(str(dll))
                libraries.append(lib)
                lib.offline_state_size.restype = ctypes.c_size_t
                lib.offline_reset.argtypes = [ctypes.c_void_p]
                lib.offline_step.argtypes = [ctypes.c_void_p, ctypes.POINTER(Input),
                                             ctypes.POINTER(Output)]
            assert libraries[1].v41_scaling_table_init() == 0
            states = [ctypes.create_string_buffer(lib.offline_state_size()) for lib in libraries]
            assert [lib.offline_reset(state) for lib, state in zip(libraries, states)] == [0, 0]
            valid = 0
            for n in range(3000):
                time = n * 0.005
                item = Input(time, 0.6 * math.cos(5.2 * time), 40 if n % 2000 < 1000 else 25,
                             7.5, 5 if n % 4000 < 2000 else 3,
                             int(n % 1200 >= 600), 1, int(n == 0))
                outputs = [Output(), Output()]
                results = [lib.offline_step(state, ctypes.byref(item), ctypes.byref(out))
                           for lib, state, out in zip(libraries, states, outputs)]
                assert results == [0, 0]
                assert bytes(outputs[0]) == bytes(outputs[1]), f"sample {n}"
                assert bytes(states[0]) == bytes(states[1]), f"state at sample {n}"
                valid += outputs[0].valid != 0
            assert valid == 2818
            print(f"\nV4.1 workload: 3000 identical complete outputs and states; valid={valid}")

            bridge = directory / "test_bridge.c"
            source = (LIVE / "test_bridge.c").read_text()
            bridge.write_text(source.replace(
                "int main(void)\n{", "int main(void)\n{\n"
                "    extern int v41_scaling_table_init(void);\n"
                "    assert(v41_scaling_table_init() == 0);", 1), encoding="utf-8")
            sources = [bridge, LIVE / "model.c", PASSIVE / "src" / "diag_pll_integration.c"]
            sources += common_sources + [
                generated if module == "excitation_scaling"
                else ROOT / "lib" / module / "src" / f"{module}.c" for module in MODULES]
            executable = directory / "bridge.exe"
            subprocess.run(common + [str(s) for s in sources] +
                           ["-o", str(executable), "-lm"], env=env, check=True)
            subprocess.run([str(executable)], env=env, check=True)
        finally:
            if os.name == "nt":
                import _ctypes
                for lib in libraries:
                    _ctypes.FreeLibrary(lib._handle)
