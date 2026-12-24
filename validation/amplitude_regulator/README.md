# Stage 7: disconnected amplitude regulation and low-amplitude protection

These are numerical candidates only. No output is connected to firmware,
motor commands or an experiment, and no physical readiness or constraint
compliance is implied. The reference protection's stop output is **not** a
functional hardware safety system in this implementation.

## Baseline and reference authority

Firmware `master` is at `4410439217ed06fbeacb317b12dc42686c7f1046`;
Thesis `main` is at `b32a203cc031e2f2f481b6fc8347ed69e662921d`. Both had
pre-existing uncommitted changes; the Thesis checkout had 446 changed entries.
The six modified firmware passive-diagnostic files, captures and previous
standalone modules were retained. No model, dictionary or archived data was
edited. The current model and dictionary SHA-256 values are respectively
`060349828f935c95bc702c256f024844337c8ec2aae47c86fc35c6d922dde0ce`
and `2a7902021ffcb524c17d8c8565b5346a383aa5941341e02b125a63d1247eb9c6`.

The [Stage 1 completion report](../adaptive_pll/STAGE1_COMPLETION.md)
records passive-only experiments and PASS WITH LIMITATIONS; the current PLL
script hash was verified as
`ca74c8448ed08e77e1f0cbbf3be4a9b02ba9f89f4eb0b999785646c391b44666`.
The preceding mathematical candidates are the
[scheduler](../fourier_scheduler/README.md),
[actuator compensation](../actuator_compensation/README.md),
[scaling](../excitation_scaling/README.md),
[waveform](../fourier_command/README.md), and
[predictive governor](../predictive_governor/README.md).

Stage 6 reported six passing tests and ARM compilation; binary64 matched
2,440 reference samples without status or branch mismatches. Experimental
binary32 had four initial fallback failures leading to 1,048 cascading
status mismatches and three boundary-branch differences. Its PLL-invalid
state-evolution mismatch remains unresolved. The 376 recorded preservation
hashes matched. The governor's binary64 candidate is unchanged; Stage 7 does
not resolve Stage 3-6 limitations.

Both authoritative sources are MATLAB Function charts in the current
`Pendulum_Release_Mechanism_Simscape_Model.slx`. Their XML members and their
immediate subsystem wiring match committed model members:

| Component | Model archive member | Decoded script SHA-256 |
|---|---|---|
| Amplitude regulator | `simulink/stateflow/chart_164.xml` | `2d6758a0ccd4ba30ebcec5a3b4063bf928fbf4c2950be0e552808a80c9a2a395` |
| Low-amplitude protection | `simulink/stateflow/chart_140.xml` | `b938d1d745ca39e3924ec4753e24e06ba27d2227a5c2c64698263f4b690fc85c` |

The regulator is at
`07_Excitation_Controller/Excitation_Selection/Adaptive PLL Excitation/03_Practical_Controller/03_Amplitude_Regulation/05_Amplitude_Regulator`.
Protection is a separate global `Low-Amplitude Protection` block in
`system_296.xml`, not part of the regulator. Both charts specify discrete
`Controller_Ts`; the protection input is additionally zero-order-held at
that time. Source line numbers below refer to the decoded chart scripts.

The parent `system_1172.xml` and regulator subsystem `system_1525.xml` show
the PLL amplitude and validity entering the regulator and `rho` multiplying
constraint-scaling gain `kappa` before Fourier waveform generation. The
waveform's raw metres enter the predictive governor. The regulator does not
receive `kappa`, the governor's feasibility, or measured actuator feedback;
its anti-windup concerns its own saturation and rate limiter only.
Separately, `system_296.xml` sends sampled **instantaneous measured angle**
to low-amplitude protection. Its stop is ORed with the separate stop-angle
criterion to stop the Simscape experiment. This is not an estimator-amplitude
threshold, scheduler gate or regulator reset.

## Parameters and target provenance

