# Stage 8C.1: revised disconnected 170 MHz benchmark

## Status

Three isolated diagnostic images were built and linked. They have **not**
been executed on an STM32. They are candidates for review, not approved for
upload; Stage 8C.2 requires separate approval. No hardware, serial port,
actuator, firmware upload, physical motion, or package installation was used.
The [previous 16 MHz builds](build/manifest.json) and prior validation
artifacts remain unchanged.

| Candidate | Configuration | Build | Flash | Linker RAM | BIN SHA-256 |
|---|---|---|---:|---:|---|
| A `high_soft` | binary64, software FP | linked | 49,104 B | 20,368 B | `b024a90f75cd50f47b098d5481a00b1d4c6f7f1b2326a9c0e425a19818ab74ec` |
| B `mixed_soft` | mixed precision, software FP | linked | 53,436 B | 20,280 B | `aaafa673ced00f84066d904926bc4cc7386437c3c5c814eeb70a0a43109e22e1` |
| C `mixed_softfp` | mixed precision, single-precision hardware FP, softfp ABI | linked | 50,316 B | 20,272 B | `43e491b6b7df090f090cbced1040e6e47896ca78760ef3c9544e9c991591c103` |

Flash is out of 512 KiB and linker RAM out of 128 KiB. RAM includes `.data`,
`.bss`, a 16 KiB minimum stack reservation and a 512 B minimum heap
reservation. The resulting ELF files, BIN files, maps, symbol tables,
disassemblies, stack files, compiler commands, hashes and warnings are in
[the build manifest](build170_verified/manifest.json). The image table reports
hashes of BIN files, not ELF files. Source identifier `044c17036aef24b8`
is derived from the two diagnostic source hashes and is not an image hash.

## Diagnostic-owned clock and UART

[The diagnostic](../../diagnostics/adaptive_fourier_benchmark/v170/benchmark.c)
checks reset HSI, configures voltage range 1 boost, checks `VOSF`, and sets
and reads back flash **4 wait states**. It configures HSI16 / 4 x 85 / 2:
4 MHz PLL input, 340 MHz VCO and nominal 170 MHz SYSCLK. It verifies
PLL-ready and clock-source status, uses an intermediate AHB /2 step before
switching to AHB /1, and selects APB1/APB2 /1. `SystemCoreClockUpdate()` is
checked for 170 MHz; this checks register-derived nominal frequency, not
oscillator accuracy or voltage.

