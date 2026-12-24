# Stage 3: disconnected actuator compensation

This is a mathematical reference audit and a standalone software candidate.
No compensated output is connected to a controller, trajectory, motor, sensor,
serial port, or Experiment Manager. No firmware was uploaded and no hardware
was accessed.

## Baseline and provenance

- Firmware repository: `master`, commit `4410439217ed06fbeacb317b12dc42686c7f1046`.
  The pre-existing uncommitted changes include passive-diagnostic sources,
  captures, PLL and scheduler libraries, and their validation artifacts.
- Thesis repository: `main`, commit `b32a203cc031e2f2f481b6fc8347ed69e662921d`,
  with substantial pre-existing changes. The model was already marked modified;
  Stage 2 found its uncompressed archive members identical to the committed model.
- [Stage 1 completion](../adaptive_pll/STAGE1_COMPLETION.md) is **PASS WITH
  LIMITATIONS**. Its PLL chart SHA-256 remains
  `ca74c8448ed08e77e1f0cbbf3be4a9b02ba9f89f4eb0b999785646c391b44666`.
- [Stage 2](../fourier_scheduler/README.md) implements LP3 and LP5 in binary64.
  Its bilinear axes are fundamental pendulum amplitude
  `0.349288819861789` to `1.41212648981177` rad and excitation amplitude
  `[0, 2.5, 5, 7.5, 10, 15, 20, 30]` mm. LP3 is `31 x 8 x 3` and LP5 is
  `31 x 8 x 5`, in binary64 MATLAB column-major order. The disconnected ARM
  scheduler object had 892 bytes of code and 16,184 bytes of table/grid data.
  Its 1,920 MATLAB `interp2` comparisons had maximum observed absolute error
  **0 mm**; that observation is not a universal bound.

The authoritative current reference is the MATLAB Function
`Actuator_Compensation_and_Excitation_Scaling` in model member
`simulink/stateflow/chart_83.xml`, at:

```text
07_Excitation_Controller/Excitation_Selection/Adaptive PLL Excitation/
03_Practical_Controller/02_Actuator_Compensation/
Actuator Compensation and Excitation Scaling
```

Its UTF-8 script SHA-256 is
`64229bf61d282aae6307f46aab02599abaf988d81610d9c0dcc7d2e23c7c0e26`.
The sibling scheduler precedes it; excitation scaling is later in the same
chart, while the Fourier command generator and predictive governor are
subsequent components. This module reproduces only the compensation output.

Reference paths below are relative to the adjacent Thesis repository.

| Source | SHA-256 |
| --- | --- |
| `04_Simscape/Models/Pendulum_Release_Mechanism_Simscape_Model.slx`, working file | `060349828f935c95bc702c256f024844337c8ec2aae47c86fc35c6d922dde0ce` |
| `04_Simscape/Parameters/Pendulum_Parameters.sldd` | `2a7902021ffcb524c17d8c8565b5346a383aa5941341e02b125a63d1247eb9c6` |
| `03_MATLAB/Validation/Sweep_Actuator_Filter.m` | `4fc3defb36e1ef18c48dda42f50dd55c9517c08c6298b1cf270019540435e5f8` |
| `03_MATLAB/Validation/Validate_Actuator_Cross_Validation.m` | `8707770fbac2741dc7c04f065cf83beade51019197d335b68c463726c80bf678` |
| `03_MATLAB/Validation/Validate_Practical_Fourier_Scheduler.m` | `e9d8e3c41cf5c13bb93de7d69d681b16e6e0996111350238645c82ceaf6660bb` |
| `03_MATLAB/Validation/Validate_Practical_Fourier_Simscape.m` | `74ca5e7fdc33dcf6457395d300b1545e8a9dd0e6e1a59399f2eb9b8b0032d486` |
| `03_MATLAB/Validation/Results/ActuatorFilter_20261204_183432_920/identified_models.csv` | `96241c1d39b1773b03ac942a189660e5737bc172a5f34f9a310fe6a1cba49c27` |
| Same filter result `run_info.json` | `1106e26478c9766f16d01569ae19ea267084bcc52c1d2a6cc79c7596f08febe8` |
| `03_MATLAB/Validation/Results/ActuatorCrossValidation_20261204_191541_589/run_info.json` | `93aa8cfcf4468e697dc9fdbcb516168092b4c262ac498f6f24c675f981e7f248` |
| Same cross-validation result `summary.csv` | `9e447a6f5ad564ab6a709d1b4b3ed8f27d6f91cbf175a1e513acc3b3f8bd160c` |
| `03_MATLAB/Validation/Results/PracticalFourierSimscape_20261212_224026_219/run_info.json` | `a5b1772b4063a1e058ebb255073dcf6bd19c4e98697f73aa9232153d77ec4afa` |

