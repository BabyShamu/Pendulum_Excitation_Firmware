# Candidate C: proposed first target test

**Status: blocked.** The user identifies the board as `NUG474RE$AT4`,
reports USB power and confirms actuator isolation. MCU marking, PA2
routing, temperature and clock evidence were not supplied or independently
verified. Nominal 170 MHz derived from HSI16 has no demonstrated positive
frequency margin below the device's 170 MHz maximum. A board-specific
assessment must show the actual HSI/PLL clock stays in specification
through startup and the operating range, or a separately approved lower
clock diagnostic must be prepared. This report does not authorize hardware
access. On 2026-12-24 the user approved the provisional numerical screening
thresholds and the proposed 300-second timeout for the short test.

## Images

The existing 12,000-sample [BIN](build170_fault_review/mixed_softfp/benchmark.bin)
has SHA-256 `cf6268610f5c1398e3733f8e7d673a6c227d963cab6f4f2213089eec8ff6edff`.
The 3,000-sample first-test [BIN](build170_short_c/benchmark.bin) has
SHA-256 `e8f1676455c1e2884735a09d85ca8fd6c3d3ec6ae78ef5a8b8e8e1df073d1470`;
its [ELF](build170_short_c/benchmark.elf) has SHA-256
`a88760e024ac15343dbe6493d44b61827061f366d95466c8c537b3e4a3e09619`.
Its build ID is `468471a3e04aa673`; the 12,000-sample ID is
`78c0d7d13e3a4444`. Use the full hash to identify each image.
[Manifest](build170_short_c/manifest.json) records commands and hashes.

The [short builder](build_short_candidate_c.py) verifies the previous
artifacts, generates a copy with the sole C-source change from a 12,000 to
a 3,000 iteration loop, recompiles only that benchmark object and relinks
Candidate C against the same objects and toolchain. It preserves prior
images. The new build uses 50,588 B flash and 21,312 B linker RAM, including
16 KiB reserved normal stack and 1 KiB static emergency fault stack.

## Static checks and limits