The cached ST `stm32g4xx_ll_utils.c` specifies a 2.66–16 MHz PLL input,
64–344 MHz VCO, up to 170 MHz SYSCLK and 4 wait states for boost at this
frequency; the cached `stm32g4xx_hal_rcc.c` describes the intermediate AHB
step and 170 MHz APB limits. The cached `stm32g4xx_hal_pwr_ex.c` documents
range 1 boost and VOSF handling. See also the
[STM32G474RE datasheet](https://www.st.com/resource/en/datasheet/stm32g474re.pdf).
Actual supply, oscillator accuracy and temperature remain to be verified:
an uncalibrated HSI nominally at the maximum frequency does not establish
that instantaneous device frequency stays within its specified maximum.
Production clock initialization is not modified.

USART2 is TX-only on PA2, selects HSI16 independently via `USART2SEL_1`, and
sets BRR 139 for nominal 115200 baud (approximately 115108 baud at exactly
16 MHz). All clock-ready and UART polling loops have finite iteration
bounds. When UART initialization succeeds, detected errors are reported
in the completion line. If HSI or UART itself fails there may be no
external message; `failure_code` remains debugger-visible. Unexpected
faults still use the startup default fault handler and may not emit a
completion line. These are limitations, not evidence of error recovery.

## Build and floating point

All three use cached GCC 12.3.1, Cortex-M4 Thumb, `-Os`,
`-fno-fast-math`, `-ffp-contract=off`, and the same eight controller
libraries and unchanged Stage 8B pipeline. A uses generated binary64
compensation, scaling and waveform components. B and C use the existing
mixed-precision path. A and B use `-mfloat-abi=soft` and
`thumb/v7e-m/nofp` runtime libraries. C consistently compiles and links all
objects with `-mfpu=fpv4-sp-d16 -mfloat-abi=softfp`, selecting
`thumb/v7e-m+fp/softfp` libraries. Its attributes report VFPv4 single
precision, and disassembly contains `vmul.f32` and `vadd.f32`; `SystemInit`
enables CP10/CP11 before main. Double arithmetic remains software-based.
No target numerical equivalence or speedup has been established.

Each link retains the cached toolchain's `_close`, `_lseek`, `_read`,
`_write` nosys warnings and an RWX LOAD-segment warning. Undefined symbol
lists are empty. Symbol checks found no linked production motion, servo,
stepper, magnet or HAL actuator calls, and no malloc or `_sbrk`. This is
static isolation evidence, not proof of target runtime safety.

## Workloads and verification

The [shared workload](../../diagnostics/adaptive_fourier_benchmark/v170/workload.h)
generates the already validated 12,000-sample sequence at a 5 ms simulated
period, with cumulative snapshots at 3,000, 6,000 and 12,000. It includes
PLL startup/acquisition, LP3/LP5 changes, regulator enable/disable, target
changes and governor limiting. Each successful computation invokes all
eight modules; the first 182 samples were PLL-invalid in the accepted host
run, where some costly computation is gated. `Ki=0` remains fixed in the
unchanged integrated pipeline. Nonzero-Ki lifecycle, unavailable/stale
metadata, governor fallback-failure and other boundary workloads are not
claimed as covered.

For each supplied input, the diagnostic copies the controller state and
executes two independent steps: first without component statistics, then
with component statistics. Their complete zero-initialized output structs
must match byte-for-byte **within that same image** or failure 24 is
reported. The instrumented state proceeds to the next sample. This paired
check does not claim bit-identical results between host and target.

Each snapshot reports the sample, valid, limited and fallback-false counts,
and binary64 bit patterns for phase, frequency, amplitude, scaling,
regulator gain, raw request, governed request and governor lambda. The
separate [offline report verifier](verify_170_output.py) compares a saved
report to [host milestones](duration_probe_results.json); it does not open
a port. It requires explicitly supplied, independently reviewed absolute
tolerances for every numerical field and checks candidate/source identity,
completion, counts and timing-row consistency. A count mismatch or
numerical excess is a failure requiring investigation, not automatic
evidence of a hardware defect. No new target tolerance has been approved.
The additional volatile checksum mixes sample index and scheduler status;
it is not a floating-point output checksum. No target output has yet been
collected.

## Timing and stack instrumentation

DWT cycle counting and TIM2 are initialized and checked for forward
progress. TIM2 is an internal free-running 32-bit 1 MHz counter; no TIM2
output pin or IRQ is enabled. DWT measures each complete paired pipeline
call and each component in the instrumented call. Aggregates include
count, sum, minimum, maximum and count over 850,000 nominal cycles (5 ms).
Mean can be calculated from sum/count; percentiles are not collected.
Synthetic input generation, state copy, snapshotting and UART are outside
the computation measurements. The instrumented total includes wrapper and
statistics-update overhead; component timings must not be summed into it.
The paired plain versus instrumented measurements provide a way to assess
overhead, but the plain call always runs first, so cache/order effects are
not eliminated. Raw statistics must be retained; subtracting independent
maxima does not yield a worst-case overhead.

At nominal 170 MHz, DWT resolution is approximately 5.88 ns and wraps every
25.2645 s. Unsigned subtraction handles rollover for an individual
measurement shorter than one wrap. TIM2 rejects measured calls at or above
25 s; its own unsigned subtraction handles a single wrap, but an interval
lasting an exact whole 71.6-minute TIM2 wrap or more can be ambiguous.
The guard cannot detect a hung CPU or prove behavior for arbitrarily long
intervals. Hardware clock, counter behavior and actual overhead require
target verification. The reported UART cycle duration excludes the final
`END` line and its final transmit-complete wait; it is not the complete
reporting latency.

The diagnostic linker script reserves 16 KiB stack and asserts that the
stack region does not overlap static data or the minimum heap. It marks
the inactive stack below current MSP, leaving a 512 B untouched buffer,
then reports a high-water estimate and checks the lowest sentinel. This is
observational instrumentation, not an MPU boundary or proof against an
overflow; initialization/startup and coincidental pattern values can be
missed. On the observed governor call chain, `.su` frame sums are
approximately 1,888 B for A and 1,632 B for B/C, before math-library frames
and exceptions. The 16 KiB reservation is a conservative preparation
choice relative to those partial sums, not a verified worst-case bound.
Target stack watermark, fault handling and production interrupt demand
remain unverified.

## Test evidence and remaining decisions

Four new focused tests passed: the complete 12,000-entry shared input
generator, interval/rollover guard, three synthetic candidate reports and
failure/incomplete-report rejection. Pylance syntax checks passed for the
build script and verifier. These tests exercise host code and synthetic
reports, **not the compiled STM32 images or real registers**. The previously
accepted 15/30/60-second host numerical runs and 23 focused regressions were
not repeated. [Final preservation verification](preservation_170_verified.json)
matched all five prior manifests, 103 Stage 8B v2 files, 50 historical
result hashes, 57 historical sizes/timestamps, and seven empty placeholders.
The new build independently verifies its 101 artifacts and 27 inputs.

Before any target execution, review the exact board and PA2 routing,
electrical isolation, HSI frequency/voltage assumptions at 170 MHz,
clock/DWT/TIM2 behavior, exception and reporting failure behavior, stack
watermark implementation, and independently chosen numerical tolerances.
Approve an operator protocol and image hashes separately. A measured finite
maximum is not WCET; computation-only data excludes sensor I/O, production
interrupt load and telemetry. Scaling and governor conservatism, integrated
nonzero-Ki lifecycle, production fault policy and actuator-model/physical
validation remain independent engineering blockers. These builds do not
establish real-time feasibility or physical operating readiness.