Current dictionary defaults: `Target_Amplitude_deg=40` (plain double),
`Amplitude_Regulation_Enable=false`, `Amplitude_Regulator_Kp=1/deg2rad(15)`
(about `3.819718634` per rad), `Amplitude_Regulator_Ki=0` per rad-second,
`Amplitude_Regulator_Rate_Limit=1` per second, `Controller_Ts=0.005 s`,
`Low_Amplitude_Protection_Enable=true`,
`Low_Amplitude_Threshold_rad=deg2rad(3)`, and
`Low_Amplitude_Confirmation_s=1`. These are reference settings, not physical
operating limits. At chart level the target is valid when `deg2rad(target)`
is finite and positive; no validated upper target domain was established.
The archived P and PI trajectories use 40 degrees only.

The chart's `Target_Amplitude_deg` is Stateflow **parameter data**, marked
`Tunable=1`, not a signal input. Each chart invocation converts its current
parameter with `deg2rad`; no target-change-specific reset exists. This
defines chart-level behavior if a changed parameter is supplied. An actual
in-running Simulink parameter-tuning transition was not exercised; its runtime
delivery and timing must not be inferred from standalone tests. The C
candidate explicitly accepts degrees each step so a future caller can supply
the target, but no Workbench setting or live retuning policy is implemented.
The read-only Stateflow metadata inspection warned that the dictionary was
not on MATLAB's search path; it did not compile or run the model.

**Validation provenance discrepancy:** the checked-in
`03_MATLAB/Validation/Validate_Amplitude_Regulation.m` (SHA-256
`1743f46dd67cb16b629e77d2f69b4c513bebde81f7c33ecfb4c8f17a81e4f699`,
lines 13-16 and 36-50) overrides the separate dictionary parameter
`Target_Amplitude_rad`, whereas the current model uses
`Target_Amplitude_deg`. Both dictionary defaults represent 40 degrees, and
the archived P/PI runs specify 40 degrees, but changing only the old radians
override does not change the current chart's degree parameter. Do not treat
that script as validation of arbitrary target changes. The model version at
the time of the historical runs was not independently reconstructed.

## Exact regulator contract

Inputs: PLL fundamental amplitude `a` [rad], enable, target [deg], `Kp`
[1/rad], `Ki` [1/(rad s)], rate limit [1/s], `Ts` [s], and PLL validity.
Outputs: error [rad], requested factor and applied factor `rho`, both
dimensionless. State is integral contribution `I` and `previousRho`, both
initially zero.

Execution order from `chart_164.xml`:

1. If disabled, output `(error,requested,rho)=(0,1,1)` and set
   `(I,previousRho)=(0,1)` **before** validating parameters.
2. Convert target to radians. Assert finite positive target, nonnegative
   finite gains, and positive finite rate limit and sample time.
3. If PLL-invalid, amplitude nonfinite or amplitude negative, return zeros
   and reset `(I,previousRho)=(0,0)`. Parameter assertions precede this gate.
4. Compute `e=deg2rad(target)-a`; if `Ki==0`, set `I=0` first.
   Then `u=Kp*e+I`, `requested=min(1,max(0,u))`, and
   `rho=clamp(previousRho+clamp(requested-previousRho,-rate*Ts,rate*Ts),0,1)`.
5. If `Ki>0`, compute `dI=Ki*e*Ts`. Add it only if
   `(dI>0 && u<1 && requested<=rho+1e-12)` or
   `(dI<0 && u>0 && requested>=rho-1e-12)`; clamp `I` to `[0,1]`.
   Finally set `previousRho=rho`.

The output uses the **old** integral; the integral update is for the next
sample. The bypass sets previous rho to one, so subsequently enabling the
regulator has a different rate-limit starting point from invalid-PLL reset.
No target-change reset or governor feedback is present. `Ki=0` is the
dictionary default; the archived enabled PI case used `Ki=0.25`.

## Exact low-amplitude contract

