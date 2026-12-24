# Stage 8C.1 readiness checkpoint: not ready for target execution

This checkpoint extends, rather than replaces, [the accepted partial
report](REPORT.md). It does not complete benchmark preparation. The two
existing images are preserved **baseline artifacts, not reviewed final
candidates and not approved for upload**. No target, serial port, actuator,
or physical experiment was accessed. Stage 8C.2 has not started.

## Intended-duration host evidence

[The new probe](duration_probe.py) independently compiles each unchanged
Stage 8B pipeline for the host, follows the first 12,000 samples of the
existing benchmark's synthetic inputs, and records the cumulative values at
3,000, 6,000 and 12,000 samples. It uses 5 ms simulated intervals and is
unpaced: simulated duration is not host or target wall-clock runtime.
Independent runs produced byte-identical [results](duration_probe_results.json)
and [repeat results](duration_probe_repeat.json).

| Simulated duration | Samples | Valid PLL samples, each path | Governor limited, each path | Maximum absolute mixed-minus-high governed request |
|---|---:|---:|---:|---:|
| 15 s | 3,000 | 2,818 | 460 | 0.00222692 mm |
| 30 s | 6,000 | 5,818 | 873 | 0.00415254 mm |
| 60 s | 12,000 | 11,818 | 1,803 | 0.00629686 mm |

These are maxima over all samples of this **one** synthetic workload, not
an accuracy or conservatism acceptance test. At 60 s the maxima for wrapped
phase and raw request were 0.000217041 rad and 3.18772e-6 m respectively.
The host uses Python `cos` to create the input; the existing target image
uses its linked ARM `cos`, and host and target math are not established as
bit-identical. The JSON's selected final outputs are therefore host
references, not qualified target tolerances or target-verified checksums.

Both paths had 182 acquisition-invalid samples and 6,000 LP3 and 6,000 LP5
samples over 60 s, with regulation enabled for 6,000 samples. No fallback
failure occurred; this does **not** exercise the fallback-failure branch.
By inspection each successful `offline_step` calls each of the eight modules
once, including during invalid PLL periods; calls are not the same as
executing expensive valid branches, and these are source-derived counts,
not independent call-instrumentation observations.

At the end of each run, a NaN input returned pipeline status 2 and left the
instance state unchanged. Starting a new sequence without reset retained a
valid PLL state; explicit reset reproduced the first 250 outputs and statuses
exactly on each host path. This tests that sequence only, not a physical
fault policy. The integrated pipeline fixes regulator Ki at zero. The
standalone nonzero-Ki test in the old benchmark is not an integrated
nonzero-Ki lifecycle test.

The existing 600 s dataset saves only one observation per second, plus its
final sample; it cannot provide exact 15/30/60-second per-sample maxima by
extraction. Its reported 600 s phase and output maxima remain exploratory
stress evidence, not an intended experiment duration requirement. Its
configuration differs from the workload above.

## Requirement classification and remaining implementation

| Requirement | Classification and evidence |
|---|---|
| Preserve original builds, earlier artifacts and source | Completed disconnected: previous 78 Stage 8C artifact hashes, 69 build artifacts, five historical manifests, 103 Stage 8B v2 artifacts, 50 historical hashes, 57 sizes/timestamps and seven empty placeholders matched. See [before](preservation_readiness_before.json) and [after](preservation_readiness_after.json). |
| 15/30/60 s numerical sequence, acquisition, LP3/LP5, regulator enable and limiting | Completed **on host for the one sequence above**, with independent repeat; not separate target workload summaries. |
| Nonzero Ki integrated, unavailable/stale input, governor fallback/error, boundary and expensive-branch workloads | **Disconnected preparation incomplete.** Existing target code exercises a standalone Ki loop but the integrated pipeline fixes Ki=0. Existing standalone library tests do not substitute for matching integrated benchmark workloads. |
| Eight module invocation counts | Source-derived for successful host pipeline calls; target reports aggregated wrapper counts, but workload-specific branch and call counts are not prepared. |
| Full computation and component timing | Existing DWT wrappers bracket `offline_step` and each module; target measurement required. The total includes wrapper/statistics overhead and nested component times must not be added to it. |
| Instrumentation overhead | **Disconnected preparation incomplete.** The empty counter-read measurement excludes full wrapper/statistics cost; no matched uninstrumented image and no overhead calibration procedure implementation exist. Actual calibration requires target measurement. |
| Reporting overhead | **Disconnected preparation incomplete.** Formatting and UART are outside total timing but their duration is not measured. |
| Min/mean/max, percentiles and 5 ms exceedances | **Disconnected preparation incomplete.** Current UART emits count/min/max but not its internal sum, mean, percentiles or deadline exceedances. |
| UART identity, workload ID, numerical verification, stack and completion | **Disconnected preparation incomplete.** Current output lacks the requested build/candidate/workload identity and numerical state/status evidence; output checksum is padding- and ABI-sensitive. The summary uses a configured sample constant even if the loop terminates early. UART has unbounded polling; clock/DWT failures silently loop. These prevent readiness. |
| Selected expected outputs | Host-only selected outputs and counts are recorded; a comparison protocol and defensible target tolerances remain unprepared. Exact status counts and sample counts should be checked separately from numerical values; do not assume a host-byte checksum matches ARM. |
| Stack | Static lower-bound evidence below is complete; runtime watermark and collision protection are **not implemented**. Actual high-water and exception stack use require target measurement. |
| Startup, source isolation, ABI and image sizes | Disconnected inspection completed for baseline images only; target clock, DWT and interrupt behavior require target verification. Existing link warnings remain. |
| Scaling/governor conservatism, mixed precision, nonzero-Ki lifecycle, fault policy | **Numerical engineering blockers remain.** No new reference tolerances, physical margins or production policy were selected. |
| Actuator model, safe motion and physical validation | **Requires separate physical validation**, not this disconnected assessment or a computation-only target benchmark. |

