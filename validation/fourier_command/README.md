# Stage 5: disconnected Fourier waveform mathematics

This is an offline reference audit and numerical candidate, **not an approved
physical command path**. No active controller, governor, motor interface,
production firmware, Workbench, model or dictionary was changed. No hardware
was accessed.

## Baseline and reference provenance

- Firmware `master` is at `4410439217ed06fbeacb317b12dc42686c7f1046`;
  Thesis `main` is at `b32a203cc031e2f2f481b6fc8347ed69e662921d`. Both had
  substantial pre-existing uncommitted changes. The model was already marked
  modified; the current waveform, PLL, and parent-wiring archive members are
  byte-identical to their committed counterparts.
- [Stage 1](../adaptive_pll/STAGE1_COMPLETION.md) is PASS WITH LIMITATIONS.
  The current PLL script hash remains
  `ca74c8448ed08e77e1f0cbbf3be4a9b02ba9f4eb0b999785646c391b44666`.
  [Stage 2](../fourier_scheduler/README.md) provides LP3/LP5 signed absolute
  millimetre coefficients. [Stage 3](../actuator_compensation/README.md)
  supplies five compensated complex coefficients in metres.
- The [Stage 4 report](../excitation_scaling/README.md) records seven tests,
  10,204 chart and 13,440 archived comparisons, three pre-narrowing gate
  differences, one near-tie branch difference, 0.126% relative error at the
  near-minimum-stroke boundary, successful ARM compilation, and 376 matched
  preservation hashes. **Binary32 scaling is not proved conservative; this
  remains a pre-integration blocker and Stage 5 does not resolve it.**

The authoritative waveform function is `Fourier_Command_Generator` in:

```text
04_Simscape/Models/Pendulum_Release_Mechanism_Simscape_Model.slx
  07_Excitation_Controller/Excitation_Selection/Adaptive PLL Excitation/
  03_Practical_Controller/04_Fourier_Command_Generator/Fourier Command Generator
  archive member: simulink/stateflow/chart_101.xml
```

Its decoded UTF-8 script SHA-256 is
`787ff172fabe5d43eba1851631d77cc56c4cadd9ce8a2533fb083c2b14cd16c3`.
Script lines 28-30 initialize outputs, 42-56 gate inputs, 62-68 define
harmonics and the ramp, and 72-73 generate the raw waveform. Model archive
member `simulink/systems/system_1172.xml` establishes the parent wiring;
`system_1525.xml` shows the intervening multiplication of scaling gain by
amplitude-regulator factor `rho`. The generator's `raw_m` goes to the
separate stateful predictive governor, which emits millimetres. Its other
output, `ramp`, is terminated at this parent level.

Thus the actual ordering is **scheduler -> compensation and scaling ->
amplitude regulation of gain -> waveform -> predictive governor**, not a
direct unconditional scaling-to-waveform connection. The current dictionary
sets amplitude regulation disabled (`rho=1` in that mode), mode 5,
`Matched_Ramp_Time=1 s` and `Controller_Ts=0.005 s`. No regulator or governor
is implemented here. Model SHA-256 is
`060349828f935c95bc702c256f024844337c8ec2aae47c86fc35c6d922dde0ce`;
dictionary SHA-256 is
`2a7902021ffcb524c17d8c8565b5346a383aa5941341e02b125a63d1247eb9c6`.

The historical `03_MATLAB/Validation/Validate_Practical_Fourier_Simscape.m`
and `Results/PracticalFourierSimscape_20261212_224026_219` provide 16
LP3/LP5, 7.5/20 mm, clean/combined, level 1/2 simulated sample streams.
They are archived simulations, not physical hardware evidence. The 16 sample
hashes are recorded in [the Stage 3 manifest](../actuator_compensation/matlab_reference_sources.csv)
and checked before fixture generation. Across all valid archived samples,
phase ranges from `4.72156` to `83.34043 rad`, and frequency from `4.77430`
to `5.54232 rad/s`. The archive records `ramp_s=1`, `tauA=0.02 s` and
`tauR=0.0001 s`.

## Reference contract

Inputs are fundamental amplitude `a` [rad], pendulum phase `phi` [rad],
pendulum frequency `w` [rad/s], PLL `valid`, time `elapsed` [s] since
acquisition, five complex compensated coefficients `U` [m], scalar
`excitationGain` [dimensionless], stroke `Z` [mm], mode and ramp time [s].
`U` has harmonic ordering `[1,3,5,7,9]`; both LP3 and LP5 process all five
supplied entries. LP3 normally receives zero last-two scheduler coefficients.
The actuator compensation reference describes linear pivot displacement; it
does not establish an independent physical homing origin.

The chart sets both outputs to zero, then returns if mode is not 3 or 5, if
`Z <= 1e-6 mm`, if validity is false, if any of `[phi,w,a,elapsed]` is
nonfinite, if `a < 0`, or if `w` is outside inclusive `[2,12] rad/s`.
Unlike the compensation/scaling chart, this waveform chart does **not** gate
`Z > 30` or explicitly check that `Z`, `U`, gain or ramp time are finite.
It does not specify production behavior for abnormal auxiliary inputs.
Frequency and amplitude are gates only; they do not otherwise enter the
waveform. Negative finite elapsed time is permitted and produces zero ramp
when the ramp time is positive.

