# Stage 8C.1 computational feasibility: incomplete preparation

## Status

Two **disconnected, non-actuating** benchmark candidates compile and link
with the cached STM32 toolchain. They have not run on a target. Stage 8C.1
remains **incomplete**: workload coverage and instrumentation-overhead
characterization need the corrections below before any target measurement is
proposed for approval. Neither image is approved for upload. No hardware,
serial port, actuator or firmware upload was used.

The [Stage 8B report](../stage8b_v2/FINAL_REPORT.md) and
[Stage 8A review](../stage8a/README.md) remain applicable. The
[source](../../diagnostics/adaptive_fourier_benchmark/benchmark.c),
[build script](build_benchmark.py), [build manifest](build/manifest.json),
[host probe](host_probe_results.json) and [preservation check](preservation.json)
are retained separately. The [final provenance](final_manifest.json) hashes
the new sources and results. Historical Stage 8B results are not authoritative.

## Six conclusions

* **Numerical reference:** Stage 8B's binary64 governed error on the L1
  archived trace was 2.665e-15 mm; this is not target validation.
* **Precision robustness:** unresolved. The 600 s synthetic mixed-vs-high
  maximum was 0.102328 mm governed and 0.0060625 rad wrapped PLL phase.
* **Conservatism:** unresolved; recorded positive Stage 4 bound residuals
  show the mixed scaler is not conservatively satisfying all chart-bound
  inequalities. This does not demonstrate a physical violation.
* **Compile and link:** two soft-float ARM images linked, with warnings below.
  Link success does not establish runtime correctness.
* **Target performance:** no measurement. A finite observed maximum would
  not prove WCET or production deadline compliance.
* **Physical actuator validity:** not established.

## Focused numerical review

The [host probe](host_probe.py) repeats the first 4,000 samples of the
Stage 8B long-run synthetic 0.6 rad/5.2 rad/s cosine sequence. At the
diagnostic threshold `abs(difference)>1e-11`, the first mixed-minus-high
phase difference is sample 182, +1.512018e-7 rad; frequency and amplitude
also first differ at 182. Governed output first exceeds this threshold at
183; raw waveform at 197; governor lambda at 350. At sample 350 the lambda
difference is -2.028048e-5. No difference in the boolean `lambda<1`
branch was seen during those 4,000 samples. A differing lambda is not
proof that a branch changed or amplified the discrepancy.

The earliest observed divergence is at PLL acquisition, where mixed input
narrowing and binary32 PLL arithmetic both apply. The experiment does not
separately apportion these two effects at that sample. Stage 8B separately
showed that reducing a high-precision phase at the waveform interface
lowered its tested interface/waveform error from 4.225e-6 to 4.953e-9 m;
reducing an already accumulated binary32 PLL phase did not remove the
approximately 9.344e-5 m waveform discrepancy. Governor state and later
branch behavior can cascade; full ten-minute first-branch causality is not
established by this 4,000-sample follow-up.

Stage 8B scaling found original-domain positive bound residuals in 405
speed, 1,676 command and 1,829 acceleration rows; original maximum
acceleration residual was 4.839e-7 m/s2. The residual compares the mixed
gain with the chart's recorded bound and margin. It is an observed
numerical inequality, not a proof of continuous-time conservatism or an
actual actuator violation. The old 7.086953e-8 scaling failure remains
unexplained. Integrated Ki=0.25, including invalidity, enable, target
changes and anti-windup, is **not validated**. The benchmark includes only
a separate standalone regulator Ki=0.25 loop. No fault policy is selected.

## Existing firmware and toolchain

The root `nucleo_g474re` PlatformIO environment is STM32Cube, with UART
115200 and float printf/scanf linker options. Production uses `HAL_Init`,
I2C sensor access, a 10 ms main-loop control period and some 5 ms
parametric test scheduling. TIM6 is a shared one-shot trajectory owner,
TIM7 manual-step timer, and TIM8 latch PWM; TIM6/TIM7 prescale to 1 MHz
and have priority 1. USART2 and DMA1 channel 6 have priority 0; SysTick
calls HAL tick. These are existing production behaviors, not benchmark
dependencies. Actual complete interrupt load and deadline interference are
unmeasured. Production has actuator paths and was not linked into this image.