## Images, memory, floating point and instrumentation

The prior build manifest contains exact source hashes and commands. No image
was rebuilt at this checkpoint, so these hashes identify the unchanged
baseline images, not newly completed firmware:

| Candidate | ELF SHA-256 | BIN SHA-256 | Flash | Linker RAM |
|---|---|---|---:|---:|
| Binary64 | `8580f3a743f92e242ad3d7b9a002d1c6d92c11f2b1bfc8477da37f6caa265291` | `b5e8239fa09dc0aebf5ab48e530b03903054fcf9f3afdfddaa645d6ed18b9913` | 46,576 B | 2,256 B |
| Mixed | `7aad7427d43d3df46280a1ca8d6a941ad6b7903721e3f4f07a290ac229639215` | `53781bfca81c95f79cafa7a912d74a0a5d0d3470922f1215a7cd65b9159b6cb2` | 50,884 B | 2,248 B |

The vector's initial stack address is 0x20020000. The high image has reset
entry 0x080050f1, a dedicated SysTick handler and weak default IRQ handlers;
the benchmark does not enable SysTick or peripheral IRQs. The isolated
source configures USART2 TX PA2 and DWT, but no production actuator control,
sensor acquisition, DMA, trajectory timer, or motion path is linked.
This is static evidence, not runtime proof. Both links retain nosys-stub
and RWX LOAD-segment warnings.

The `.su` files and disassembly show the nested path `main -> offline_step ->
governor wrapper -> predictive_governor_step -> held_feasible ->
stationary_times`. Summing the reported frame sizes yields **2,440 B high**
and **2,144 B mixed**, before called math-library frames or exceptions.
This is a demonstrated source-level call-chain sum, not a maximum. The
linker reserves minimum 1,024 B stack and 512 B heap; stack may grow into
free RAM, but neither a complete upper bound nor collision protection is
established. A safe bounded watermark design must exclude all live stack,
static data and reserved memory, report its coverage and overflow, and be
reviewed before target use.

Both binaries are Cortex-M4 Thumb `-Os -mfloat-abi=soft`, with `nofp`
runtime. Binary32 and binary64 arithmetic use software support; no FPU
speedup has been established. The mixed image includes single-precision
math and helpers *in addition to* the double-precision scheduler, regulator
and governor machinery: for example `__kernel_rem_pio2f` (1,864 B),
`__ieee754_rem_pio2f` (724 B), `__kernel_cosf` (396 B),
`__kernel_sinf` (236 B), float arithmetic and conversions are linked.
Some names are aliases and must not be summed naively. Its `.text` is
3,380 B and `.rodata` 936 B larger; the 4,308 B net flash difference also
includes the 12 B difference in `.data` and alignment/other sections.
The cached compiler lists separate `thumb/v7e-m+fp/softfp` and `hard`
multilibs. Later testing may compare an ABI-consistent `fpv4-sp-d16`
configuration after independent build, numerical and safety review;
hardware single precision does not make double arithmetic hardware-native,
and soft/softfp/hard objects must not be mixed incompatibly.

At nominal HSI 16 MHz, DWT resolution is 62.5 ns and one full 32-bit wrap
is 268.435456 s. Unsigned subtraction works for intervals strictly less than
one full wrap; whole wraps are ambiguous. Clock accuracy and actual DWT
availability are unverified. For 5 ms the nominal threshold is 80,000
cycles. The current unpaced benchmark would need explicit per-computation
deadline counting, not wall-clock workload duration. No finite observed
maximum proves WCET.

## Proposed Stage 8C.2 procedure — gated, not authorized

First complete and review the missing disconnected work above, including
non-actuating images with explicit failure reporting, bounded UART, known
clock selection, per-workload counters, numerical output fields and safe
stack instrumentation. Independently validate matching host fixtures and
calibration builds; record hashes and an agreed numerical comparison method.
Review the exact board, pin routing, electrical isolation, fault behavior and
operator safety plan. Obtain **separate explicit approval** before any
connection, upload or serial operation. This procedure is not permission to
use the baseline images.

After that approval, a proposed measurement would check image identity,
clock and cycle-counter health, and explicitly halt on a failed self-check.
Run matched instrumented and minimally instrumented builds over identical
separately identified workloads and record raw distributions, not merely
subtract independent maxima. Measure empty counter boundaries plus full
wrapper/statistics and formatting/UART costs in separately timed intervals.
Capture count, min, mean, max, available percentiles, >80,000-cycle count,
per-module counts/timings, numerical samples/statuses and stack watermark.
Compare numerical outputs to qualified host references with documented
per-field tolerances, and retain all failures and raw logs. Repeat, recording
clock and any interrupts. Keep computation-only, reporting, and any later
sensor/interrupt/telemetry load as distinct measurements. A finite maximum
is not WCET and neither this procedure nor a passing numerical comparison
validates physical motion.

## Validation

This checkpoint ran the 12,000-sample host probe twice, verified bytewise
repeatability, ran the existing interleaved-instance/reset regression
(one test, both precisions), and checked the probe with Pylance syntax
validation. The earlier 23 focused tests remain preserved evidence; they
were not rerun here. The original Stage 8C report and manifest remain
unchanged. Current source, report and output provenance is recorded in
[readiness_manifest.json](readiness_manifest.json).