The [Stage 2 report](../fourier_scheduler/README.md) records the exact MAT,
optimization CSV, dictionary, and source-table hashes and their configuration.
The [archived-input manifest](matlab_reference_sources.csv) records the hashes
of all 16 simulation sample files used here.

The active dictionary supplies `Actuator_Filter_Tau = 0.02 s`,
`Matched_Regularizer_Tau = 0.0001 s`, `Controller_Ts = 0.005 s`, and
`Practical_Fourier_Mode = 5`. Modes 3 and 5 are accepted by the chart. The
archived filter result identifies a nominal **simulated converter** response:
its own metadata explicitly says it is not physical motor identification.
The historical cross-validation summary contains four selected simulated cases;
neither it nor the current numerical comparison establishes physical actuator
dynamics. Regularizer startup and other historical validation scripts document
the nominal `0.0001 s` setting; neither time constant was retuned here.
The dictionary's nominal excitation amplitude is `7.5 mm`. Other chart inputs
used by the separate scaling calculation are pulley radius
`6.366197723675814 mm`, motor speed limit `20 rad/s`, motor acceleration
limit `314.15926535897927 rad/s^2`, and margin `0.98`. They are model
parameters, not established physical safety limits, and do not enter `U`.

## Mathematical contract

For signed absolute physical coefficients `C = [c1,c3,c5,c7,c9]` in mm,
PLL pendulum angular frequency `w` in rad/s, and time constants `tauA` and
`tauR` in seconds, the chart computes in this order:

```text
c  = C / 1000                         # mm to m, not stroke-normalized
n  = [1, 3, 5, 7, 9]
om = 2 * w * n                        # rad/s, harmonics of 2*pendulum phase
D  = (1 + i*om*tauA)^2 * (1 + i*om*tauR)
U  = c * D                            # elementwise, complex metres
```

The coefficients describe linear displacement, not motor angle. The chart
does not specify a homing origin or a motor-axis reference frame.
`D` inverts the combined simulated second-order filter and first-order
regularizer `H(i*om) = 1/D`. Its positive-frequency lead is
`2*atan(om*tauA) + atan(om*tauR)` modulo a full turn. Since `C` is signed,
complex phase comparisons must retain the sign of each coefficient; phase is
undefined at zero magnitude. The later command generator uses
`-imag(sum(U .* exp(2i*phi*n)))` with its separate gain and ramp. That minus
sign is a downstream convention, not a compensation sign inversion.

The chart initializes `U` to five complex zeroes and returns early when:

1. PLL `valid` is false, or `w` is nonfinite or outside inclusive `[2,12]` rad/s;
2. mode is not 3 or 5; or
3. excitation amplitude `Z` is nonfinite or outside `(1e-6,30]` mm.

All five supplied coefficients are multiplied even in mode 3; the scheduler
normally supplies zero `c7` and `c9` for LP3. The chart has no separate
coefficient-availability flag and no explicit nonfinite-coefficient,
time-constant, or overflow guard. Its intended behavior for those cases is not
specified. It does not impose `tauA > tauR`. The nominal tested physical
configuration uses the dictionary values above; a valid mathematical sweep
is not evidence that arbitrary parameters are physically valid.

The chart is stateless: there is no internal compensation initialization or
reset beyond initializing each call's output. Simscape schedules it with the
controller sample time; the C module does not schedule itself.

The chart separately computes a constraint-bound `gain`, involving a
256-interval bound, margin, stroke, velocity, command and acceleration
limits. It does not overwrite `U`. Scaling, waveform generation and the
predictive governor are deliberately absent from the C module. A finite,
successfully computed `U` is **not** a safe physical command.

## C interface and candidate policy

[`actuator_compensation.h`](../../lib/actuator_compensation/src/actuator_compensation.h)
and [`actuator_compensation.c`](../../lib/actuator_compensation/src/actuator_compensation.c)
provide `actuator_compensation_evaluate`. All inputs, outputs, intermediate
arithmetic and the documented nominal constants are binary32. The C expansion
of `D` is algebraically equivalent to the chart, but different operation order
and narrowing can cause rounding differences. The implementation allocates no
dynamic memory, owns no state, and has no HAL, timer, UART or scheduler dependency.

The reference gates above are retained. The following are **additional candidate
firmware-facing policies**, not claimed reference behavior: explicit coefficient
availability; rejection of nonfinite coefficients; rejection of nonfinite or
nonpositive time constants; rejection of nonfinite computed outputs; and
explicit statuses. A null pointer is reported as an invalid argument. For every
rejection with a non-null output, all five outputs are cleared. The reference
chart does not establish these policies or their suitability for active control.
Fast-math and finite-only GCC modes are rejected because they invalidate
nonfinite checks.

