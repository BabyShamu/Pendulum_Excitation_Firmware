# Stage 6: disconnected predictive constraint governor

**Research candidate only.** No production controller, actuator command path,
physical hardware, model, dictionary or archived validation artifact was
changed. This comparison does not establish physical constraint compliance,
conservative rounding, real-time feasibility or operating readiness.

## Baseline and authority

- Firmware `master` is at `4410439217ed06fbeacb317b12dc42686c7f1046`;
  Thesis `main` is at `b32a203cc031e2f2f481b6fc8347ed69e662921d`.
  Both had substantial pre-existing uncommitted changes. The Thesis checkout
  had 446 changed entries at both the start and final check; the model was
  already marked modified. Firmware tracks `origin/master`, with six modified
  passive-diagnostic files and untracked recordings, earlier stage modules and
  validation artifacts, plus this stage's new module and validation files.
- [Stage 1](../adaptive_pll/STAGE1_COMPLETION.md) is PASS WITH LIMITATIONS;
  its current decoded adaptive-PLL chart SHA-256 is
  `ca74c8448ed08e77e1f0cbbf3be4a9b02ba9f89f4eb0b999785646c391b44666`.
  The prior disconnected modules are [scheduler](../fourier_scheduler/README.md),
  [actuator compensation](../actuator_compensation/README.md),
  [constraint scaling](../excitation_scaling/README.md), and
  [waveform generation](../fourier_command/README.md).
- Stage 4 reported seven tests, 10,204 chart comparisons, 13,440 archived
  scaling-value comparisons, three input-narrowing gate differences, one
  near-tie branch difference, maximum near-minimum-stroke relative error
  0.126%, successful ARM compilation and 376 matched preservation hashes.
  **Its binary32 conservatism issue remains a pre-integration blocker.**
- Stage 5 reported six tests, 12,300 chart cases and a successful ARM
  compile, with all 376 preservation hashes matched. For `abs(phi)<=100 rad`,
  its maximum and RMS waveform errors against the widened-binary32-input chart
  were `2.7064e-8 m` and `3.7391e-9 m`; archived valid phase was
  `4.72156..83.34043 rad`. An exploratory unwrapped phase
  `10000000.123456 rad` narrowed to `10000000.0f`, with `6.82794e-4 m`
  original-input chart discrepancy. The ARM object was 872 bytes. Large
  unwrapped phase accuracy remains unresolved.

The current authoritative governor is the MATLAB Function chart in
`04_Simscape/Models/Pendulum_Release_Mechanism_Simscape_Model.slx`:

```text
07_Excitation_Controller/Excitation_Selection/Adaptive PLL Excitation/
03_Practical_Controller/05_Predictive_Constraint_Governor/
Predictive Constraint Governor
  archive member: simulink/stateflow/chart_118.xml
  decoded script SHA-256:
  4e0b19b81e734ce5bba702af3cf3848da6d36ab5af8e01b2461c28a546cab6f5
```

The current chart and its subsystem wiring match the corresponding committed
model archive members, despite the already-modified model file. The full model
SHA-256 is `060349828f935c95bc702c256f024844337c8ec2aae47c86fc35c6d922dde0ce`
and its data dictionary SHA-256 is
`2a7902021ffcb524c17d8c8565b5346a383aa5941341e02b125a63d1247eb9c6`.
The decoded script lines referenced below are within `chart_118.xml`.

The nested parent wiring in `system_1172.xml` is **scheduler -> actuator
compensation and constraint scaling -> amplitude regulation (`gain * rho`) ->
waveform `raw_m` -> predictive governor -> `Z_Cmd_mm`**. Parent wiring
`system_1511.xml` terminates governor outputs 2-6; only output 1 is passed on.
The regulator is a separate PI component, not implemented in this stage. The
current dictionary disables amplitude regulation, in which mode `rho=1`.
The governor predicts the output of its internal actuator model; it does not
consume measured actuator feedback. Constraint scaling and waveform generation
do not replace this stateful predictor, and none of these modules provides
firmware homing, fault or motor-control protection.

The archived `Validate_Acceleration_Aware_Fourier_Controller.m`
(`813a6858c9839f42df76e4173b08240f25fb3a1d46cc22a913cf87ce059e4708`)
and `Validate_Practical_Fourier_Simscape.m`
(`74ca5e7fdc33dcf6457395d300b1545e8a9dd0e6e1a59399f2eb9b8b0032d486`)
are supporting validation sources. The earlier
`Validate_PLL_Predictive_Governor.m`
(`eb1ab7cf1310da7e71e2313f4e42d1d849e0943da7c397d608ee3907e9df67cf`)
is an exploratory two-constraint implementation, not authority for the
current acceleration-aware chart. Optimization and identification were not
rerun. Historical simulation results are not physical-validation evidence.

