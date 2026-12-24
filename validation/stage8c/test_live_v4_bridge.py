import os
import subprocess
import tempfile
from pathlib import Path

from test_optimized_governor_v2_workload import COMPILER, GOVERNORS, MODULES, ROOT, STAGE8B

PROJECT = ROOT / "diagnostics" / "adaptive_fourier_benchmark"
LIVE = PROJECT / "pio_160_profile" / "live_v4"
PASSIVE = ROOT / "diagnostics" / "adaptive_pll_passive"


def test_synthetic_model_and_live_pll_bridge():
    with tempfile.TemporaryDirectory(prefix="live-v4-bridge-") as directory:
        executable = Path(directory) / "bridge.exe"
        includes = [LIVE, PASSIVE / "include", STAGE8B, GOVERNORS[0], PROJECT / "v170"]
        sources = [LIVE / name for name in ("test_bridge.c", "pipeline.c", "pll_bridge.c", "model.c")]
        sources += [ROOT / "validation" / "stage8c" / "v4_diagnostic_bypass.c",
                    PASSIVE / "src" / "diag_pll_integration.c"]
        for name in MODULES:
            folder = ROOT / "lib" / name / "src"
            includes.append(folder)
            sources.append(folder / f"{name}.c")
        command = [str(COMPILER), "-std=c11", "-O2", "-fno-fast-math", "-ffp-contract=off",
                   "-DPLL_SINGLE_PRECISION=1", "-DOFFLINE_HIGH_PRECISION=0",
                   "-Wall", "-Wextra", "-Werror", "-pedantic",
                   *(f"-I{path}" for path in includes), *(str(path) for path in sources),
                   "-o", str(executable), "-lm"]
        env = os.environ.copy()
        env["PATH"] = str(COMPILER.parent) + os.pathsep + env.get("PATH", "")
        subprocess.run(command, env=env, check=True)
        subprocess.run([str(executable)], env=env, check=True)
