# Stage 4: disconnected constraint-based excitation scaling

This is a reference audit and a standalone numerical candidate. It generates
no waveform or physical motion command and is not connected to production
controllers, the STM32, sensors, UART, timers, or Experiment Manager.

## Baseline and authoritative reference

- Firmware repository: `master` at `4410439217ed06fbeacb317b12dc42686c7f1046`;
  Thesis repository: `main` at `b32a203cc031e2f2f481b6fc8347ed69e662921d`.
  Both had substantial pre-existing uncommitted changes. The model was
  already marked modified; Stage 2 found its archive members identical to the
  committed model.
- [Stage 1 completion](../adaptive_pll/STAGE1_COMPLETION.md) is PASS WITH
  LIMITATIONS. Its current chart hash is still
  `ca74c8448ed08e77e1f0cbbf3be4a9b02ba9f4eb0b999785646c391b44666`.
- [Stage 2](../fourier_scheduler/README.md) schedules absolute signed
  `[c1,c3,c5,c7,c9]` millimetre coefficients using binary64 bilinear
  interpolation over fundamental amplitude in radians and stroke in mm.
  LP3 and LP5 tables and their archived provenance are unchanged.
- [Stage 3](../actuator_compensation/README.md) compared 10,192 MATLAB
  cases: maximum complex-coefficient error `2.18e-9 m` and wrapped phase
  error `8.25e-6 deg`. Its ARM object used 640 bytes of code, 20 bytes
  read-only data, and no static RAM. Stage 3 verified 322 baseline files and
  the corrected diagnostic build's 30 source hashes. Its pre-narrowing
  boundary-policy and physical actuator-model questions remain open.

The current authoritative scaling implementation is the latter part of the
MATLAB Function `Actuator_Compensation_and_Excitation_Scaling` in model member
`simulink/stateflow/chart_83.xml`, nested at:

```text
07_Excitation_Controller/Excitation_Selection/Adaptive PLL Excitation/
03_Practical_Controller/02_Actuator_Compensation/
Actuator Compensation and Excitation Scaling
```

In the extracted chart script, lines 49-59 are input gates, 61-80 convert
units and calculate compensation, and 82-135 calculate the four bounds,
limits and gain. The full script SHA-256 is
`64229bf61d282aae6307f46aab02599abaf988d81610d9c0dcc7d2e23c7c0e26`.
The working model SHA-256 is
`060349828f935c95bc702c256f024844337c8ec2aae47c86fc35c6d922dde0ce`
and its active dictionary SHA-256 is
`2a7902021ffcb524c17d8c8565b5346a383aa5941341e02b125a63d1247eb9c6`.

The historical `03_MATLAB/Validation/Validate_Practical_Fourier_Scheduler.m`
uses a related online 256-interval bound and checks it against 16,384 dense
intervals; its SHA-256 is
`e9d8e3c41cf5c13bb93de7d69d681b16e6e0996111350238645c82ceaf6660bb`.
Its archived
`Results/PracticalFourierScheduler_20261212_212034_649/interpolation_checks.csv`
contains 13,440 cases and has SHA-256
`311142e5556d8f4abc037c74250c0faf7ede66eab55373f342effe8156ce72da`.
This stage compares its saved scales, but does not rerun that dense-grid
validation or claim that the recorded results validate physical hardware.

**Reference distinction:** the older validation script's local `scale`
returns zero when all four bounds are zero. The current chart returns **one**
for zero coefficients when the normal input gates pass. With zero stroke the
current chart instead returns zero at its input gate. This module follows the
current chart; the intended eventual production zero-input policy remains an
engineering decision.

## Exact chart contract

Inputs are PLL validity; pendulum angular frequency `w` in rad/s; mode 3 or 5;
excitation amplitude `Z` in mm; signed **absolute** scheduler coefficients
`C` in mm; pulley radius `rpmm` in mm; motor speed limit `vmax` in rad/s;
motor acceleration limit `alpha` in rad/s²; time constants `tauA` and `tauR`
in seconds; and dimensionless margin `m`.

The active dictionary values are `Z = 7.5 mm`, `rpmm = 6.366197723675814 mm`,
`vmax = 20 rad/s`, `alpha = 314.15926535897927 rad/s²`,
`tauA = 0.02 s`, `tauR = 0.0001 s`, and `m = 0.98`. Thus the nominal linear
acceleration limit is `alpha * rpmm / 1000 = 2 m/s²`. `Controller_Ts` is
`0.005 s`. These are reference-model parameters, not established physical
safety limits; the `tauA` model was not identified from a physical motor.