## Mathematical and lifecycle contract

The reference inputs, in chart order, are raw desired linear displacement
`raw_m` [m], stroke [mm], mode, pulley radius [mm], motor speed limit [rad/s],
motor acceleration limit [rad/s^2], actuator time constant `tauA` [s],
regularizer time constant `tauR` [s], sample time `Ts` [s], ramp time [s],
and margin [dimensionless]. Its six outputs are governed linear displacement
[mm], interpolation factor `lambda`, predicted peak absolute stroke [mm],
predicted peak absolute motor speed [rad/s], predicted peak absolute linear
acceleration [m/s^2], and fallback-feasible boolean. No independent physical
position origin is established by this numerical interface.

Current nominal dictionary settings are stroke `7.5 mm`, pulley radius
`6.366197723675814 mm`, motor speed `20 rad/s`, motor acceleration
`314.15926535897927 rad/s^2` (linear `2 m/s^2`), `tauA=0.02 s`,
`tauR=0.0001 s`, `Ts=0.005 s`, ramp time `1 s`, margin `0.98`, and mode 5.
These are simulation parameters, not hardware safety approvals. The ramp and
margin are asserted as valid inputs, but neither is otherwise used in the
governor feasibility equations.

The persistent state is `x=[z,v,r]` in `[m,m/s,m]` and previous held command
`prev` in m. Both initialize to zero. On an invocation with mode 0, the
chart resets state and returns command and peaks zero, `lambda=1` and
fallback true before checking other parameters (script lines 47-74). Enabled
modes are 3 and 5. The chart asserts finite stroke in `[0,30] mm`, positive
radius, speed and acceleration limits, `tauA>tauR>0`, positive `Ts` and ramp,
and `0<margin<=1` (lines 76-91). Stroke `<=1e-6 mm` asserts state and
previous command are exactly zero, then returns zero (lines 109-117).
The active feasibility calculation additionally asserts `k>0` and
`H=1 s >= 1/a`. The chart has no raw-availability input and does not
explicitly reject nonfinite raw values; do not infer general behavior for
nonfinite parameters from these assertions.

For a held command `c` [m] and the state at the beginning of the sample:

```text
a = 1/tauA; b = 1/tauR; k = b-a
d = a^2*(r0-c)/(a-b)^2
A = z0-c-d
B = v0+b*d+a*A
z(t)   = c+d*exp(-b*t)+(A+B*t)*exp(-a*t)
v(t)   = -b*d*exp(-b*t)+(B-a*(A+B*t))*exp(-a*t)
r(t)   = c+(r0-c)*exp(-b*t)
acc(t) = b^2*d*exp(-b*t)+(a^2*(A+B*t)-2*a*B)*exp(-a*t)
```

For each trial `c`, the chart obtains extrema from endpoints and roots of
`L+M*t+N*exp(-k*t)=0` on `[0,H]`, split at the possible derivative root,
with up to 52 bisections per root (lines 348-445). Coefficients `(L,M,N)`
for position, velocity and acceleration extrema are, respectively:

```text
(B-a*A,       -a*B,   -b*d)
(a^2*A-2*a*B, a^2*B,   b^2*d)
(3*a^2*B-a^3*A, -a^3*B, -b^3*d)
```

The chart also includes analytic tail bounds after `H` (lines 277-327):

```text
tailZ = abs(c) + abs(d)*exp(-b*H) + (abs(A)+abs(B)*H)*exp(-a*H)
tailV = b*abs(d)*exp(-b*H) + (abs(B-a*A)+a*abs(B)*H)*exp(-a*H)
tailA = b^2*abs(d)*exp(-b*H)
        + (abs(a^2*A-2*a*B)+a^2*abs(B)*H)*exp(-a*H)
```

The peak of each absolute response and its tail bound is tested using metre
units and the exact fixed guards (lines 329-338):

```text
peakZ <= stroke_mm/1000 - 1e-9
peakV <= radius_mm/1000 * motor_speed_limit - 1e-8
peakA <= radius_mm/1000 * motor_accel_limit - 1e-7
abs(c) <= stroke_mm/1000 - 1e-9
```