The Stage 2 scheduler outputs binary64 coefficients. The offline composition
accepts scheduler `OK` or `AMPLITUDE_CLAMPED`, retains the clamp indication
separately, checks representability, and explicitly narrows each coefficient to
binary32. Other scheduler statuses make coefficients unavailable. This is a
candidate caller policy, not production integration. The scheduler and
compensator agree on signed absolute mm and `[c1,c3,c5,c7,c9]`; the compensator
returns complex metres. The tests exercise scheduler status propagation without
transmitting or generating commands.

Checking boundaries only after narrowing can change validity relative to the
binary64 chart: for example `2 - 1e-8` rad/s narrows to `2.0f`, and
`30 + 1e-7` mm narrows to `30.0f`. Both are rejected in binary64 by the chart
but accepted by the float-only gate. A future integration must decide whether to
validate in the original precision before conversion; Stage 2's invalid status
must never be discarded. No policy here decides stale PLL values, sensor
validity, fault handling, or actuator-safe limits.

## Reproducible offline validation

Run from the firmware repository root, with the adjacent Thesis repository and
existing MATLAB R2026b and MinGW compiler installed:

```powershell
python validation\actuator_compensation\run_matlab_reference.py
python -m unittest discover -s validation\actuator_compensation -p test_compensation.py -v
```

`MATLAB_EXE` and `CC` may select existing executables. The generator overwrites
only this Stage 3 directory's two reference CSVs. It extracts the actual chart
script read-only from the model, verifies its SHA-256, executes that exact
MATLAB function from a temporary directory, and discards the chart's gain
output. It never saves or changes the model or dictionary. Reference `U` is
computed by the chart from archived inputs; it was **not independently logged**
in the historical simulation sample files.

The fixture uses 1,920 archived MATLAB scheduler cases at five frequencies,
112 samples from all 16 archived LP3/LP5, 7.5/20 mm, L1/L2, clean/combined
Simscape cases, and 480 additional mathematical time-constant sweep cases.
The latter combine the archived sweep values `tauA = 1, 2.5, 5, 10, 15, 20,
30, 40 ms` and `tauR = 0.025, 0.05, 0.1, 0.2, 0.5 ms` at three frequencies,
two modes and two strokes. Their cross product is a numerical exercise, not a
claim that every combination was previously physically or experimentally
validated. The five nominal frequencies include both exact chart boundaries
and adjacent interior binary32 values.

The fixture stores both chart output for original binary64 inputs and chart
output with the inputs and time constants first narrowed to binary32, then
evaluated in MATLAB binary64. Comparing to the former includes input
narrowing; comparison to the latter isolates most C binary32 arithmetic error.
Complex phase uses the shortest wrapped angle; magnitudes at or below `1e-12 m`
are excluded from phase statistics. Identical C calls are repeated byte-for-byte
for every fixture case. The tests use provisional numerical regression bounds
of `1e-7 m` complex error and `1e-4 deg` phase error, not previously validated
acceptance requirements.

### Observed results

Seven new tests passed. Across 10,192 cases and 50,960 complex coefficients,
656 cases were reference-gated and there were no gate/status mismatches in
the fixture. The remaining cases include the actual Stage 2 C scheduler
composition. All repeated C outputs were byte-identical, as were both CSVs
from an independent rerun of the MATLAB fixture generator.

| Comparison | Maximum absolute error | RMS error |
| --- | ---: | ---: |
| Real component, C vs original-input MATLAB | `1.4924e-9 m` | `1.9116e-10 m` |
| Imaginary component, C vs original-input MATLAB | `2.1715e-9 m` | `1.4789e-10 m` |
| Complex difference magnitude, C vs original-input MATLAB | `2.1811e-9 m` | `2.4169e-10 m` |
| Coefficient magnitude, C vs original-input MATLAB | `2.1780e-9 m` | `2.1442e-10 m` |
| Wrapped phase, C vs original-input MATLAB | `8.2537e-6 deg` | `1.7212e-6 deg` |
| Complex difference magnitude, C vs float-input MATLAB | `1.7720e-9 m` | `1.8979e-10 m` |
| Coefficient magnitude, C vs float-input MATLAB | `1.7542e-9 m` | `1.6350e-10 m` |
| Wrapped phase, C vs float-input MATLAB | `6.2353e-6 deg` | `1.4656e-6 deg` |

Phase statistics include 38,144 non-negligible coefficient pairs; 12,816
zero/near-zero pairs were excluded. The candidate input-policy differences and
the binary64-to-binary32 boundary example above are deliberately not counted
as reference mathematical equivalence. The tests cover the specified fixture
only; these observed errors are not general error bounds or proof of actuator
accuracy.