The chart initializes `U = 0` and `gain = 0`, and returns if PLL validity is
false, `w` is nonfinite or outside inclusive `[2,12] rad/s`, mode is not 3 or
5, or `Z` is nonfinite or outside `(1e-6,30] mm`. Once accepted, it computes:

```text
c = C / 1000
n = [1,3,5,7,9]
om = 2*w*n
D = (1 + i*om*tauA)^2 * (1 + i*om*tauR)     # elementwise
U = c * D                                      # complex metres
h = abs(D)
N = 256
e = (2*pi/N)^2 / 8
p_j = j*2*pi/N, j = 0..128
s_j = sin(p_j*n);  t_j = cos(p_j*n)
```

With elementwise operations and `sum` over all five harmonics, the chart
initializes `b = [0,0,0,0]`, takes the componentwise maximum over those 129
grid points of:

```text
[ abs(sum(s_j*c)),
  abs(sum(t_j*om*c)),
  abs(sum(s_j*real(U) + t_j*imag(U))),
  abs(sum(s_j*om^2*c)) ]
```

It then adds the inter-sample correction:

```text
e * [sum(abs(n^2*c)), sum(abs(n^2*om*c)),
     sum(abs(n^2*h*c)), sum(abs(n^2*om^2*c))]
```

The resulting `b` is ordered as displacement in m, linear speed in m/s,
compensated command displacement in m, and linear acceleration in m/s². The
corresponding limits and dimensionless output are:

```text
lim = [Z/1000, (rpmm/1000)*vmax, Z/1000 - 1e-9, alpha*rpmm/1000]
gain = 1
for each j = 1..4:
    if b[j] > 0: gain = min(gain, m*lim[j]/b[j])
```

No extra multiplication by `Z` or coefficient normalization occurs. All five
supplied harmonics are processed in either mode; the LP3 scheduler supplies
zeroes for `c7` and `c9`. All simultaneously active constraints participate in
the minimum; the chart does not expose a unique active-constraint identifier.
For accepted zero coefficients the current chart's gain is one. The chart has
no persistent scaling state, reset, or autonomous timing.

The chart does not explicitly reject nonfinite coefficients, nonfinite
parameters, inconsistent intermediate data, or abnormal margin/constraint
values. Their intended behavior is not established by the reference gates.
The compensation calculation precedes scaling. Waveform optimization,
command generation, amplitude regulation, the separate predictive governor,
and their timing/physical protections are not implemented here.

## C interface and separate candidate policies

[`excitation_scaling.h`](../../lib/excitation_scaling/src/excitation_scaling.h)
and [`excitation_scaling.c`](../../lib/excitation_scaling/src/excitation_scaling.c)
implement `excitation_scaling_evaluate` in binary32. Its inputs include `C`,
the Stage 3 complex `U`, the frequency, stroke, model parameters, mode and
validity. It recomputes only the `D` magnitude needed for the chart's
correction term; it does not regenerate or apply a command. It exports gain
and diagnostic bounds/limits; only `U` and gain are outputs of the original
chart.

The caller must supply mutually consistent `C`, `U`, frequency, mode and time
constants from the same observation. The C module does not prove that `U`
matches its inputs or is fresh. In the disconnected composition test, Stage 2
`OK` and `AMPLITUDE_CLAMPED` results are accepted, the clamp indication is
retained separately, finite binary64 coefficients are explicitly narrowed,
then Stage 3 is run before Stage 4. Scheduler and compensation errors set
separate availability flags; they are not consumed as successful zero values.
No production integration is implied.

In addition to the chart gates, the C candidate rejects unavailable
coefficients or compensation, nonfinite `C` or `U`, nonfinite or nonpositive
radius/speed/acceleration/time constants, margin outside `(0,1]`, and nonfinite
computed bounds/limits/gain. Status codes identify failures and clear all
non-null outputs. The original chart does not define these extra checks. A
positive ratio can overflow to infinity for extremely small nonzero bounds;
as in the chart's minimum, this does not change an existing finite gain of one.
Unsafe fast-math and finite-only GCC modes are rejected. Zero, subnormal and
boundary behavior still requires a separately approved target policy.

## Offline validation and observed differences

Run with the adjacent Thesis repository and existing MATLAB and MinGW tools:

```powershell
python validation\excitation_scaling\run_matlab_reference.py
python -m unittest discover -s validation\excitation_scaling -p test_scaling.py -v
```

`MATLAB_EXE` and `CC` may select existing executables. The wrapper reads and
hash-checks the actual chart without saving the model. For diagnostic bounds
and limits only, it makes a temporary instrumented copy with two additional
outputs, initializing them to zero for early-return cases. It compares the
copy's `U` and gain with the **unchanged** chart on every original-input and
float-input case. The instrumented `b` and `lim` on gated cases are testing
diagnostics, not chart outputs. The generator overwrites only this stage's
MATLAB fixture.

The 10,204 chart cases comprise all 10,192 Stage 3 scheduler/simulation and
time-constant fixtures plus 12 synthetic cases for zero, near-zero, gate
rounding, coincident constraints and the transition at gain one. Synthetic
coefficients probe the chart; they are not new optimized tables. Two limits
are confirmed simultaneously active in one case. The test compares Stage 3
`U`, Stage 4 gain and all four diagnostic bounds and limits. It also compares
gain against all 13,440 **previously archived** scheduler-validation scales.
Repeated C evaluations and a separate MATLAB fixture regeneration are
byte-identical.

The [MATLAB fixture](matlab_reference.csv) SHA-256 is
`c1e8c0e75a354187e1a7690f1d5d048eaabec1c385d2322035898cf2c82d8ed9`.
The [wrapper](run_matlab_reference.py) SHA-256 is
`0242c8aae3a44f18d29f6f11f4d9b941ef16194bcb434362308f1a8186449bc6`,
and the [MATLAB generator](generate_matlab_reference.m) SHA-256 is
`9addb48f3741a8d9370a74d0bf5bc548ae997e0c2a78210a6fab9e386be6fd5c`.
The consumed [Stage 3 fixture](../actuator_compensation/matlab_reference.csv)
SHA-256 is `0dbd1533e1db5fe13afc11201903938ec4d85b24a9dff69ff374d2b53bcbaa60`.

Comparisons to original-input MATLAB include narrowing; float-input MATLAB
widens the binary32 inputs again before evaluating the chart and therefore
helps separate input narrowing from float arithmetic. Relative statistics
below omit reference magnitudes `<= 1e-12`; the important excluded
near-stroke case is reported separately below.

| Output, pipeline C vs original-input chart | Max absolute error | RMS error | Max relative error |
| --- | ---: | ---: | ---: |
| Gain | `3.2495e-7` | `5.3394e-8` | `3.3176e-7` |
| Displacement bound | `2.3121e-9 m` | `5.5900e-10 m` | `1.9104e-7` |
| Speed bound | `7.7224e-8 m/s` | `1.2034e-8 m/s` | `3.0121e-7` |
| Command bound | `4.6858e-9 m` | `8.7556e-10 m` | `2.8475e-7` |
| Acceleration bound | `2.8684e-6 m/s²` | `4.4373e-7 m/s²` | `3.1030e-7` |
| Displacement limit | `6.7056e-10 m` | `2.6923e-10 m` | `2.8422e-8` |
| Speed limit | `8.2396e-10 m/s` | `7.9703e-10 m/s` | `6.4714e-9` |
| Command limit | `1.5332e-9 m` | `6.0939e-10 m` | `6.5485e-8` |
| Acceleration limit | `0 m/s²` | `0 m/s²` | `0` |

Pipeline gain vs float-input chart: maximum `3.0108e-7`, RMS `5.1022e-8`.
The Stage 3 complex `U` vs that reference has maximum `1.7721e-9 m` and RMS
`1.8978e-10 m`. Against the 13,440 archived scales, maximum gain difference
is `3.3332e-7`, RMS `7.0434e-8`, and maximum relative error `3.4753e-7`.
The largest signed C-minus-original-chart gain difference is **positive**
`3.2495e-7`; C is not guaranteed to be conservative relative to binary64.
The tests use explicitly provisional absolute gain gates of `2e-6`, bounds
gates of `[2e-8, 5e-7, 2e-8, 1e-5]` in their respective SI units, and
`3e-8` for limits in their respective SI units. These are software
regression gates, **not** prevalidated physical or safety acceptance limits.

### Boundary and branch assessment

