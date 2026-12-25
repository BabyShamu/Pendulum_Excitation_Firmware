import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COMPILER = Path(
    r"C:\ProgramData\MATLAB\SupportPackages\R2026b"
    r"\3P.instrset\mingw_w64.instrset\bin\gcc.exe"
)


def test_actual_parser_and_shadow_lifecycle(tmp_path):
    source = (ROOT / "src" / "main.c").read_text(encoding="utf-8")
    start = source.index("static uint8_t PracticalAfParseUnsigned(const char *text, unsigned long *value)\n{")
    end = source.index("\nstatic void PrintLiveTelemetry(void)\n{", start)
    (tmp_path / "af_parser.inc").write_text(source[start:end], encoding="utf-8")
    start = source.index("typedef struct\n{\n    practical_af_state_t controller;")
    end = source.index("\nstatic uint8_t g_afDiagnosticPending;", start)
    typedef = source[start:end]
    start = source.index("static void CapturePracticalAfDiagnostics(")
    end = source.index("\nstatic uint8_t PracticalAfParseUnsigned(", start)
    firmware_id = next(line for line in source.splitlines() if line.startswith("#define FIRMWARE_ID "))
    (tmp_path / "af_report.inc").write_text(firmware_id + "\n" + typedef + "\n" + source[start:end], encoding="utf-8")
    start = source.index("static uint8_t AppendAfStatus(")
    end = source.index("\nstatic void PrintPracticalAdaptiveFourierConfig(", start)
    (tmp_path / "af_status.inc").write_text(source[start:end], encoding="utf-8")
    start = source.index("static uint8_t PracticalAfForegroundAllowed(void)\n{")
    end = source.index("\nstatic void FormatUint64Decimal(", start)
    (tmp_path / "af_foreground.inc").write_text(source[start:end], encoding="utf-8")

    names = ("practical_adaptive_fourier", "adaptive_pll", "fourier_scheduler",
             "actuator_compensation", "excitation_scaling", "fourier_command",
             "amplitude_regulator", "low_amplitude_protection")
    dirs = [ROOT / "lib" / name / "src" for name in names]
    passive = ROOT / "diagnostics" / "adaptive_pll_passive"
    sources = [ROOT / "validation" / "stage9_1" / "shadow_tests.c"]
    sources += [directory / f"{name}.c" for directory, name in zip(dirs, names)]
    sources += [passive / "src" / "diag_pll_integration.c",
                passive / "src" / "diag_scheduler.c",
                passive / "src" / "diag_timebase.c"]
    executable = tmp_path / "shadow_tests.exe"
    env = os.environ.copy()
    env["PATH"] = str(COMPILER.parent) + os.pathsep + env.get("PATH", "")
    subprocess.run(
        [str(COMPILER), "-std=c11", "-O2", "-fno-fast-math", "-ffp-contract=off",
         "-Wall", "-Wextra", "-Werror", "-pedantic", f"-I{tmp_path}",
         f"-I{passive / 'include'}", *(f"-I{directory}" for directory in dirs),
         *(str(path) for path in sources), "-o", str(executable), "-lm"],
        env=env, check=True,
    )
    subprocess.run([str(executable)], env=env, check=True)
