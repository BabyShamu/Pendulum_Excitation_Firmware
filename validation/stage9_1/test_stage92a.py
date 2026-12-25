import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COMPILER = Path(
    r"C:\ProgramData\MATLAB\SupportPackages\R2026b"
    r"\3P.instrset\mingw_w64.instrset\bin\gcc.exe"
)


def test_actual_rx_format_and_speed_ramp(tmp_path):
    source = (ROOT / "src" / "main.c").read_text(encoding="utf-8")
    sections = (
        ("void HAL_UARTEx_RxEventCallback(", "\nstatic void UartTxKick("),
        ("void HAL_UART_ErrorCallback(", "\nvoid HAL_UART_TxCpltCallback("),
        ("static uint8_t ClockInit160(", "\nstatic void UpdateSpeedRamp("),
        ("static void UpdateSpeedRamp(", "\nint main(void)"),
        ("static void FormatUint64Decimal(", "\nstatic void UpdatePracticalAdaptiveFourier("),
        ("static uint8_t UartConsoleMotionIdle(void)\n{", "\nstatic void GPIO_Init(void)\n{"),
        ("static uint8_t ProcessControllerRequest(char *line)\n{", "\nstatic void ProcessLine(char *line)\n{"),
    )
    extracted = "\n".join(source[source.index(start):source.index(end, source.index(start))]
                           for start, end in sections)
    (tmp_path / "stage92a_actual.inc").write_text(extracted, encoding="utf-8")
    executable = tmp_path / "stage92a_tests.exe"
    env = os.environ.copy()
    env["PATH"] = str(COMPILER.parent) + os.pathsep + env.get("PATH", "")
    subprocess.run(
        [str(COMPILER), "-std=c11", "-Wall", "-Wextra", "-Werror", "-pedantic",
         f"-I{tmp_path}", str(ROOT / "validation" / "stage9_1" / "stage92a_tests.c"),
         "-o", str(executable)],
        env=env, check=True,
    )
    subprocess.run([str(executable)], env=env, check=True)