Cached ARM GCC is 12.3.1, with Cortex-M4 Thumb, `-Os`, no fast math,
FP contraction off, explicit `-mfloat-abi=soft`, nano and nosys libraries.
The linked math and GCC runtime use `thumb/v7e-m/nofp`; disassembly contains
software `__aeabi_*`, sin/cos, hypot and exp functions. No hardware-FPU
performance is implied. Earlier hard-float compilation was object-only;
the passive PLL linked diagnostic and these new images use soft-float.
No packages were installed or updated.

The CMSIS startup uses reset-default HSI nominally 16 MHz; benchmark checks
`SystemCoreClock` and APB1 divider. Its DWT counter is nominally 16 MHz.
No production clock setup, TIM6/TIM7/TIM8, I2C, DMA, HAL motion or servo
code is linked. Startup has weak default peripheral IRQ handlers and a
specific SysTick handler; the benchmark does not start SysTick or enable
peripheral IRQs. Exceptions, faults or externally enabled interrupts are
not modeled as a production interrupt load.

## Computational structure

The reference configuration's nominal period is 5 ms. Compiled model
evidence directly confirms 5 ms for PLL and protection; the exact compiled
invocation rate/order of every other chart remains unverified. The
disconnected pipeline calls each component once per supplied sample.
Operations below are source-level loop counts, **not cycle or exact FLOP
counts**; branches and library internals make exact dynamic counts input-
and compiler-dependent.

| Component | Per-call work and state |
|---|---|
| PLL | Crossing/lock branch; after lock one sin and two cos calls, arithmetic and clamps; persistent PLL state. |
| Scheduler | Bounded searches of amplitude and stroke grids; up to five bilinear table interpolations; stateless, 16,184-byte table/grid in prior ARM object analysis. |
| Compensation | Two fixed five-harmonic loops, complex polynomial arithmetic, gate/finite checks; no trig; stateless. |
| Scaling | Five `hypot` calls plus 129 phase points x five harmonics x one sine and one cosine = **1,290 trig calls** on the active path; four bound maxima and correction loops. Disassembly retains separate `sinf`/`cosf` in mixed image. Stateless. |
| Regulator | Fixed scalar arithmetic, clamps, enable/valid/integral branches; two binary64 state values. |
| Waveform | Fixed five harmonics: five sine and five cosine calls on valid path, ramp and gate branches; stateless. |
| Governor | Stateful held-response and feasibility checks with exp/log, up to 28 bisection iterations and up to 52 iterations per root bracket; root and peak loops/branches; four binary64 state values. Not all maxima necessarily occur together. |
| Protection | Fixed threshold, dwell and latch branches; counter and latch state. |
| Delay/state | PLL, regulator, governor and protection states are instance-owned. No active extra PLL-path Unit Delay; governor previous-command and other chart states remain explicit. |
| Interfaces | Scheduler doubles, binary32 compensation/scaling/waveform and PLL in mixed build; widening/narrowing and gain product occur in `offline_step`. Cost is included in complete measurement, not separately instrumented. |

Scaling trig count is source-derived, conditional on passing its gates.
The compiler and math library may have data-dependent costs; one trig call
is not assumed equivalent to a floating-point add. Exact arithmetic operation
counts, worst-case path combinations and separately timed conversion/state
updates remain outstanding.

## Prepared benchmark and limitations

The two images compile the unchanged Stage 8B `offline_pipeline.c` and
eight libraries. The high build generates the same hash-checked experimental
binary64 versions of three float-only modules; the mixed build uses their
existing implementations. Each image has independent state. There is no
actuator output, sensor input, or command interface: the only configured
pin is USART2 TX on PA2, used after calculations for compact integer
summaries. No serial port was opened during this stage.

The synthetic workload produces a continuous 0.6*cos(5.2*t) angle,
LP5/LP3 switches, target changes, regulator enables/disables, and reset at
startup and every 30,000 samples. The intended 120,000 iterations therefore
contain four 150 s segments, **not** an uninterrupted 600 s phase-lifetime
case. A separate 600-step regulator-only Ki=0.25 loop includes disable and
invalidity. Host execution of the first 4,000 workload samples plus an
explicit reset passed both candidates: 3,818 valid samples and 603 limited
governor samples per build. It is not a target execution.

Remaining required workloads: uninterrupted long-duration state, multiple
scheduler ranges and boundary inputs, deliberately constructed governor
fallback/error cases, missing/stale sensor metadata, and integrated
nonzero-Ki lifecycle. The benchmark currently terminates on first pipeline
error rather than collecting all failure classes. It does not prove that the
full 120,000-step ARM workload finishes. Checksums cover output structure
bytes and are volatile to prevent elimination; padding, target architecture,
compiler and arithmetic mean host and target checksums cannot be assumed
identical. An independently specified target checksum is not yet validated.