The chart first tests `prev`; if it is infeasible it asserts rather than
returning a normal result. If the nominal `raw_m` is feasible it chooses
`lambda=1`; otherwise it performs 28 bisections over the interpolation from
`prev` to raw and checks the selected command again. If that is infeasible it
asserts. Only after these checks does the chart advance the held actuator
model by exactly `Ts` and store the selected command as `prev` (lines
119-142, 187-250). Thus a fallback output of false is not an ordinary
successful result. A selected-command-infeasible assertion was not observed
in these tests.

## Standalone candidate and policy differences

[`predictive_governor.h`](../../lib/predictive_governor/src/predictive_governor.h)
and [`predictive_governor.c`](../../lib/predictive_governor/src/predictive_governor.c)
implement the equations and sequencing with caller-owned state, no allocation,
and no HAL, timer, UART, sensor, motor or Workbench dependency. The default
uses binary64. `PREDICTIVE_GOVERNOR_SINGLE_PRECISION` is an experimental
binary32 build, not an accepted substitute; all callers must use the same
definition. Fast-math builds are rejected.

Unlike the chart, the C candidate returns explicit status categories for
assertions and numerical errors. Non-OK status clears outputs and leaves state
unchanged. A `raw_available` flag and explicit nonfinite checks are
**proposed C input policies**, not reference behavior; mode 0 and zero-stroke
handling occur before raw consumption. For reference assertions MATLAB
terminates the chart call: C's atomic failure handling is an integration
choice, not a proof of identical runtime recovery. A reset call is
`predictive_governor_init`, which returns an invalid-argument status for a
null state; an actual mode-0 step also resets state.
The numerical output named `command_mm` is not authorized for physical use.

## MATLAB comparison and boundary behavior

The [generator](generate_matlab_reference.m), invoked through
[`run_matlab_reference.py`](run_matlab_reference.py), extracts the
hash-verified current chart and checks all 16 archived sample-file hashes from
the [Stage 3 manifest](../actuator_compensation/matlab_reference_sources.csv).
Temporary instrumentation exposes internal states; on every original-input
case the generator checks all six original outputs and assertion outcome
against a separate uninstrumented chart copy. A second chart copy uses inputs
narrowed to binary32 then widened to MATLAB double. Unexpected MATLAB errors
are rethrown, not treated as reference assertions.

The resulting [`matlab_reference.csv`](matlab_reference.csv) has 2,440 rows:
four independent **600-sample prefixes** of archived LP3/LP5, 7.5/20 mm
simulations, one 10-step lifecycle/assertion sequence, and 30 isolated
acceleration, synthetic speed, and synthetic stroke/command boundary/reset
samples. These are not four complete archived experiments. The chart state
evolves across each prefix; the boundary cases are reset between probes.
Five original-input calls assert; 2,435 are successful. Two initial
generations were byte-identical; the fixture SHA-256 is
`bc72998d4fe5eb2773c72a3feffc15df257c8ab5243982fa1c4e3167cae4a15d`.

For the default binary64 C candidate against the actual original-input chart,
the successful samples had **zero status, branch or fallback mismatches**:

| Quantity | Max absolute error | RMS error |
|---|---:|---:|
| Command [mm] | 5.1514e-14 | 8.2959e-15 |
| Lambda | 4.9960e-16 | 1.2080e-16 |
| Peak stroke [mm] | 5.1514e-14 | 9.7300e-15 |
| Peak motor speed [rad/s] | 7.4607e-14 | 1.7554e-14 |
| Peak acceleration [m/s^2] | 3.9080e-14 | 2.5868e-15 |

Maximum state absolute differences were `5.2042e-17 m` position,
`5.2736e-16 m/s` velocity, and `5.0307e-17 m` each for regularizer and
previous command. Maximum relative errors for `abs(reference)>1e-10` were
`5.043e-15` command, `4.535e-15` lambda, `1.006e-14` peak acceleration,
and `7.917e-14` position. Against the 2,400 logged archived outputs, maximum
differences were `8.349e-14 mm` command, `4.996e-16` lambda,
`7.461e-14 mm` stroke, `1.599e-13 rad/s` speed, and
`1.219e-13 m/s^2` acceleration.