For ordinary finite inputs and positive ramp time, the exact chart equations
and order are:

```text
n = [1,3,5,7,9]
x = min(1, max(0, elapsed / Matched_Ramp_Time))
ramp = x^3 * (10 - 15*x + 6*x^2)
raw_m = -excitationGain * ramp * imag(sum(U .* exp(2i*phi*n)))
```

`raw_m` is in metres and `ramp` is dimensionless. There is no additional
stroke normalization, amplitude multiplication, derivative or clipping.
The negative sign and complex sine/cosine convention are part of the chart.
The chart is stateless; each invocation initializes its outputs and the
caller supplies acquisition elapsed time. There is no internal reset or clock.

The PLL reference outputs **unwrapped** phase; neither chart wraps `phi`.
Mathematically the waveform has period `pi` in pendulum phase, but finite
precision can change the numerical result at equivalent phases. The chart
accepts all finite phase values; the archived simulations are not a
validation of arbitrarily long phase accumulation.

## C interface and candidate policies

[`fourier_command.h`](../../lib/fourier_command/src/fourier_command.h) and
[`fourier_command.c`](../../lib/fourier_command/src/fourier_command.c) expose
`fourier_command_evaluate`, with binary32 arrays, two output values and
explicit statuses. There is no persistent state or allocation. The expansion
of each imaginary term is `real(U)*sin(2*phi*n) + imag(U)*cos(2*phi*n)`;
the operation sequence and library rounding need not be bit-identical to
MATLAB's complex `exp` and `sum`.

Separate **candidate** checks reject unavailable coefficients or gain,
nonfinite auxiliary inputs, nonpositive ramp time, and nonfinite calculated
angles or outputs. They clear non-null outputs and return an error status.
The reference does not define these checks; in particular this implementation
does not invent a gain range or an upper stroke gate. The caller must ensure
frequency, mode, coefficients, gain and phase are coherent and fresh. Unsafe
GCC fast-math and finite-only modes are rejected. No target library or
floating-point environment has been characterized.

## Offline validation

The [wrapper](run_matlab_reference.py) verifies the exact chart script, Stage 4
fixture, archived metadata and manifest, and all 16 archived sample hashes,
extracts the unchanged chart to a temporary directory and runs
[the MATLAB generator](generate_matlab_reference.m).
It does not save the model. Reproduce with existing MATLAB and MinGW:

```powershell
python validation\fourier_command\run_matlab_reference.py
python -m unittest discover -s validation\fourier_command -p test_*.py -v
```

The [fixture](matlab_reference.csv) contains **12,300 chart cases**:
10,204 Stage 4 input cases with a deterministic phase/ramp sweep, 2,080
sampled archived simulation rows, and 16 synthetic phase, ramp and gating
cases. Both LP3 and LP5, zero input, frequency endpoints, gate rounding,
negative/zero/full ramp, phase-period boundaries and large unwrapped phases
are exercised. Stage 4 cases use its float-input MATLAB `U` values and its
original- and float-input gains; they are not a full original-binary64
scheduler-to-waveform replay. Archived compensated coefficients are reconstructed from the
archived signed coefficients and recorded model time constants; elapsed
time is derived from the first valid sample and the archived `Scale` is used.
The reference waveform then agrees with the archived raw signal to the
precision below. This is a reconstruction of archived inputs, not a new
simulation or a claim that the historical archive recorded every internal
signal.

Two independent fixture regenerations were byte-identical; SHA-256:
`ffc88cdc1cb59791eb13c957459d3062136c6b86ba10e73e792960fb1918ba29`.
The generator SHA-256 is
`ec29e50b63ac293b50381f6411195ebff2c183d79bbf64ece8ba6aa606d1459e`;
the wrapper SHA-256 is
`e1b047dcc99f389a2a081debc4b38a29e566330f27fd28c4ffbee9342a698b62`.
Repeated C evaluations were byte-identical on the host.

| Comparison | Cases | Maximum absolute error | RMS error |
| --- | ---: | ---: | ---: |
| C raw vs MATLAB on widened binary32 inputs, `abs(phi)<=100` | 12,297 | `2.7064e-8 m` | `3.7391e-9 m` |
| C ramp vs widened binary32 MATLAB | 12,300 | `4.6311e-7` | `7.9196e-8` |
| MATLAB raw vs archived raw | 2,080 | `1.3800e-15 m` | `4.4202e-16 m` |
| C raw vs archived raw | 2,080 | `9.9136e-8 m` | `1.8093e-8 m` |
| C raw vs original-input chart, `abs(phi)<=100`, all cases | 12,297 | `0.00115845 m` | `1.4471e-5 m` |
| Same, excluding gate changes and gain differences `>=1e-4` | 12,292 | `1.0959e-7 m` | `1.2926e-8 m` |
| C compensation -> scaling -> waveform vs float-input chart | 9,548 | `2.7387e-8 m` | `3.2413e-9 m` |