Inputs are sampled instantaneous `theta_rad`, enable, positive finite
threshold [rad], positive finite `Ts` [s] and finite nonnegative confirmation
time [s]. Outputs are latched stop and `lowTime_s`. State is binary64
`lowSamples` and boolean `tripped`, initially zero/false.

When disabled, the chart returns zero/false and clears both states before
parameter validation. When enabled it validates parameters even if already
tripped, then calculates `required=ceil(confirmation/Ts)+1`. If latched, it
returns true and `max(0,(lowSamples-1)*Ts)` without testing angle. Otherwise
it increments the sample counter for finite `abs(theta)<=threshold`, and
resets it for an outside or nonfinite angle. It calculates the same dwell
expression, latches when `lowSamples>=required`, and outputs the latch.
At nominal `1 s / 0.005 s`, 201 consecutive inclusive threshold samples
represent one second from the first sample; zero confirmation trips on the
first qualifying sample. Only disabling or reinitializing clears the latch.

## C candidates and differences from the reference

The independent [regulator](../../lib/amplitude_regulator/src/amplitude_regulator.h)
and [protection](../../lib/low_amplitude_protection/src/low_amplitude_protection.h)
libraries use caller-owned binary64 state and no heap, timers, HAL, serial,
sensor or actuator interfaces. Both reject fast-math/finite-only builds.
`init` clears state and reports a null pointer as invalid; a step returns an
explicit status, clears output and leaves state unchanged on error. MATLAB
assertions terminate execution instead. C additionally reports numerical
failure on nonfinite intermediate results and nonfinite caller-supplied
state, a **candidate policy**, not a reference requirement; behavior for
extreme overflow outside the tested domain is therefore not claimed identical.
Reference invalid-estimate reset and nonfinite measured-angle behavior are
preserved for ordinary validated parameters.

## Offline comparison and numerical boundaries

[`run_matlab_reference.py`](run_matlab_reference.py) verifies both chart
hashes and the complete archived P/PI `Trace.mat` hashes before extracting
temporary chart copies. [`generate_matlab_reference.m`](generate_matlab_reference.m)
also exposes internal states through separately instrumented chart copies and
checks each instrumented chart's original outputs against an unmodified chart
copy. It writes decimal binary64 values with 17 significant digits so adjacent
threshold inputs survive serialization.

The P and PI archives have respectively 8,001 samples over 40 s and 12,001
over 60 s. Their recorded PLL amplitude was not separately logged; the
generator reconstructs valid-sample input amplitude from the logged error and
40-degree target. It checks all three current-chart outputs against the logs
and checks `rho*kappa` against logged effective gain. This is an interface
consistency replay, **not** an independent check of PLL estimation or
closed-loop tracking. It does not prove which historical model was executed.

The regulator fixture additionally contains complete 1,200-sample (5.995 s)
and 200-sample (0.995 s) synthetic sequences, including validity loss,
invalid amplitudes, bypass/re-enable, target change 40 -> 25 -> 40 degrees,
`Ki=0`, saturation and anti-windup/rate transitions. The five independent
450-sample (2.245 s each) protection sequences cover inclusive threshold,
adjacent binary64 values, invalid angle, latch, disabling, zero confirmation
and fractional confirmation. These are chart-level mathematical tests, not
physical experiments.

| Comparison | Samples | Maximum / RMS absolute error | Branch/state result |
|---|---:|---|---|
| Binary64 regulator vs actual chart, all three outputs | 21,402 | 0 / 0 on this host | 0 requested-saturation or integral-change mismatches; 11,076 matching integral changes |
| Binary64 regulator internal `I`, `previousRho` | 21,402 | maximum 0 | exact on these samples |
| Archived effective gain `rho*kappa` | 20,002 | maximum 0 | logged kappa; not a full pipeline replay |
| Binary64 protection outputs and states | 2,250 | maximum dwell error 0 | 0 stop/state mismatches |
| Reference parameter/bypass assertions | 13 isolated cases | status matches | 0 mismatches |