- Three deliberately crafted binary64 values (`2 - 1e-8 rad/s`,
  `12 + 1e-7 rad/s`, and `30 + 1e-7 mm`) are rejected by the original chart
  but narrow to accepted binary32 endpoints. These are three explicit
  original-domain gate mismatches; there were **zero** float-domain gate
  mismatches. Validate before narrowing if that policy is ultimately chosen.
- Among float-domain accepted cases there was **one** branch-selection
  difference: at a synthetic gain-one transition the float-input chart chose
  the unscaled branch while C chose the command bound. Their gains differ by
  `-5.9605e-8`; the two reference candidates differ by `1.3516e-8`. The test
  reports every branch mismatch and checks that any such mismatch is within
  a separately identified provisional `1e-6` near-tie gap; it does not hide
  branch differences inside an aggregate gain tolerance.
- At the first binary32 stroke above `1e-6 mm`, subtracting `1e-9 m` causes
  cancellation. The float-input MATLAB command limit is `1.1116208e-16 m`,
  versus C `1.1102230e-16 m` (relative error `-0.12574%`). Corresponding
  gains are `1.0390472e-13` and `1.0377405e-13` (relative error `-0.12576%`).
  Both remain positive in this host test. Absolute differences are tiny but
  relative error is not represented by the aggregate table's `1e-12` cutoff.
  The treatment of this boundary and any needed safety margin remain open.
- Valid all-zero and near-zero coefficients produced gain one. Reference
  behavior for invalid/nonfinite parameters remains distinct from the C
  candidate rejection policy.

These are observed numerical results on the tested host/domain, not general
error bounds, a guarantee that float outputs conservatively enforce every
constraint, or evidence of real actuator performance.

## ARM compile and preservation

The cached `arm-none-eabi-gcc` 12.3.1 built the standalone object without
warnings using:

```text
-std=c11 -Os -mcpu=cortex-m4 -mthumb -mfloat-abi=soft
-ffunction-sections -fdata-sections -fstack-usage -Wall -Wextra -Werror -pedantic
```

The object contains 1,712 bytes of code, 20 bytes read-only data, and zero
`.data`/`.bss` static RAM. Input/output structures are 100/36 bytes; there is
no persistent state. GCC reports 240 bytes static stack for the function,
excluding helper/library stack. Undefined calls include `sinf`, `cosf` and
`hypotf` (math library), `memset`, and ARM `__aeabi` soft-float helpers.
The module makes no allocation call. The grid entails 645 sine and 645 cosine
evaluations per accepted invocation; compile-only evidence establishes
neither target execution time nor worst-case stack or real-time feasibility.

Existing regression results: Stage 1 reference tests 10 passed; Stage 1E.1
verified all 108 recorded hashes and passed ten datasets plus interface tests;
Stage 1E.2 interface and stationary replay passed; Stage 2 scheduler tests 6
passed including 1,920 MATLAB comparisons; Stage 3 tests 7 passed; Stage 4
tests 7 passed; passive diagnostic host tests 16 passed using fake serial;
production-firmware protocol/source-contract host tests
118 passed plus 16 subtests. No production firmware build, target execution,
or physical experiment was performed. Stage 3's separate Workbench regression
had required a mocked completion dialog; it was not rerun in Stage 4.

The Stage 4 start-of-stage snapshot covers 376 existing files, including all
captures, passive diagnostic sources/artifacts, production and desktop
sources/tests, prior modules and results, reference model/dictionary, and
archived scheduler inputs. It supplements the Stage 3 report's earlier
322-file baseline and separately preserved corrected-diagnostic evidence.
All 376 hashes matched on recheck; all 30 corrected-diagnostic source hashes
also still match the recorded build inputs.

## Engineering decisions and next stage

1. Decide and formally validate handling of pre-narrowing gates, the
   near-zero-stroke cancellation, zero bounds, simultaneous/near-tied
   constraints, nonfinite inputs and unavailable/stale upstream values.
2. Establish that `C`, `U`, frequency and time constants are coherent at the
   call boundary; the current disconnected API cannot enforce this.
3. Assess single-precision conservatism and the exact target math library,
   linked memory, stack, timing and worst-case execution; 1,290 trigonometric
   evaluations per call make timing an explicit risk.
4. Independently validate the physical actuator model and constraint values,
   and preserve all Stage 1 estimator and hardware-validation limitations.

Subject to separate approval, the next disconnected stage should audit the
reference Fourier command generator and its interfaces, without integrating it
or operating hardware. No such work is authorized by this report.