* HSI16 / 4 × 85 / 2 produces nominal 170 MHz; boost range 1, four
  flash wait states and the intermediate AHB / 2 switch are configured.
  AHB/APB are then /1. `SystemCoreClockUpdate()` checks register-derived,
  **not measured**, frequency. The
  [device datasheet](https://www.st.com/resource/en/datasheet/stm32g474re.pdf)
  specifies a maximum 170 MHz clock. ST's
  [HSI application note](https://www.st.com/resource/en/application_note/an5067-how-to-optimize-stm32-mcus-internal-rc-oscillator-accuracy-stmicroelectronics.pdf)
  describes typical factory-calibrated HSI error and its temperature and
  voltage dependence: a typical ±1% statement is not a guaranteed bound
  for this board. A post-startup UART measurement alone cannot demonstrate
  safe startup or the full operating range.
* USART2 uses HSI16, PA2 AF7, BRR 139 and nominal 115200 baud; pin routing
  must be checked against the board revision and solder bridges.
  [ST's MB1367 manual](https://www.st.com/content/ccc/resource/technical/document/user_manual/group1/b2/79/ff/9e/f2/ea/44/cb/DM00556337/files/DM00556337.pdf/jcr:content/translations/en.DM00556337.pdf)
  documents VCP routing to PA2/PA3 by default. ST calls the default route
  LPUART1; the VCP wire carries the PA2 signal independently of which MCU
  alternate function drives it. Confirm the actual board wiring.
* Candidate C uses `-Os -mfpu=fpv4-sp-d16 -mfloat-abi=softfp`, matching
  softfp multilibs; disassembly includes `vmul.f32` and `vadd.f32`.
  Startup enables CP10/CP11; double operations still use software. Actual
  FPU, clock, UART and counter behavior remain untested.
* Normal interrupts are masked; linked symbols and source show no actuator
  control, production motion, sensor acquisition or telemetry. This does
  not establish physical isolation. Clock/UART polls are bounded. Faults
  attempt `FAULT,1`–`FAULT,4` using an emergency stack, but early faults,
  UART failure, failed exception entry and unexpected IRQ/NMI can yield no
  report. The main loop has no wall-clock watchdog.
* At nominal frequency, DWT resolution is about 5.88 ns and TIM2 is 1 MHz.
  Modulo subtraction handles a single DWT wrap; calls of 25 s or longer
  by TIM2 are rejected. A hang or whole TIM2 wrap is not guaranteed to be
  caught. Both clock and time conversion require actual target evidence.
  Stack watermarking is observational, not a proof of maximum stack use.

## Proposed numerical screening at 3,000 samples

Compare to the **mixed host** 3,000-sample reference, not binary64 or
MATLAB bit patterns. The proposal is four binary32 ULPs at the 15-second
host-output magnitude for phase, frequency, amplitude and scaling; four
ULPs at unity for rho/lambda; and four binary32 ULPs at the raw-request
magnitude, converted consistently from metres to millimetres for command.
These are deliberately tight diagnostic **investigation triggers**, not a
proven host/ARM error bound or relaxed MATLAB reference gate. Different
math libraries, accumulated state and branch boundaries can exceed them.

| Field | Proposed absolute tolerance |
|---|---:|
| phase (rad) | 3.0517578125e-5 |
| frequency (rad/s) | 1.9073486328125e-6 |
| amplitude (rad) | 2.384185791015625e-7 |
| scaling | 2.384185791015625e-7 |
| rho | 4.76837158203125e-7 |
| raw (m) | 1.862645149230957e-9 |
| command (mm) | 1.862645149230957e-6 |
| lambda | 4.76837158203125e-7 |

These are in [proposed_short_c_tolerances.json](proposed_short_c_tolerances.json)
and were approved as provisional screening triggers, not validated
host/ARM bounds. They apply only to the 3,000-sample milestone,
not every sample or the 6,000/12,000 milestones. The earlier mixed-versus-
binary64 maximum governed-request differences were 0.00223, 0.00415 and
0.00630 mm at 15, 30 and 60 simulated seconds, respectively; these are
different comparisons and cannot justify widening target-versus-host
tolerances. Archived replay mixed-versus-MATLAB maximum was about
0.001384 mm; the binary64 fixture gate is unchanged. Neither agreement nor
these thresholds proves numerical constraint conservatism or physical
actuator performance.

## Proposed operator sequence, after separate approval

1. Confirm board/MCU revision, supply and allowed temperature range; prove
   clock limits **before** running the nominal 170 MHz image. With power
   removed, disconnect and independently verify motor-driver power, motor
   and all motion-capable connections; confirm board/debugger/PA2 routing
   and safe shared ground. Do not rely on software to isolate actuators.
2. Verify the short BIN hash above. After separate authorization, start
   capturing 115200-baud USART2 TX from reset. The user-approved initial
   external abort timeout is 5 minutes; it is not a
   prediction of execution time. Computation is unpaced and all report
   output occurs **after** it finishes. If unsafe behavior, timeout,
   missing/truncated output or `FAULT` occurs, stop and retain evidence.
3. Expect `STAGE8C170,mixed_softfp,468471a3e04aa673,170000000,115200`,
   one `W,0,3000,2818,460,0`, eleven `T,0,...` rows, one `N,0,...` row,
   and `END,0,3000,<stack>,<checksum>,<report_cycles>`. Compare real
   status/counts rather than assuming them. Counts 0–7 are per module,
   8 instrumented total, 9 plain total and 10 counter probe. The report
   checksum is not a numerical checksum.
4. Record min/mean/max and calls above 850,000 nominal cycles for IDs 8
   and 9, all per-component counts/timings, and the stack watermark.
   The computation-only 5 ms screening condition is zero overruns for
   both totals; exceedances are measurements, not guaranteed WCET or a
   full production deadline result. Report mean wrapper overhead as the
   paired instrumented-versus-plain mean difference with order/cache
   bias; do not subtract maxima. Record independently verified actual clock.
5. Verify the saved log without opening a port:
   `python validation\stage8c\verify_short_c.py --report <saved-log> --tolerances validation\stage8c\proposed_short_c_tolerances.json`.
   Investigate count, status, timing or numerical discrepancies; a valid
   watermark below 16 KiB is necessary but does not prove a stack bound.
   Only after short-run review and separate approval consider the existing
   full image and its 15/30/60-second cumulative snapshots. Its thresholds
   still need separate review.

Focused disconnected tests: `python -m pytest -q validation\stage8c\test_short_c.py`
reported **7 passed**, plus one third-party pytest deprecation warning.
They check generated source equivalence, actual fault-vector addresses,
synthetic reports, numerical mismatch and timing consistency. They do not
execute the STM32 firmware. Existing Stage 8B/8C evidence was not rerun.
Numerical conservatism, lifecycle and physical actuator-model blockers
remain unchanged.