Relative errors are zero where reference outputs are nonzero and undefined at
zero. The provisional regression bounds are `1e-10` for regulator output,
state and gain and `1e-12 s` for protection dwell; these are not physical
requirements. Two complete generator runs produced byte-identical fixtures,
and the 1,200-step C regulator replay was repeatable. All tests are native
GCC `-O0 -fno-fast-math -ffp-contract=off`, not execution on STM32.

Input narrowing **alone** was characterized by narrowing each input to
binary32 and widening it again before the binary64 C calculation; this is
not a binary32 arithmetic implementation or a direct float-MATLAB comparison.
For regulator `rho`, the maximum difference from the original-input chart was
`1.2107023800167482e-7`, RMS `6.0328994108325709e-8`, with no requested
saturation-status changes in the tested samples.

Protection showed **599 differing stop-output rows**, many cascading after a
different latch decision: per sequence 1, 149, 1, 1, 447. With nominal
confirmation and narrowed `Ts`, the first reference stop at sample 201 is
delayed by one sample because `ceil(1/float(0.005))` changes; near-threshold
input narrowing can also erase a threshold crossing and cause an earlier
latched stop. In sequence 5, the first mismatch is sample 4 and persists
for 447 rows. These are input-representation discrepancies, not 599 independent
incidents. No binary32 candidate or conservative-stop guarantee is claimed.
The `1e-12` anti-windup tolerance is also far below float spacing around one;
its behavior requires separate evaluation before any lower-precision design.

Reproduce using the existing MATLAB installation and native compiler:

```powershell
python validation\amplitude_regulator\run_matlab_reference.py
python -m unittest discover -s validation\amplitude_regulator -p 'test_*.py' -v
```

`MATLAB_EXE` and `CC` may select existing executables. The wrapper requires
the adjacent Thesis checkout and the two archived MAT files with hashes:
P `ec3008bcc412d78228480562d5d0df179634bd6a98b0c30a45796e26d721cd37`;
PI `e9727100355ce7d5d17c028986a6ddb9323590b29fef20879d2a88be4c4440c9`.
Generated fixture hashes:

```text
matlab_reference.csv              0aded4e2498006dfc8e5ab90a8dd2b3b65987cbdb28526ef7903a01de8e29f04
protection_reference.csv          7c61f5f3f31d8727f0af2757bacfda3982f99435b7b7c6d4e302e76ef51f7c1a
invalid_regulator_reference.csv   803462a1fe48457bed5d6988fc5dfc723c92907773acfbb31cc56b0a897fe204
invalid_protection_reference.csv  7e1ba10965924940f8dc7b53dafa18f1b41b80f3f798c69bfc50bedd688e382e
```

Candidate source SHA-256 values:

```text
amplitude_regulator.c          5d807fe4bbbc17ca5d4c29792759f4e7afe3b170dea365bdaa328679a83f789c
amplitude_regulator.h          7d0fc780cef1d9199d8a9ef114189cece7dcbb24190bda77812cd26bb6591a3a
low_amplitude_protection.c     5bd770f08e213fdd8f0ef6918cfc30d6c8130bbb40be0e8dcd67810ba84669dc
low_amplitude_protection.h     be3053d588951313e86e4bb375cee17d1e47b1739949f86bbdfea746d19cfa43
run_matlab_reference.py        b41ca2cc24e023c4ef5ae345cb4e8bcb45a67adce133a2c171c4ffa18a4c0320
generate_matlab_reference.m    8635f9709ece9b039cc03ecc6fcfc50291a7cb700389ad5d049e8c12ad486ca7
test_amplitude_regulator.py    690d605a246936f8c7eff0255f8379983dc78020f31428d15f78b47f7229c940
```

## ARM compile and regression

Cached xPack `arm-none-eabi-gcc` 12.3.1 compiled both modules without warnings:

```text
-std=c11 -Os -mcpu=cortex-m4 -mthumb -mfloat-abi=soft
-ffunction-sections -fdata-sections -fstack-usage -Wall -Wextra -Werror -pedantic
```

| Measurement | Regulator | Protection |
|---|---:|---:|
| `.text.*` total | 1,314 B | 712 B |
| static `.rodata`, `.data`, `.bss` | 0 / 0 / 0 B | 0 / 0 / 0 B |
| caller state / input / output | 16 / 56 / 24 B | 16 / 40 / 16 B |
| step per-function static stack | 112 B | 96 B |

Regulator dependencies are `fmin`, `fmax`, `memset`, and ARM `__aeabi_d*`;
protection uses `ceil`, `fmax`, `memset`, and ARM `__aeabi_d*`. Linked
libraries, worst-case call-chain stack, dynamic execution time and physical
hardware have not been measured. Neither candidate dynamically allocates.

Stage 7: six tests passed. Regressions: PLL reference 10, Stage 1E.1 all ten
datasets with 108 hashes and interface tests, Stage 1E.2 interface/stationary
replay, scheduler 6, compensation 7, scaling 7, waveform 6, governor 6, and
firmware contracts 118 passed (plus 16 subtests; one pytest deprecation
warning). Passive diagnostic replay does not actuate hardware. A full
Workbench suite and full firmware build were not run; a previous Workbench
regression used a mocked dialog.

All 376 recorded preservation hashes and 13 separately recorded Stage 5/6
files matched at the final check. The model, dictionary and scheduler table
hashes also matched; the two archived P/PI hashes are checked by the generator.
Both new Python files passed Pylance syntax checks, with no reported
diagnostics.

## Stage 8 decision log

| Issue and source | Evidence | Required before integration |
|---|---|---|
| Stage 3 boundary policy | [Compensation report](../actuator_compensation/README.md) records input-narrowing boundaries | Decide domain checking and precision; independently test branch boundaries. |
| Stage 3 physical model | Actuator dynamics were identified from a simulated converter, not the physical mechanism | Measure and validate actual dynamics and operating envelope. |
| Stage 4 conservatism | [Scaling report](../excitation_scaling/README.md): three narrowing gates, a near tie, 0.126% near-minimum-stroke error | Establish and verify a conservative numerical policy. |
| Stage 5 phase | Large unwrapped binary32 phases have substantial waveform error | Choose representation/wrapping policy and validate long-duration evolution. |
| Stage 6 float governor | Four initial fallback failures and three branch differences | Retain binary64 candidate; investigate conservative computation and recovery. |
| PLL-invalid lifecycle | Chart waveform emits zero while governor evolves; Stage 6 unavailable policy freezes | Define and test whole-controller state/reset behavior without silently changing PLL. |
| Stage 7 low-amplitude precision | Narrowing changed 599 output rows, including earlier latch and a one-sample delay | Specify input units/precision, confirmation timing and independent shutdown semantics. |
| Stage 7 invalid angle | An invalid angle resets the unlatched low-amplitude counter instead of tripping | Define independent sensor-fault detection and stop behavior. |
| Stage 7 target provenance | Current degree parameter differs from historical script's radian override; live updates untested | Validate actual parameter delivery, allowed target domain, and target-change lifecycle. |
| Stage 7 numeric policy | C explicitly returns errors on invalid state/overflow; reference asserts or has other behavior | Agree firmware fault/reset propagation and characterize exceptional inputs. |
| Combined execution | Individual compile-only sizes; no joint target worst-case timing/stack | Measure and budget total worst-case execution with interrupts and telemetry. |
| Physical constraint compliance | Numerical chart agreement and sampled simulations only | Independently validate sensing, limits, homing, fault isolation, actuator and intersample safety. |

Recommended next stage, subject to separate approval: resolve these lifecycle,
numeric and target-provenance decisions and perform an **offline composed
replay** with explicit status propagation. Do not connect outputs to motion or
operate hardware merely because standalone modules agree numerically.
