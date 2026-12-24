# VS Code: isolated 160 MHz PlatformIO benchmark

Open the **folder** [pio_160](pio_160) in a new VS Code window using
**File > Open Folder**. Select the sole environment,
`benchmark_160_mixed_softfp`, in PlatformIO. The standard PlatformIO Build
and Upload buttons compile and upload this benchmark, not the root project.
The older `benchmark_160.code-workspace` and its tasks use a prebuilt image;
do not open that workspace for this workflow.

Before using Upload, review the project and confirm the Nucleo G474RE and
physical isolation with power removed. Disconnect all motion-capable drivers
and motor power: software isolation is not a substitute. Upload uses ST-LINK,
verifies the programmed image, then resets and starts it immediately. Build
alone does not upload or access the board.

Connect PuTTY to the board's USART2/PA2 virtual COM port at **115200 8N1**,
with flow control disabled, before upload or reset. From reset the diagnostic
attempts to emit:

```text
INIT,uart_ready,115200
INIT,clock_config_begin
INIT,clock_ready,160000000
INIT,stack_ready
INIT,counters_ready
INIT,workload_start,3000
```

An initialization failure after UART setup attempts `INIT,error,<code>`;
the existing fault handler attempts `FAULT,1` through `FAULT,4`. The normal
report follows the workload, with build ID `pio160_startup_v1`. Messages
are sent only once: if PuTTY connects late, reset the isolated board while
the terminal is open. A blank terminal can still mean an early fault, UART
initialization failure, incorrect COM port or PA2 routing, or terminal
wiring/settings. The UART timeouts cannot report a failed UART over itself.
Retain the external 300-second timeout described in the
[measurement procedure](../../validation/stage8c/CANDIDATE_C_160_READINESS.md).

This project compiles the 160 MHz, 3,000-sample mixed-softfp candidate with
the preserved linker script and fault handler. Its explicitly selected inputs
are the offline pipeline and computational modules; no production main or
actuator driver is compiled. It uses the installed STM32CubeG4 CMSIS files
and PlatformIO GCC ARM toolchain 1.120301.0. It depends on the surrounding
repository and the installed packages, so copying this folder alone is
insufficient. The new image differs from the prebuilt Candidate C and its
old hash and build ID do not apply. The extra `INIT` rows also mean the old
output verifier may not accept an unmodified capture.

PlatformIO's RAM summary excludes the reserved 16 KiB stack and 512-byte
heap; inspect the linker sections when assessing total reserved RAM. The
build retains the candidate's linker warnings about unused newlib syscall
stubs and its RWX load segment.