Provisional regression gates are command `<1e-9 mm`, lambda `<1e-8`, and
peak acceleration `<1e-9 m/s^2`; these are **not** validated safety or
physical acceptance requirements. On these samples binary64 lambda error
ranged from `-4.9960e-16` to `+4.9960e-16`, and peak acceleration error from
`-3.1974e-14` to `+3.9080e-14 m/s^2`. Finite comparisons do not prove global
rounding conservatism, even for binary64.

The experimental binary32 C build, compared with the MATLAB chart receiving
the same widened binary32 inputs, showed:

- **1,048 status mismatches**, cascading from four first unexpected fallback
  assertions at sample 344 of sequences 1 and 3 and sample 334 of sequences 2
  and 4. After an error the C candidate freezes state, so later failures are
  not 1,048 independent events; per-sequence totals are 257, 267, 257, 267.
  At each first failure, a separate binary64 C probe using the exact float
  state and widened float inputs succeeded in sequence 1 but also asserted
  fallback in sequences 2-4. Thus both the precision of the immediate decision
  and accumulated state differences can matter; these probes are not
  additional MATLAB reference comparisons.
- Three isolated nominal-acceleration boundary branch differences: float C
  chose `lambda=1`, while MATLAB chose `0.999999925494194`; C predicted
  `1.9999995231628418 m/s^2`, and MATLAB's selected-command peak was
  `1.99999989161201 m/s^2`. The differing predictions and decisions do not
  establish conservative behavior.
- Among 1,388 jointly successful samples, maximum/RMS absolute error was
  `2.9461e-5/9.6697e-7 mm` command, `2.4718e-5/7.8013e-7` lambda, and
  `3.3816e-6/3.6055e-7 m/s^2` peak acceleration. Maximum stroke and speed
  errors were `2.9461e-5 mm` and `1.0081e-5 rad/s`; maximum state errors
  were `3.3431e-9 m` position, `2.7938e-7 m/s` velocity, and
  `2.9406e-8 m` regularizer/previous command. These statistics exclude cases
  where either side asserted.
- Near zero lambda, relative error is misleadingly large: at sequence 3,
  sample 343, C returned `2.4732202291488647e-5` versus MATLAB
  `1.49011611938477e-8`, a relative error of approximately `1658.75`.
- Relative to narrowed nominal limits, the effective binary32 acceleration
  guard is `1.1920929e-7` instead of `1e-7` (+19.2%), speed guard is
  `1.4901161e-8` instead of `1e-8` (+49.0%), and stroke guard is
  `9.3132257e-10` instead of `1e-9` (-6.87%). Separately,
  `30+1e-7 mm` is rejected by the original chart but narrows to accepted
  `30.0f`.

The binary32 test intentionally characterizes these differences; a passing
test run is **not** a binary32 agreement or safety pass. These findings are
separate from Stage 4's scaling boundary issue and Stage 5's phase issue.

To reproduce with the existing MATLAB installation and native compiler:

```powershell
python validation\predictive_governor\run_matlab_reference.py
python -m unittest discover -s validation\predictive_governor -p 'test_*.py' -v
```

The wrapper requires the verified Thesis checkout and archived fixtures.
`MATLAB_EXE` and `CC` can select existing executables. Native comparison
libraries use GCC `-O0 -fno-fast-math -ffp-contract=off`; the separately
compiled `-Os` ARM object was not executed on target.

Stage 6 artifact SHA-256 values:

```text
predictive_governor.c       48d18533f3bb841977a395879cb84f25ab4cc6c92cb37d27b4bd635ac6a9a5e3
predictive_governor.h       a96b090b7862c5c7f1e83ff9f5bd6cf819133a16cc0e388b568afe21b88384aa
generate_matlab_reference.m e6e58ad1340a1c956bcb6d5815d5f1a2159a555fcedb5f188f5e2913efcb895a
run_matlab_reference.py     fdb379b3992eec54dcd6432b040abf6c71e7025b5ee177542a19d5dfb8e22e9d
test_predictive_governor.py dfe29f6066455ffee4104728a170b6c182855a4756204bb37c92c8dab2f25951
```

## Offline interfaces and open lifecycle decision

For 88 valid archived waveform inputs, the Stage 5 C raw waveform differed
from the chart by at most `1.1118e-8 m` (RMS `4.0644e-9 m`). Starting each
binary64 governor check from the corresponding saved MATLAB pre-step state
gave maximum command difference `4.9615e-6 mm`, RMS `1.3410e-6 mm`, and zero
branch mismatches. These are isolated one-step checks, **not** a coupled
multi-sample replay, a conservatism proof, or a physical command validation.

