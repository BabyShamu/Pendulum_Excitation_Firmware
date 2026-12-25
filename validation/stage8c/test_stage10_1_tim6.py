import os
import subprocess

from test_optimized_governor_v2_workload import COMPILER, ROOT


def compile_and_run(tmp_path, source, includes, extra_flags=()):
    library = ROOT / "lib" / "af_virtual_steps" / "src"
    executable = tmp_path / "stage101.exe"
    env = os.environ.copy()
    env["PATH"] = str(COMPILER.parent) + os.pathsep + env.get("PATH", "")
    subprocess.run(
        [str(COMPILER), "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
         "-pedantic", *extra_flags, *(f"-I{path}" for path in includes), f"-I{library}",
         str(source), str(library / "af_virtual_steps.c"),
         str(library / "af_virtual_plan.c"), str(library / "v4_trajectory.c"),
         str(library / "af_virtual_metrics.c"),
         "-o", str(executable), "-lm"],
        check=True, env=env,
    )
    subprocess.run([str(executable)], check=True, env=env)


def test_virtual_scheduler_reversal_and_faults(tmp_path):
    compile_and_run(tmp_path, ROOT / "validation" / "stage8c" / "stage10_1_virtual_tests.c", [])


def test_actual_estop_monitor(tmp_path):
    source = (ROOT / "src" / "main.c").read_text(encoding="utf-8")
    start = source.index("static void EstopTrip(void)\n{")
    end = source.index("\nvoid SysTick_Handler(void)\n{", start)
    (tmp_path / "stage101_estop.inc").write_text(source[start:end], encoding="utf-8")
    start = source.index("void TIM6_DAC_IRQHandler(void)\n{")
    end = source.index("\nvoid HAL_UARTEx_RxEventCallback", start)
    (tmp_path / "stage101_estop_irq.inc").write_text(source[start:end], encoding="utf-8")
    start = source.index("static uint8_t StepOne(uint32_t hz, uint8_t stopUpper, uint8_t stopLower)\n{")
    end = source.index("\nstatic void ClosedLoopTimerScheduleUs", start)
    (tmp_path / "stage101_estop_step.inc").write_text(source[start:end], encoding="utf-8")
    start = source.index("static uint8_t CompleteHome(uint32_t spanSteps)\n{")
    end = source.index("\nstatic void Home(void)\n{", start)
    (tmp_path / "stage101_estop_home.inc").write_text(source[start:end], encoding="utf-8")
    line = source.index("static void ProcessLine(char *line)\n{")
    start = source.index('    if (strcmp(line, "estop status") == 0)\n', line)
    end = source.index("\n    if (g_virtualDiagnosticSession != 0U)\n", start)
    (tmp_path / "stage101_estop_commands.inc").write_text(source[start:end], encoding="utf-8")
    compile_and_run(tmp_path, ROOT / "validation" / "stage8c" / "stage10_estop_tests.c",
                    [tmp_path])


def _run_actual_virtual_tim6_and_command_guard(tmp_path, extra_flags=()):
    source = (ROOT / "src" / "main.c").read_text(encoding="utf-8")
    start = source.index("typedef struct\n{\n    uint32_t time_us;\n    int32_t position_steps;\n    af_virtual_edge_t edge;\n} VirtualDiagnosticEdge;")
    end = source.index("\nstatic uint8_t g_recording", start)
    (tmp_path / "stage101_globals.inc").write_text(source[start:end], encoding="utf-8")
    start = source.index("static const uint32_t g_afCommissioningLock =")
    end = source.index("\nstatic uint8_t PhysicalGeometryReady(void)\n{", start)
    (tmp_path / "stage101_gate.inc").write_text(source[start:end], encoding="utf-8")
    start = source.index("static uint8_t PhysicalGeometryReady(void)\n{")
    end = source.index("\nstatic void ClosedLoopActuatorStop(void)\n{", start)
    (tmp_path / "stage101_functions.inc").write_text(source[start:end], encoding="utf-8")
    start = source.index("void TIM6_DAC_IRQHandler(void)\n{")
    end = source.index("\nvoid TIM7_DAC_IRQHandler(void)\n{", start)
    (tmp_path / "stage101_irq.inc").write_text(source[start:end], encoding="utf-8")
    start = source.index("static uint8_t UartConsoleMotionIdle(void)\n{")
    end = source.index("\nstatic void GPIO_Init(void)\n{", start)
    (tmp_path / "stage101_polluart.inc").write_text(source[start:end], encoding="utf-8")
    line = source.index("static void ProcessLine(char *line)\n{")
    start = source.index("    if (g_virtualDiagnosticSession != 0U)\n", line)
    end = source.index("\n    if (PracticalAfCommandAllowed(line, length)", start)
    (tmp_path / "stage101_guard.inc").write_text(source[start:end], encoding="utf-8")
    compile_and_run(tmp_path, ROOT / "validation" / "stage8c" / "stage10_1_tim6_tests.c",
                    [tmp_path], extra_flags)


def test_actual_virtual_tim6_and_command_guard(tmp_path):
    _run_actual_virtual_tim6_and_command_guard(tmp_path)


def test_low_stroke_commissioning_profile(tmp_path):
    _run_actual_virtual_tim6_and_command_guard(tmp_path, ("-DAF_LOW_STROKE_COMMISSIONING=1",))