Relative errors are intrinsically unstable around waveform zero crossings.
For 11,400 cases with `abs(reference raw)>1e-8 m`, the maximum relative
float-input error was `1.742%`, RMS `0.0184%`. The largest involved reference
`1.1342510e-6 m` and C `1.1540056e-6 m`. The test's `1e-7 m` ordinary-phase
absolute raw and `1e-6` ramp thresholds are **provisional software regression
gates**, not validated engineering or physical acceptance requirements.
They do not apply to the separately reported large-phase or gate differences.

### Boundaries, phase growth and statuses

- No float-domain reference-gate mismatch was seen. Four comparisons of the
  two crafted original frequencies `2-1e-8` and `12+1e-7 rad/s` rejected by
  the binary64 chart became accepted after narrowing, once in the Stage 4
  fixture and once in synthetic waveform cases. Original-input maxima above
  include these and the Stage 4 stroke `30+1e-7 mm` case: the latter is
  rejected by original Stage 4, accepted after narrowing, but **not** rejected
  by the waveform chart itself. Its gain changes from 0 to 1 in the fixture.
  The largest associated waveform difference is `0.00115845 m`. These are
  explicit boundary-policy differences, not ordinary float roundoff.
- The Stage 4 near-zero-stroke cancellation (`0.126%`) and near-tie branch
  difference remain exactly as reported in Stage 4. The Stage 5 composition
  does not repair or suppress them.
- For the three exploratory phases `1000.123456`, `100000.123456` and
  `10000000.123456 rad`, maximum C error vs widened float-input MATLAB is
  `3.0670e-7 m`; vs original-input MATLAB it is `6.82794e-4 m`. At the last
  phase, narrowing produces `10000000.0f`; C gives `3.02881e-5 m` while the
  original-input chart gives `-6.52505e-4 m`. These stress cases are outside
  the archived phase range and demonstrate an unresolved long-duration
  precision risk, not a validated operating limit.
- The synthetic period and ramp-endpoint checks passed within their separate
  numerical tolerances. The input gate is discontinuous by design; no general
  continuity guarantee is inferred across validity changes.
- In the 10,204-case Stage 3/4/5 composition, 9,548 upstream inputs were
  accepted and 656 rejected (640 disabled-stroke, 16 PLL-invalid waveform
  statuses). Candidate availability checks prevent a failed upstream status
  being treated as a successful zero. The test uses unity regulation, the
  current disabled-regulator setting; a separate supplied-factor check tests
  the multiplication interface without implementing or validating PI logic.

## Embedded compilation, regression and preservation

Cached ARM GCC 12.3.1 built without warnings using
`-std=c11 -Os -mcpu=cortex-m4 -mthumb -mfloat-abi=soft
-ffunction-sections -fdata-sections -fstack-usage -Wall -Wextra -Werror -pedantic`.
The object contains **872 bytes code**, no separate read-only-data section and
zero static `.data`/`.bss`. ARM input/output structures are 76/8 bytes;
there is no persistent state. GCC reports 48 bytes static function stack,
excluding helper-library stack. Undefined calls include `sinf`, `cosf`,
`fminf`, `fmaxf`, and ARM soft-float helpers; there is no allocation call.
Compilation does not measure target execution time, stack including libraries,
or real-time feasibility.

Stage 5 has six passing tests. Existing regressions: adaptive PLL reference
10 and Stage 1C 3 passed; Stage 1E.1 verified 108 hashes and ten reference
datasets, and Stage 1E.2 passed interface and stationary replay; scheduler 6
passed including 1,920 MATLAB comparisons; compensation 7 passed; scaling 7
passed; production firmware protocol/source contracts 118 passed. These are
host and offline tests, not target tests. No Workbench suite or firmware build
was run in this stage. Prior Workbench testing included a mocked completion
dialog, and passive diagnostic host tests use fake serial interactions.

All 376 recorded Stage 4 baseline hashes matched at Stage 5 start and final
recheck; Stage 4 source, tests and fixture also retained their starting
hashes. The 16 archived sample hashes and the PLL, compensation, waveform,
model and dictionary hashes were checked. Existing recordings, prior
optimization tables, diagnostic sources and production files were not edited.

## Open decisions and recommended next stage

1. Establish conservative Stage 4 binary32 constraint treatment and resolve
   pre-narrowing, near-zero-stroke and near-tie policies before any integration.
2. Characterize unwrapped phase accumulation, argument reduction, float
   precision and target `sinf`/`cosf` behavior over a specified mission
   duration; do not silently add wrapping or change the validated PLL.
3. Decide stale/unavailable input, reset, ramp, coefficient/gain coherence and
   amplitude-regulator handoff policies; validate any choices separately.
4. Independently validate actuator dynamics, limits, target timing and stack,
   while retaining all Stage 1 hardware and calibration limitations.

Subject to explicit approval, Stage 6 should **audit** the current predictive
governor, its state/reset and feasibility contracts, and its numerical
validation artifacts. Any implementation decision must preserve the above
blockers; this report authorizes no integration or hardware operation.