There is a material unresolved availability mismatch: 36 pre-acquisition
Stage 5 C calls report unavailable/PLL-invalid. With `raw_available=false`
the governor candidate rejects the input and preserves state. The Simscape
waveform instead emits zero, and the governor continues stepping its state.
Integration must explicitly decide and validate the desired lifecycle rather
than assuming these paths are equivalent.

The future amplitude-regulator interface must reproduce the reference's
`gain * rho` before waveform generation, its own state, validity and sample
semantics, and the downstream raw-metre signal. It has not been implemented
or exhaustively audited here. Mode/configuration, reset ordering, timestep,
units, status propagation and interaction with Stage 4 conservative
boundaries remain integration decisions. No claim is made that Stage 4
boundary discrepancies have been removed.

## Disconnected ARM compile

The existing cached xPack `arm-none-eabi-gcc` 12.3.1 produced no warnings
with:

```text
-std=c11 -Os -mcpu=cortex-m4 -mthumb -mfloat-abi=soft
-ffunction-sections -fdata-sections -fstack-usage -Wall -Wextra -Werror -pedantic
```

| Object or caller-owned item | Binary64 | Experimental binary32 |
|---|---:|---:|
| Code, summed `.text.*` | 6,236 B | 4,386 B |
| `.rodata` | 24 B | 12 B |
| Static `.data` / `.bss` | 0 / 0 B | 0 / 0 B |
| State / input / output structures | 32 / 88 / 48 B | 16 / 48 / 24 B |
| `step` per-function static stack | 336 B | 176 B |
| `held_feasible` per-function static stack | 264 B | 144 B |
| `stationary_times` per-function static stack | 152 B | 96 B |
| `peak_at_times` per-function static stack | 112 B | 80 B |
| `held_response` per-function static stack | 64 B | 40 B |

Binary64 has unresolved link dependencies on `exp`, `log`, `memset`, and
ARM `__aeabi_d*` helpers; binary32 uses `expf`, `logf`, `memset`, and
`__aeabi_f*`. These object figures exclude linked library code. Neither
candidate allocates dynamically. Per-function stack figures are not a
worst-case call-chain stack measurement and exclude libraries. Compilation
does not measure target execution time.

## Regression, preservation, and remaining decisions

Observed regression results: governor 6 tests; PLL reference 10 tests;
PLL Stage 1E.1 ten datasets plus 108 reverified hashes; PLL Stage 1E.2
interface and stationary replay; scheduler 6 tests including 1,920 MATLAB
comparisons; compensation 7; scaling 7; waveform 6; existing firmware
contracts 118. Existing passive diagnostic tests use fake serial, not
hardware. A previous Workbench regression used a mocked dialog; a complete
Workbench suite and full firmware build were not run in Stage 6.

All 376 recorded Stage 4 baseline hashes and seven separately recorded Stage 5
files were rechecked without mismatch. The current chart and archived sample
hashes are checked during fixture generation. Separately verified SHA-256:
LP3/LP5 scheduler table
`619430ba897e67ce27d8a52a3e0112817738958dbd68d7c7f98165fe7e537937`,
Stage 4 MATLAB fixture
`c1e8c0e75a354187e1a7690f1d5d048eaabec1c385d2322035898cf2c82d8ed9`,
and archived scaling data
`311142e5556d8f4abc037c74250c0faf7ede66eab55373f342effe8156ce72da`.
Pylance found no syntax errors in the new Python test; it reports a
`reportMissingImports` warning for its dynamically added Stage 5 test-module
path, which resolves in the executed tests. No complete archived experiment
replay, target timing, hardware measurements, or selected-command-assertion
fixture is claimed.

Before any integration, resolve at least:

1. Stage 3 boundary policy and validity of the physical actuator model.
2. Stage 4 binary32 scaling conservatism, including its known narrowing and
   near-tie discrepancies.
3. Stage 5 large-unwrapped-phase representation and accuracy.
4. Governor precision, guard policy, feasibility conservatism, error/fault
   handling, complete-sequence behavior, real-time and stack budgets.
5. PLL-invalid/unavailable state evolution and mode/reset sequencing.
6. PI regulator contract, state and interface, plus physical origin, sensing,
   independent limits, homing and fault behavior.

Recommended Stage 7, only after separate authorization: audit the current
amplitude regulator and, if its reference contract is unambiguous, implement
and validate it as a disconnected numerical module. Do not integrate or
operate physical hardware on the basis of this report.
