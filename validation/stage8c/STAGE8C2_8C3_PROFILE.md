# Stage 8C.2 / 8C.3: baseline analysis and governor profiler

## Stage 8C.2

The operator supplied the complete benchmark report by pasting it into the
conversation. The [pasted copy](stage8c2_operator_pasted_report.txt) has
SHA-256 `64f341264e605b11c443c9068e94af14344888b7221bd7ac52837f98e7c7c25e`.
This is not the original PuTTY file. A later `putty.log` appeared in the
supplied folder but contained only PuTTY connection events, was still open,
and is not the original benchmark capture. Upload-verification output was
not found. Neither file was modified. The benchmark header reports build
`c3703b90e16ec02c`; actual uploaded image identity is not independently
verified from programmer output. Independent clock measurement is unknown.

The [approved numerical verifier](stage8c2_pasted_verification.json) passed
with no failures: 3,000 samples, 2,818 valid, 460 limited, no fallback-false
samples and `END,0,3000`. Phase/scaling/rho/raw/command/lambda differences
at the milestone were zero; frequency differed by −4.768371582e−7 rad/s
and amplitude by 5.960464478e−8 rad, both within approved screening
tolerances. These are milestone checks, not all-sample validation.

The run is **successful target execution with a nominal computation-deadline
failure**, subject to the above log/image provenance limitations. At nominal
160 MHz, the original raw T rows yield:

| Component | Mean ms | Maximum ms | Over 800,000 cycles |
|---|---:|---:|---:|
| PLL | 0.005680 | 0.007300 | 0 |
| Scheduler | 0.055378 | 0.058925 | 0 |
| Compensation | 0.003736 | 0.003950 | 0 |
| Scaling | 1.778679 | 1.893244 | 0 |
| Regulator | 0.012629 | 0.030281 | 0 |
| Waveform | 0.130591 | 0.207400 | 0 |
| Governor | 34.880983 | 263.928850 | 2,171 |
| Protection | 0.021097 | 0.022275 | 0 |
| Instrumented total, T8 | 36.946498 | 266.124056 | 2,412 |
| Plain total, T9 | 36.940837 | 266.118456 | 2,412 |

These are nominal-clock conversions, not independently clock-corrected.
Raw minima, maxima and sums remain in the pasted report and verifier JSON.
The reported watermark is **1,748 bytes**: the benchmark scans from the
reserved stack bottom to the first non-pattern word. This estimate is not
guaranteed maximum usage and does not cover startup peaks, all exceptions
or undetected overflow.
The [baseline BIN](build160_short_c/benchmark.bin) remains SHA-256
`d3e0bb494f3477fab2b8f07cceef21f9017e06c909b2d298ebc28fa4764b9dc5`.

## Governor investigation

The raw governor sum divided by the instrumented-total sum is approximately
94.41% (94.42% against the plain total); these aggregate comparisons do not
isolate operations. In the unchanged binary64 governor, a successful normal
sample evaluates the fallback and requested command; a limited sample adds
28 search candidates and one final selected-candidate check: 2 versus 31
feasibility evaluations. Each feasibility evaluation calculates three
stationary-time sets and peak/tail constraints. A stationary-time set can
split into two brackets, each with up to 52 bisection iterations containing
an exponential. Each peak calculation evaluates six times and each held
response calculates two exponentials. Conditional logarithms select cuts.
These are static operation counts/upper bounds, **not measured cost shares**.
The Cortex-M4's double arithmetic and double math functions are software.
Fallback rejection terminates early and is not the same path as successful
limiting.

Possible candidates, none selected yet:

* Cache step-invariant coefficients and `exp(-a)`, `exp(-b)` across
  feasibility checks. Savings: repeated divisions, products and endpoint
  exponentials. Preserve evaluation order and finite checks; even
  mathematically equal rearrangements can alter rounding/branch decisions.
* Avoid duplicate evaluation at repeated root/end times within a feasibility
  check. Savings: repeated exponentials and response calculations. Must
  preserve checks for every constraint and handling of zero/duplicate roots,
  including numerical failure behavior.
* Investigate faster root/search methods only as a **separate approximation
  or numerical-method change**, with proof or independent validation of
  conservative bounds and identical state/branch handling. Do not silently
  reduce iterations or switch the entire governor to binary32.

