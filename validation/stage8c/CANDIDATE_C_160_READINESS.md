# Candidate C: nominal 160 MHz short benchmark

**Ready for separately approved, non-actuating target measurement**, subject
to the physical and electrical preflight below. No target execution, upload,
serial access or actuator operation has occurred.

## Image and preservation

* [BIN](build160_short_c/benchmark.bin): SHA-256
  `d3e0bb494f3477fab2b8f07cceef21f9017e06c909b2d298ebc28fa4764b9dc5`
* [ELF](build160_short_c/benchmark.elf): SHA-256
  `8a3b7138aa7092dca0d65a81407e29db2f5308a8290d699d228e99118d57142b`
* Build ID `c3703b90e16ec02c`; [manifest](build160_short_c/manifest.json)
  SHA-256 `cf1e151b8d8b2ce880d5fc82693eb425f57c6b8c91066b0495304c7152f4b2b8`.

The [builder](build160_short_c.py) verifies the previous 170 MHz artifacts
and recompiles only the short benchmark object; controller and fault-handler
objects are reused. The new source differs from the preserved 170 MHz short
source only in the clock, PLL multiplier, TIM2 prescaler, nominal deadline
and report identity constants. The 170 MHz images remain unchanged.

## Clock and runtime configuration

HSI16 / 4 × 80 / 2 gives nominal **160 MHz** SYSCLK/HCLK/APB1/APB2.
Range-1 boost, four flash wait states and the intermediate AHB / 2 clock
switch remain configured. ST's cached G4 LL implementation specifies four
wait states for boost HCLK >136 to 170 MHz.

Using [STM32G474 datasheet DS12288 Rev 6, tables 43 and 46](https://www.st.com/resource/en/datasheet/stm32g474re.pdf):
HSI16 is 15.88–16.08 MHz at 3.0 V/30 °C; characterized drift over
−40 to 125 °C is −2%/+1.5%, and over the table's supply range −0.1%/+0.05%.
A conservative combined calculation gives:

| Quantity | Calculated range | Applicable device limit |
|---|---:|---:|
| HSI16 | 15.54652–16.32924 MHz | Table 43 characterization |
| PLL input (HSI/4) | 3.88663–4.08231 MHz | 2.66–16 MHz |
| PLL VCO (input ×80) | 310.9304–326.5848 MHz | 96–344 MHz |
| PLL R / system / AHB / APBs | 155.4652–163.2924 MHz | 170 MHz maximum in boost |

This combines the worst listed deviations conservatively; table 43 values
are guaranteed by characterization, not per-board measurements. It
assumes factory/reset HSI calibration, valid device operating voltage and
temperature, and no external trim. VDD/VDDA device limits are 1.71–3.6 V;
the actual device grade, board supply, environment and clock still need
verification. `SystemCoreClockUpdate()` checks configured nominal values,
not oscillator frequency.

USART2 uses HSI16 directly, PA2 AF7, BRR 139 and nominal 115200 baud
(115107.9 with exact 16 MHz HSI). The combined characterized HSI envelope
would yield approximately 111845–117477 baud; communication with the
specific adapter remains a target check. TIM2 prescaler 159 gives nominal
1 MHz. DWT resolution is nominally 6.25 ns and wraps in 26.84 s. A
25-million-TIM2-tick interval corresponds to 4,000,000,000 DWT cycles,
less than one 32-bit wrap; the guard cannot detect a hang or a whole
TIM2 wrap. The diagnostic flags calls **above 800,000 cycles**, equal to
5 ms only at the nominal clock. Measure the actual clock before converting
cycle maxima to time; the aggregate overrun count cannot be reconstructed
at a different threshold from its summaries alone.

The effective configuration remains Cortex-M4 `-Os -mfpu=fpv4-sp-d16
-mfloat-abi=softfp`, with matching libraries and linked `vmul.f32` and
`vadd.f32` instructions; double operations remain software. Main masks
normal interrupts. No production motion/actuator paths are linked. The
image uses 50,588 B flash and 21,312 B linker RAM, including 16 KiB
normal stack and a separate 1 KiB fault stack. The stack watermark is
an observation, not a proven worst-case bound. Strong fault handlers
attempt bounded `FAULT,1`–`FAULT,4` output; early faults, failed UART or
failed exception entry can still produce no output. There is no internal
wall-clock watchdog.

## Proposed upload and first test — separate authorization required

1. Confirm the reported Nucleo board/MCU, valid VDD and temperature, PA2
   virtual-COM routing, and the user's reported physical actuator/motor
   isolation with power removed. Disconnect all motion-capable drivers and
   motor power. Do not rely on software isolation.
2. Verify the BIN hash above. After separate approval, use the approved
   ST-LINK programming tool to program that BIN at flash address
   `0x08000000`; use its readback/verify function. Capture USART2 TX at
   **115200 8N1** from reset. Preserve the approved external **300-second**
   abort timeout. No serial or programming action is authorized yet.
3. This unpaced 3,000-sample run represents 15 simulated seconds; output
   appears only after computation. Expect header
   `STAGE8C160,mixed_softfp,c3703b90e16ec02c,160000000,115200`,
   `W,0,3000,2818,460,0`, eleven `T,0,...` rows, one `N,0,...` row, and
   `END,0,3000,<stack>,<checksum>,<report_cycles>`. The checksum is not a
   numerical-output checksum. A mismatch triggers investigation.
4. Record min/mean/max and nominal overrun counts for total IDs 8 and 9;
   IDs 0–7 are component timings and 10 is the counter probe. Verify actual
   HSI/system frequency using an independently approved method, e.g. a
   calibrated, non-loading PA2 baud measurement where practical; HCLK is
   10 × HSI and TX baud is HSI / 139. Use actual clock to interpret maxima
   and retain raw cycles. This excludes production interrupts, sensor I/O
   and telemetry; finite measurements are not WCET.
5. Apply the previously approved provisional 3,000-sample mixed-host
   thresholds to the saved log using:

   `python validation\stage8c\verify_short_c.py --report <saved-log> --manifest validation\stage8c\build160_short_c\manifest.json --clock-mhz 160 --tolerances validation\stage8c\proposed_short_c_tolerances.json`

   The verifier's `computation_budget_met` uses the **nominal** 800,000-cycle
   threshold; check actual-clock timing separately. Record the stack
   watermark and raw report. Stop on any fault, missing/truncated report,
   unsafe clock/supply, timeout or unexpected behavior. Numerical and
   branch mismatches require investigation; they are not physical-motion
   results or proof of numerical conservatism.

The unchanged outstanding production issues include scaling/governor
conservatism, nonzero-Ki lifecycle, fault policy and physical actuator
validation.

Focused disconnected verification: **11 tests passed** for the short
workload, 160 MHz constants and bounds, linked fault vectors and synthetic
report parsing; one third-party pytest deprecation warning was emitted.
No target execution or oscillator measurement is implied.