Linker wrappers time each component with DWT `CYCCNT`, and the outer
measurement encloses the complete `offline_step`, including wrapper calls,
status handling, conversions and state updates. Synthetic angle generation,
checksum, formatting and UART are outside that measurement. The timing
aggregate is not separated by workload regime. The empty-read probe measures
counter-read/call boundary, **not the full wrapper and statistics-update
overhead**. There is no separately compiled uninstrumented comparison or
UART/report duration measurement yet; these are pre-measurement blockers.

At nominal 16 MHz, counter resolution is 62.5 ns and 32-bit wrap occurs
after approximately 268.435 s. Unsigned subtraction handles one rollover
only when an individual measured interval is shorter than one full wrap;
the benchmark cannot detect a whole-wrap ambiguity. DWT accessibility,
counter behavior, interrupt inclusion, clock accuracy and instrumentation
effects have not been verified on hardware. If initialization detects an
unexpected clock or a non-running DWT, it enters a silent loop with a
debugger-visible failure value; explicit external failure reporting is
needed before any target use. UART TX polling is unbounded, its clock-source
assumption is not independently checked, and it has no timeout. The image
does not enable interrupt masking around measurements: any enabled interrupt
would be included, but production interrupt loads are absent.

## Link, memory, warnings and timing budget

| Image | Flash used | Linker RAM used | `.data` | `.bss` | Minimum heap / stack reservation |
|---|---:|---:|---:|---:|---|
| Binary64 | 46,576 B / 512 KiB | 2,256 B / 128 KiB | 104 B | 616 B | 512 B / 1,024 B |
| Mixed | 50,884 B / 512 KiB | 2,248 B / 128 KiB | 92 B | 616 B | 512 B / 1,024 B |

The linked source-level stack reports show high `main` 672 B and
`offline_step` 1,000 B, mixed 632 B and 744 B respectively; both call
chains already exceed the nominal **minimum reservation** of 1,024 B before
including wrappers, library calls or exceptions. The linker reserves a
minimum region; the actual downward-growing stack may use otherwise free
RAM, but no runtime bound or collision protection has been demonstrated.
Target stack watermarking and justified reservation are required.

The linker emitted `_close`, `_lseek`, `_read`, `_write` nosys-stub
warnings and an RWX LOAD-segment warning for each image; none were
suppressed. Both ELF undefined-symbol lists are empty. Symbol inspection
found no `malloc`, `calloc`, `realloc`, `free`, `_sbrk`, or production
motion/HAL actuator symbols; this is linked-symbol evidence, not proof of
all runtime behavior. The [maps](build/) and disassemblies preserve details.

For the nominal 5 ms budget, separately measure and account for sensor
acquisition, conversions/state handling, full computation, scheduling,
interrupt load, telemetry/reporting and instrumentation, plus all other
system work. Do not double-count nested component measurements or use this
computation-only image as an end-to-end scheduler measurement. No arbitrary
remaining budget or physical safety margin is assigned.

## Optimization candidates and next review

Potential future investigations include caching invariant harmonic
trigonometry, algebraic recurrence for the fixed 129-point grid,
precomputed tables, bounded-phase waveform evaluation and alternative
governor search strategies. These can change rounding, branch choices or
conservatism and require explicit equivalence/error analysis and independent
constraint checks. Hard-float compilation would also require consistently
matched libraries and a new numerical validation. None is implemented here.

Before any separately authorized Stage 8C.2: repair the outstanding workload,
failure reporting, clock/rollover and instrumentation gaps; substantiate
stack bounds; establish target checksum expectations; review pin and board
isolation and image hashes; then independently approve a non-actuating
measurement protocol. Measure counter overhead, each workload category,
computation, reporting, stack high-water and realistic interrupt load
separately. Do not infer WCET from a finite maximum. No upload or physical
procedure is authorized by this report.

## Tests and preservation

The host precision/workload probe passed both paths. Relevant regression
suites passed **4 + 7 + 6 + 6 = 23 tests**. All five previous preservation
manifests, 103 Stage 8B v2 artifact hashes, 50 historical result hashes,
57 historical sizes/timestamps and seven empty placeholders matched at the
final verification; 69 benchmark build artifacts also matched their build
manifest. Model, dictionary and scheduler table hashes matched. Existing
production, libraries, passive diagnostics and Thesis files were not edited.