Each needs MATLAB and Stage 6 fixtures, integrated binary64 and mixed
comparisons, initial versus cascading branch/state differences, and
constraint-residual/conservatism checks. No proposed candidate is claimed
equivalent or conservative on the basis of small output errors.

## Isolated target profiler

The [PlatformIO project](../../diagnostics/adaptive_fourier_benchmark/pio_160_profile)
keeps 160 MHz, softfp, 3,000 inputs, 5 ms numerical period, UART and
controller modules. It adds immediate `INIT` messages outside timed
computation and instruments the **unchanged mathematical governor** by
generating a separate source copy at build time. It is not an optimized
governor. The validated library, original images and root production
configuration remain unchanged.

The existing isolated PlatformIO startup source differs from the original
measured image in its build identity, early UART messages and initialization
error reporting; in particular, it attempts clock initialization even if
stack painting fails. These differences are outside the governor step but
mean this is not a byte-identical rebuild of the target baseline.

The profiler classifies each of the benchmark's two paired governor calls
as unlimited, limited or error. `P` rows report calls, feasibility calls,
stationary-time calls, root-bisection iterations, `exp`/`log` call counts,
and DWT cycles for governor, feasibility, roots, exp and log. Those timers
are **nested**, not additive; instrumentation and double counter updates
perturb all timings, including the nominally plain path. They do not prove
the original target timing or WCET. Counter/measurement overhead and
clock frequency require target assessment. Both calls are counted, so a
successful matching run should report 5,080 unlimited, 920 limited and
zero error governor calls.

The generated host governor matched the original **byte-for-byte in status,
output and persistent state** across all 2,440 existing MATLAB-fixture
input rows. This is a profiler-instrumentation comparison, **not** a new
direct MATLAB-output validation or an optimized-candidate comparison.
Profile/report tests: **3 passed**; target profiling has not run. Existing
Stage 6/8B conservatism and lifecycle blockers remain unresolved.

Profile image build ID `governor_profile_160_v1`:

* [BIN](../../diagnostics/adaptive_fourier_benchmark/pio_160_profile/.pio/build/governor_profile_160_softfp/firmware.bin):
  `c8fb37b025995f8752e2919be8130f371c1529f219018166cecf0b54500e991d`
* [ELF](../../diagnostics/adaptive_fourier_benchmark/pio_160_profile/.pio/build/governor_profile_160_softfp/firmware.elf):
  `b255213786409832e0ee15499eb24c9eddebbcf2709f20a81753fe7e47e67217`
* [MAP](../../diagnostics/adaptive_fourier_benchmark/pio_160_profile/.pio/build/governor_profile_160_softfp/firmware.map):
  `f8b6b7588194bd86994b81bccdc2d2653ed572e08e1d5331a1c4ae2ad02d4e09`
* [Provenance](../../diagnostics/adaptive_fourier_benchmark/pio_160_profile/.pio/build/governor_profile_160_softfp/provenance.json)
  records 33 inputs and five output hashes. A later Build may change the
  artifacts: reverify and record fresh provenance before any target upload.

The link contains no production actuator/motion-control symbols. It reserves
16 KiB normal stack and has a separate 1 KiB emergency fault stack. The
linker emitted the pre-existing nosys stub and RWX segment warnings.

## VS Code and proposed subsequent target procedure

1. In a separate VS Code window use **File > Open Folder...** and select
   [pio_160_profile](../../diagnostics/adaptive_fourier_benchmark/pio_160_profile).
   In PlatformIO select environment `governor_profile_160_softfp`. The
   PlatformIO **Build checkmark** genuinely compiles; its **Upload arrow**
   programs its generated image. Do not use the root production project.
2. Do not upload until separately approved. After approval, preserve the
   exact BIN/ELF/MAP and provenance of the just-reviewed build; verify its
   hash, board, physical isolation, clock and 115200-8N1 capture setup.
   The Upload arrow resets and starts execution. Use the approved external
   300-second timeout. Stop on failure, unexpected activity or missing
   completion. `INIT` output occurs before timed computations.
3. Save the complete log and verify it offline with
   `python validation\stage8c\verify_governor_profile.py --report <saved-log>`.
   Preserve raw `P`, `T`, `N`, `W` and `END` rows, stack watermark and actual
   clock evidence. Compare categories and nested timings, not sums of
   inclusive timers. Confirm numerical screening before interpreting
   performance. The profiler is not a production or physical-motion test.
