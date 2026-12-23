import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
COMMISSIONING_SOURCE = (
    ROOT / "src" / "magnet_commissioning.c"
).read_text(encoding="utf-8")
GPIO_SOURCE = (ROOT / "src" / "magnet_gpio.c").read_text(encoding="utf-8")
PLATFORMIO_CONFIG = (ROOT / "platformio.ini").read_text(encoding="utf-8")


def function_body(source: str, name: str) -> str:
    signature = re.search(
        rf"(?m)^(?:static\s+)?[^;\n]*\b{re.escape(name)}\s*\([^;]*\)\s*\{{",
        source,
    )
    if signature is None:
        raise AssertionError(f"Firmware function {name} was not found")

    opening_brace = source.index("{", signature.start())
    depth = 0
    for index in range(opening_brace, len(source)):
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
            if depth == 0:
                return source[opening_brace + 1:index]
    raise AssertionError(f"Firmware function {name} has an unterminated body")


class FirmwareMagnetCommissioningTests(unittest.TestCase):
    def test_systick_interrupt_advances_the_hal_timebase(self) -> None:
        self.assertRegex(
            COMMISSIONING_SOURCE,
            r"(?m)^void SysTick_Handler\(void\)",
        )
        handler = function_body(COMMISSIONING_SOURCE, "SysTick_Handler")
        self.assertIn("HAL_IncTick();", handler)
        self.assertNotIn("Error_Handler", handler)
        self.assertNotIn("while", handler)

    def test_uart_transmission_timeout_covers_complete_messages(self) -> None:
        timeout = re.search(
            r"#define UART_TIMEOUT_MS\s+(\d+)U", COMMISSIONING_SOURCE
        )
        baudrate = re.search(
            r"#define UART_BAUDRATE\s+(\d+)U", COMMISSIONING_SOURCE
        )
        self.assertIsNotNone(timeout)
        self.assertIsNotNone(baudrate)
        if timeout is None or baudrate is None:
            self.fail("UART timing definitions were not found")
        longest_message = max(
            len(message)
            for message in re.findall(r'Uart_Write\("([^"]*)"\)', COMMISSIONING_SOURCE)
        )
        transmission_ms = longest_message * 10 * 1000 / int(baudrate.group(1))
        self.assertGreater(int(timeout.group(1)), transmission_ms)
        transmit = function_body(COMMISSIONING_SOURCE, "Uart_Write")
        self.assertIn("length, UART_TIMEOUT_MS) != HAL_OK", transmit)
        self.assertLess(
            transmit.index("Magnet_SetCommandedState(0U)"),
            transmit.index("Error_Handler()"),
        )

    def test_magnet_gpio_starts_low_before_enabling_output_mode(self) -> None:
        initialization = function_body(GPIO_SOURCE, "Magnet_GpioInit")
        self.assertIn("#define MAGNET_GPIO_PORT GPIOB", GPIO_SOURCE)
        self.assertIn("#define MAGNET_GPIO_PIN GPIO_PIN_5", GPIO_SOURCE)
        self.assertLess(
            initialization.index("HAL_GPIO_WritePin"),
            initialization.index("HAL_GPIO_Init"),
        )
        for setting in (
            "GPIO_MODE_OUTPUT_PP",
            "GPIO_PULLDOWN",
            "GPIO_SPEED_FREQ_LOW",
        ):
            self.assertIn(setting, initialization)
        self.assertIn("g_magnetCommandedState = 0U", initialization)

    def test_commanded_state_api_tracks_only_software_commands(self) -> None:
        set_state = function_body(GPIO_SOURCE, "Magnet_SetCommandedState")
        get_state = function_body(GPIO_SOURCE, "Magnet_GetCommandedState")
        self.assertIn("g_magnetCommandedState = (on != 0U) ? 1U : 0U", set_state)
        self.assertIn("HAL_GPIO_WritePin", set_state)
        self.assertIn("return g_magnetCommandedState", get_state)
        self.assertNotIn("HAL_GPIO_ReadPin", get_state)

    def test_correlated_magnet_commands_parse_ids_and_report_commanded_state(self) -> None:
        handler = function_body(COMMISSIONING_SOURCE, "ProcessMaintenanceCommand")
        self.assertIn("strtoul(arguments, &idEnd, 10)", handler)
        self.assertIn('strcmp(command, "magnet_on")', handler)
        self.assertIn('strcmp(command, "magnet_off")', handler)
        self.assertIn('strcmp(command, "magnet_status")', handler)
        self.assertIn("Magnet_GetCommandedState()", handler)
        self.assertIn(
            "maintenance: id=%lu type=%s ok=1 state=%s commanded=1",
            handler,
        )

    def test_stop_commands_off_and_other_commands_are_rejected(self) -> None:
        process_line = function_body(COMMISSIONING_SOURCE, "ProcessLine")
        stop_branch = process_line[process_line.index('strcmp(line, "stop")'):]
        self.assertIn("Magnet_SetCommandedState(0U)", stop_branch)
        self.assertIn('strcmp(line, "help")', process_line)
        self.assertIn("command rejected: commissioning mode", process_line)
        self.assertIn("unsupported_command", function_body(
            COMMISSIONING_SOURCE, "ProcessMaintenanceCommand"
        ))

    def test_commissioning_environment_builds_only_isolated_firmware_sources(self) -> None:
        environment = PLATFORMIO_CONFIG.split(
            "[env:nucleo_g474re_magnet_test]", maxsplit=1
        )[1]
        self.assertIn("extends = env:nucleo_g474re", environment)
        self.assertIn("-DMAGNET_COMMISSIONING_MODE=1", environment)
        self.assertIn("-<*>", environment)
        self.assertIn("+<magnet_commissioning.c>", environment)
        self.assertIn("+<magnet_gpio.c>", environment)
        self.assertNotIn("+<main.c>", environment)
        self.assertIn(
            "#if defined(MAGNET_COMMISSIONING_MODE) && MAGNET_COMMISSIONING_MODE == 1",
            COMMISSIONING_SOURCE,
        )
        for forbidden_path in ("Home(", "Jog(", "ServoLatch", "StartParametricController"):
            self.assertNotIn(forbidden_path, COMMISSIONING_SOURCE)

    def test_initialization_keeps_magnet_off_and_avoids_motion_peripherals(self) -> None:
        main = function_body(COMMISSIONING_SOURCE, "main")
        self.assertLess(main.index("Magnet_GpioInit()"), main.index("Uart_Init()"))
        self.assertIn("mode=magnet state=off commanded=1", main)
        self.assertNotIn("HAL_Delay", COMMISSIONING_SOURCE)
        self.assertNotIn("HAL_TIM_", COMMISSIONING_SOURCE)


if __name__ == "__main__":
    unittest.main()