The generated [MATLAB fixture](matlab_reference.csv) SHA-256 is
`0dbd1533e1db5fe13afc11201903938ec4d85b24a9dff69ff374d2b53bcbaa60`;
the [source manifest](matlab_reference_sources.csv) SHA-256 is
`299afbc837d09b36d5f969d69bad3c66fd654d6cbd621211a7a0eefff842e225`.
The [extract-and-run wrapper](run_matlab_reference.py) SHA-256 is
`24e82be342a0c07f1ac67265b552c835ceb6c5d317b77a6af6305f7dcb13b9b8` and the
[MATLAB generator](generate_matlab_reference.m) SHA-256 is
`d5adc009da72d903f43de99b0fbf5b187dcd19c61f3b861af17d48b20b3cacf6`.

### Existing regressions and preservation

- Original Stage 1B Python replay: ten archived datasets passed their
  provisional gates, with outputs redirected outside the repository.
- Original Stage 1C C precision replay: ten datasets passed; seven C
  self-tests passed in each of single and double precision. Results were
  redirected to an isolated session copy, preserving the original results.
- Stage 1E.1: 108 reference hashes verified before and after; all ten
  datasets, ten firmware-interface tests, and seven C self-tests passed.
- Stage 1E.2: firmware-interface and stationary capture replay passed; all
  6,003 Trial 02 samples were accepted and the stationary PLL did not acquire.
- Stage 1 Python estimator tests: 10 passed. Stage 2 scheduler tests: 6
  passed, including 1,920 MATLAB comparisons. Passive diagnostic host tests:
  16 passed using test fixtures and fake serial, not hardware.
- Existing production-firmware protocol, source-contract and simulated-behavior
  tests: 118 passed plus 16 subtests. These host-only checks do not constitute
  a production firmware build, target execution, or hardware test.
- Offline Workbench definition, repository, recording, Experiment Manager,
  protocol and target-metric tests: 52 passed plus 13 subtests. The first
  offscreen run was stopped when a modal MATLAB-completion dialog required
  interaction; the successful rerun mocked that dialog only. Its presentation
  was therefore not validated.
- A separate before/after SHA-256 snapshot of 322 existing files found no
  mismatches. It includes the PLL and scheduler libraries and validations,
  archived captures, the original AS5600 passive diagnostic binaries/manifests,
  production and desktop source/tests, the active model/dictionary, scheduler
  artifacts, and the 16 archived simulation inputs used by this stage.
- For the corrected PLL diagnostic `D2PUEW3XZXYOE5B7`, all 30 current source
  hashes match its recorded build inputs, and its archived BIN, ELF, map and
  manifest match their recorded hashes. The corresponding four artifacts of
  the earlier `D2AIF2YT6E74B7RZ` candidate also match their recorded hashes.
  Only 22 of its 30 historical source hashes match the current corrected source
  tree; the earlier and corrected candidates are distinct. The 322-file
  before/after snapshot did not include this separate PLL diagnostic tree, so
  those recorded build hashes are the preservation evidence for its sources.
  A supplementary snapshot of 44 diagnostic files was taken later during
  Stage 3 and was unchanged on recheck; it is not a start-of-stage baseline.

## ARM compile

The cached `arm-none-eabi-gcc` 12.3.1 compiled the standalone object without
warnings using:

```text
-std=c11 -Os -mcpu=cortex-m4 -mthumb -mfloat-abi=soft
-ffunction-sections -fdata-sections -Wall -Wextra -Werror -pedantic
```

The object has 640 bytes `.text`, 20 bytes read-only harmonic constants, and
zero `.data` or `.bss`. ARM input/output structures are 44/40 bytes;
there is no persistent state. `-fstack-usage` reports 104 bytes static stack
for the function, excluding runtime helper stack. Undefined symbols are only
the ARM `__aeabi_f*` soft-float arithmetic/comparison helpers; there is no
unresolved transcendental/libm or allocation call in the object. These are
compile-only figures, not a linked-image size, actual target execution time,
worst-case execution time, or physical performance measurement.

## Remaining decisions and limitations

- Approve or revise the candidate unavailable, nonfinite, time-constant,
  overflow, clamping, and pre-narrowing boundary policies.
- Establish calibrated physical actuator dynamics and whether this simulated
  inverse is appropriate; no physical identification is asserted.
- Set independent numerical acceptance limits, characterize numerical and timing
  behavior on the actual STM32 and compiler configuration, and assess memory
  and stack in the linked application.
- Define safe treatment of stale PLL output, low-amplitude validity, start/stop,
  faults, motor limits and task ownership before any future integration.
- Preserve the Stage 1 passive-range, calibration, timing and closed-loop
  limitations. Numerical agreement here does not establish estimator accuracy
  or safe closed-loop performance.

The recommended next stage is a separately approved audit and disconnected
validation of the reference excitation-scaling/constraint components. No
integration or hardware operation is authorized by this report.
