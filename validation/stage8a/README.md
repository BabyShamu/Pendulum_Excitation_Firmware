# Stage 8A: disconnected numerical and lifecycle review

**Review only; not approval for integration or physical operation.** No active
controller, motor command, model, dictionary, parameter, coefficient table, or
previous implementation was changed. No hardware was accessed. The companion
tests extract chart copies and exercise individual components offline; they
do not implement a coupled controller.

## Baseline and authority

Firmware: `master`, `4410439217ed06fbeacb317b12dc42686c7f1046`.
The adjacent Thesis checkout: `main`,
`b32a203cc031e2f2f481b6fc8347ed69e662921d`. Both had extensive pre-existing
uncommitted changes; the Thesis status contained 446 entries. The firmware
tree included existing untracked Stage 1–7 libraries, validation, captures
and passive diagnostics. Stage 8A adds only this directory. The checked-out
model and dictionary, not the clean commits alone, are the reference.

The active
[model](../../../../Thesis/04_Simscape/Models/Pendulum_Release_Mechanism_Simscape_Model.slx)
and [dictionary](../../../../Thesis/04_Simscape/Parameters/Pendulum_Parameters.sldd)
match Stage 7 SHA-256 values `060349828f935c95bc702c256f024844337c8ec2aae47c86fc35c6d922dde0ce`
and `2a7902021ffcb524c17d8c8565b5346a383aa5941341e02b125a63d1247eb9c6`.
The decoded PLL chart `simulink/stateflow/chart_152.xml` hashes to
`ca74c8448ed08e77e1f0cbbf3be4a9b02ba9f89f4eb0b999785646c391b44666`.
The review uses the active nested charts and parent-system wiring rather
than earlier exploratory versions. See the [PLL completion report](../adaptive_pll/STAGE1_COMPLETION.md)
and the [Stage 7 architecture and decision log](../amplitude_regulator/README.md).

## Reference architecture and interfaces

The diagram shows mathematical dependencies, **not** authorized firmware
execution. Compensation and scaling are one Simscape chart, split into two
C libraries. Low-amplitude protection is a separate eighth C component, not
part of the seven main stages:

```text
sampled angle -> PLL -> (amplitude, phase, frequency, valid, acquisition elapsed)
                         |             |
                         v             +----------------------------+
                 coefficient scheduler                              |
                         | signed, absolute mm                       |
                         v                                          |
               actuator compensation -> complex U [m]               |
                         |                                          |
               constraint scaling -> kappa [1]                      |
                         |                                          |
PLL amplitude, valid -> amplitude regulator -> rho [1]              |
                         |                                          |
                    kappa * rho                                     |
                         +----------> waveform <---------------------+
                                         | raw [m]
                                         v
                                predictive governor
                                         | numerical cmd [mm]
                                         v
                         Simscape plant; angle feeds PLL separately

sampled instantaneous angle -> independent low-amplitude protection -> stop
                                                      OR separate stop-angle
```

Wiring is in model members `simulink/systems/system_1172.xml`,
`system_1525.xml`, and `system_296.xml`; `system_1151.xml` sets the PLL
subsystem and its angle zero-order hold to `Controller_Ts`. The regulator receives neither
`kappa` nor governor feasibility nor physical-actuator feedback; the
governor has its own predictive state. The stop-angle criterion and the
low-amplitude stop are not regulator targets or scheduler operating limits.
The model's plant closes the loop; this review does not replay that loop.

All reviewed chart input, output and parameter metadata declare **Inherit:
Same as Simulink**. The MATLAB comparisons passed binary64 inputs and evaluate
ordinary MATLAB double arithmetic; metadata alone does **not** establish the
compiled model's actual resolved signal types. The model was not compiled for
type propagation during this stage. Validity, mode and stop/fallback flags
must remain semantically boolean/integer as appropriate.

| Component, authority and C interface | Inputs -> outputs; units/configuration | State, scheduling and validity |
|---|---|---|
| PLL, `chart_152.xml`, script lines 2–3, 32–68, 71–188; [C header](../../lib/adaptive_pll/src/adaptive_pll.h) | Sampled angle `theta` [rad], `Controller_Ts` [s] -> unwrapped `phi` [rad], `Omega` [rad/s], valid, fundamental amplitude `A` [rad], elapsed since acquisition [s]. No LP mode input. | Persistent crossing history, lock, peak, phase, frequency, amplitude, sample count and acquisition time; initialized on first call. Before acquisition outputs are zero and valid false. Chart sets `locked=true` on acquisition and contains no explicit unlock path; sensor fault/reset semantics are not defined there. Candidate `adaptive_pll_reset`/adapter reset and reacquire on rejected samples; this is additional policy. |
| Scheduler, `chart_40.xml`; [C header](../../lib/fourier_scheduler/src/fourier_scheduler.h) | `A` [rad], stroke `Z` [mm], mode 3/5 -> signed **absolute** `[c1,c3,c5,c7,c9]` [mm] and clamp indicator. LP3 supplies zeros for `c7,c9`. Grid clamp concerns fundamental amplitude, not a stop threshold. | Stateless; chart gates invalid inputs to zero. C exposes availability/status and clamp separately; a clamp is not an error. [Contract and provenance](../fourier_scheduler/README.md). |
| Compensation, first part of `chart_83.xml`; [C header](../../lib/actuator_compensation/src/actuator_compensation.h) | `C` [mm], `Omega` [rad/s], validity, `Z` [mm], mode 3/5, `tauA,tauR` [s] -> complex `U[1,3,5,7,9]` [m]. Computes `c=C/1000`, `om=2*Omega*n`, `U=c*(1+i*om*tauA)^2*(1+i*om*tauR)`. | Stateless. Reference gates invalid PLL/frequency, mode and stroke to zero; extra C availability, finite and parameter checks return statuses. [Contract](../actuator_compensation/README.md). |
| Scaling, remaining `chart_83.xml`; [C header](../../lib/excitation_scaling/src/excitation_scaling.h) | `C` [mm], same `U` [m], `Omega` [rad/s], validity, mode, `Z` [mm], pulley radius [mm], motor speed [rad/s], motor acceleration [rad/s²], `tauA,tauR` [s], margin -> `kappa` [1]. C also exposes bounds and limits as diagnostics, not chart outputs. | Stateless. `U`, `C`, frequency, mode and parameters must refer to the same observation. Chart gates to zero; accepted zero coefficients yield gain one. C status and availability policies are additional. See [Stage 4](../excitation_scaling/README.md). |
| Regulator, `chart_164.xml` lines 1–7, 32–130; [C header](../../lib/amplitude_regulator/src/amplitude_regulator.h) | `A` [rad], enable, target [deg], `Kp` [1/rad], `Ki` [1/(rad s)], rate [1/s], `Ts` [s], valid -> error [rad], requested and applied `rho` [1]. `kappa*rho` is the waveform gain. | `I` and `previousRho` start zero. Disabled -> state `(0,1)` and outputs `(0,1,1)` before parameter checks. Enabled-invalid -> state/output zero after parameter checks. Target changes alone do not reset state. Reference assertions and C atomic error/status behavior differ. [Exact sequencing](../amplitude_regulator/README.md). |
| Waveform, `chart_101.xml` lines 2–23, 26–91; [C header](../../lib/fourier_command/src/fourier_command.h) | `A,phi` [rad], `Omega` [rad/s], valid, acquisition elapsed [s], `U` [m], `kappa*rho` [1], stroke [mm], mode 3/5, ramp time [s] -> raw [m], ramp [1]. `raw=-gain*ramp*imag(sum(U.*exp(2i*phi*n)))`, `n=[1,3,5,7,9]`. No extra stroke normalization. | Stateless. PLL invalid and other chart gates produce zero raw and ramp, not an unavailable flag. C has additional availability/status checks. The chart accepts unwrapped phase and does not wrap it. [Contract](../fourier_command/README.md). |
| Governor, `chart_118.xml` lines 1–13, 47–142 and 187–445; [C header](../../lib/predictive_governor/src/predictive_governor.h) | Raw [m], stroke/radius [mm], mode, speed [rad/s], acceleration [rad/s²], `tauA,tauR,Ts,ramp` [s], margin [1] -> numerical command [mm], lambda [1], predicted peak stroke [mm], speed [rad/s], acceleration [m/s²], fallback boolean. | Persistent `[z,v,r]` [m,m/s,m] and previous command [m] start zero; mode 0 resets. Checks fallback and selected feasibility, then advances model by `Ts`. Reference asserts on failures. C adds raw availability, nonfinite checks, explicit statuses and atomic freeze on errors. [Exact equations and guards](../predictive_governor/README.md). |
| Protection, `chart_140.xml`; [C header](../../lib/low_amplitude_protection/src/low_amplitude_protection.h) | Sampled **instantaneous angle** [rad], enable, threshold [rad], `Ts` [s], confirmation [s] -> latched stop, low dwell [s]. Independent of PLL validity. | Counter and latch start zero/false. Disable/reinitialize clears both. While unlatched, nonfinite/outside angle resets counter; once latched it stays set until disabled/reset. Parameter assertions precede angle handling. [Contract](../amplitude_regulator/README.md). |

`Controller_Ts=0.005 s` is the reference discrete chart sample time; the
protection input is also zero-order-held. The C modules do not schedule
themselves, coordinate atomic snapshots, or guarantee a common execution
period. Chart state initializations occur on first invocation; C state is
caller-owned and must be explicitly initialized. No reference-wide start,
stop, fault or recovery state machine was established.

Reference nominal settings include mode 5, stroke 7.5 mm, radius
6.366197723675814 mm, motor limit 20 rad/s, acceleration limit
314.15926535897927 rad/s², `tauA=0.02 s`, `tauR=0.0001 s`, margin 0.98,
ramp 1 s, regulator disabled, target 40 degrees, `Ki=0`, low threshold 3
degrees, and confirmation 1 s. These are simulation settings, **not**
established physical limits. Modes 3/5 and other archived settings do not
establish physical validity throughout their mathematical domain.

### Conversions and status propagation

These are required conversions for a *possible* offline composition of the
current candidates, not an implemented integration:

1. The default binary32 PLL's `A`, `Omega`, `phi` and elapsed may be widened
   exactly to binary64 where required, but widening cannot recover precision
   already lost by sampling or PLL arithmetic. Carry validity and freshness
   separately; the chart itself has no firmware stale-data status.
2. The binary64 scheduler produces absolute mm coefficients. Check its
   status; preserve `AMPLITUDE_CLAMPED` as usable but distinguishable. Check
   representability before narrowing to the binary32 compensator/scaler;
   never treat a rejected status as successful zero coefficients.
3. Compensation alone converts mm to complex m. Scaling and waveform retain
   that order and unit; do not multiply coefficients by stroke again.
   The scaler's binary32 `kappa` can be widened to binary64 for the
   regulator output `rho`; if multiplied in binary64, the resulting gain
   must be narrowed for the existing binary32 waveform. The location and
   arithmetic of this product remain an integration decision.
4. Binary32 waveform raw metres can be widened exactly to the binary64
   governor; its value has already been rounded. The governor reports mm,
   not metres. Its `raw_available` and non-OK statuses are candidate
   policies and cannot silently be equated to reference zero.
5. Protection's binary64 angle, threshold, `Ts` and confirmation must each
   have known provenance and precision. Widening a sampled binary32 value
   does not reverse threshold or timing quantization. Stop/latch must remain
   separate from PLL validity and from the target.

There is no established global policy for unavailable/stale values, mode
changes, reference assertions, saturation, precision conversion, or hardware
fault propagation. Implementing one requires an explicit decision.

## Numerical representations and observed errors

The values below are previous stage observations on finite fixtures, not
global bounds. Memory figures are disconnected Cortex-M4 soft-float object
figures from the prior stage reports; they exclude linked libraries, stack
call chains and the rest of firmware. No new target timing was measured.

| Component | Candidate / other precision tested | Comparison and decisions | Representative ARM storage |
|---|---|---|---|
| PLL | Binary32 default; binary64 replay also tested. | Across ten archived cases, single-vs-double validity mismatches 0; worst wrapped-phase RMSE `0.000419861 deg`, maximum `0.002205725 deg`; max frequency difference `5.482714e-5 rad/s`, amplitude `0.000293434 deg`. Acquisition matched on those data. Not a long-duration, fault, or absolute-sensor-accuracy guarantee. | Caller-owned state depends on chosen precision; no common linked-build budget or Stage 8A ARM size claimed. |
| Scheduler | Binary64; no qualified binary32 table implementation. | 1,920 MATLAB `interp2` fixture comparisons, observed max `0 mm`, branch/clamp cases tested. No state. | 892 B code, 16,184 B binary64 table/grid; zero-copy/stack and linked runtime budget still required. |
| Compensation | Binary32; original-input and float-input MATLAB doubles. | 10,192 cases; max/RMS complex error `2.1811e-9/2.4169e-10 m`; input-narrowing can change gates. Not physically identified. | 640 B code, 20 B read-only, state 0, static function stack 104 B. |
| Scaling | Binary32; original-input and float-input MATLAB doubles. | 10,204 chart cases: gain max/RMS `3.2495e-7/5.3394e-8`; three pre-narrowing gates, one near-tie decision, and near-zero-limit `0.12576%` relative gain error. Positive errors exist; not proven conservative. | 1,712 B code, 20 B read-only, state 0, function stack 240 B; 1,290 trig evaluations/call. |
| Waveform | Binary32; original-input and float-input MATLAB doubles. | 12,300 cases; for `abs(phi)<=100 rad`, raw max/RMS `2.7064e-8/3.7391e-9 m` against widened-binary32-input chart; archived phase `4.72156..83.34043 rad`. Large phase behavior below. | 872 B code, state 0, function stack 48 B. |
| Governor | Binary64 default candidate; experimental binary32 build also tested. | 2,440 binary64 chart cases: command max/RMS `5.1514e-14/8.2959e-15 mm`, zero status/branch/fallback mismatches. Binary32 has first failures, cascades and branch differences below; not qualified. | Binary64/binary32: code 6,236/4,386 B, read-only 24/12 B, state 32/16 B, `step` stack 336/176 B; helper call chains excluded. |
| Regulator | Binary64; narrowed inputs evaluated by binary64, **not** binary32 arithmetic. | 21,402 chart samples, output max/RMS 0, state max 0, branch mismatches 0. Narrowed-input `rho` max/RMS difference `1.210702e-7/6.032899e-8`; no tested requested-saturation changes. | Code 1,314 B, state 16 B, step stack 112 B. |
| Protection | Binary64; narrowed inputs evaluated by binary64, **not** binary32 arithmetic. | 2,250 chart samples, max dwell difference 0, no stop/state mismatch. Narrowing inputs changes 599 stop rows, mostly cascading. Not a binary32 implementation qualification. | Code 712 B, state 16 B, step stack 96 B. |

The binary64 regulator/protection input and output structures take
56/24 B and 40/16 B respectively; both use 0 static read-only/data/bss
in their standalone objects. Governor binary64 input/output structures are
88/48 B, versus 48/24 B binary32. These quantities cannot simply be summed
into a total runtime/stack estimate. Stage reports contain complete
configuration and per-function figures.

### Boundary discrepancy roots

* **Stage 3:** a valid double-domain gate may differ after narrowing, e.g.
  `2-1e-8 rad/s -> 2.0f` and `30+1e-7 mm -> 30.0f`; the binary64 reference
  rejects these inputs while a float-only gate accepts them. The modeled
  actuator response was identified from a simulated converter, not the
  physical actuator.
* **Stage 4:** the three original-domain gate discrepancies are
  `2-1e-8`, `12+1e-7 rad/s`, and `30+1e-7 mm`. A synthetic gain-one
  transition has one near-tie minimum-selection difference. Near minimum
  stroke, subtracting `1e-9 m` nearly cancels the stroke: chart command
  limit `1.1116208e-16 m` versus C `1.1102230e-16 m`; gain
  `1.0390472e-13` versus `1.0377405e-13`, relative error `-0.12576%`.
  This tiny-denominator case is excluded by the main relative-error cutoff.
  Elsewhere a positive gain error was observed, so neither the signs nor
  finite tests establish conservative binary32 enforcement. The separate
  13,440 archived scale comparisons had maximum/RMS gain differences
  `3.3332e-7/7.0434e-8`; they are archived numerical evidence, not proof.
* **Stage 5:** original unwrapped phase `10000000.123456 rad` narrows to
  `10000000.0f`; the raw discrepancy against the original-input chart was
  `6.82794e-4 m` (versus `3.0670e-7 m` against the widened-float-input
  chart for the exploratory large-phase cases). This separates phase input
  loss from subsequent float arithmetic; PLL float accumulation may add its
  own loss. No undocumented wrap or precision change was made.
* **Stage 6:** experimental binary32 first hits an unexpected fallback
  assertion at samples 344, 334, 344, 334 of four independent sequences.
  Candidate error handling freezes its state; the 1,048 total status
  mismatches include the later cascade and are **not** independent initial
  failures. Same-state double probes succeeded for the first sequence and
  asserted in the other three, implicating both accumulated state and
  immediate arithmetic. Three separate near-acceleration-boundary decisions
  chose full lambda where the widened-input chart chose
  `0.999999925494194`; near-zero lambda relative error reached about 1,659.
  On 1,388 jointly successful samples binary32 command max/RMS was
  `2.9461e-5/9.6697e-7 mm`. The binary64 candidate is reference-consistent
  on its fixture, not a proof of conservative rounding.
* **Stage 7:** the 599 protection stop differences are per-row counts
  `1,149,1,1,447` from five sequences after narrowing inputs and widening
  to binary64. For example `float(0.005)=0.004999999888241291`, so
  `ceil(1/float(0.005))=201`, versus `ceil(1/0.005)=200`; with the chart's
  additional one sample, the latch is delayed one sample. Near-threshold
  narrowing can also erase a crossing and cause an earlier latched stop.
  Sequence 5 first differs at sample 4 and remains different for 447 rows.
  These are not 599 independent events and do not test float arithmetic.

## Target units and isolated reference tests

The authoritative current parameter is **`Target_Amplitude_deg`**, default
40, a tunable Stateflow parameter converted by `deg2rad` at each chart call.
It is the regulator setpoint, not a protective limit or an experiment success
threshold. The historical
[validator](../../../../Thesis/03_MATLAB/Validation/Validate_Amplitude_Regulation.m)
lines 13–16 and 36–50 overrides the *separate* `Target_Amplitude_rad`; both
dictionary defaults represent 40 degrees. Changing only that old override
does not update the current chart's degree parameter. Historical P/PI
archives used 40 degrees, and the historical model version was not
independently reconstructed. Its archived regulator input was reconstructed
from error and target, not independently logged PLL amplitude.

[Isolated test](reference_review.m) calls two independent, hash-verified
chart copies over 600 samples at targets 40 -> 41 -> 25 degrees, using
`Ki=0.25` for this synthetic PI test (not the dictionary's default `Ki=0`).
The second receives `rad2deg(deg2rad(target))`: the current chart still
receives **degrees**, not a raw radians argument. Ten representative unit
round trips have maximum input difference `1.7763568394002505e-15 deg`;
for the 600 tested samples all three outputs and both internal states agreed
exactly, with zero saturation-branch mismatches. C replay of all 3,000
output/state values likewise had maximum and RMS error 0 and zero saturation
or integral-update mismatches on this host.

At the 40 -> 41 change, the continuing chart had requested/rho/integral
`0.13741304045987027 / 0.075724557177553581 / 0.004079707126536743`;
a newly initialized instance at the same target had
`0.13333333333333353 / 0.005 / 0`. This is evidence of chart-level state
retention, not of live Simulink tuning delivery. No new target range or
Workbench tuning has been approved.

### PLL-invalid and protection lifecycle probes

The probes use individual chart copies with independent persistent state;
values are synthetic, not a combined controller replay:

* The reference PLL returns zero and invalid until lock, then has no explicit
  unlock/input-validity path. The separate firmware adapter instead rejects
  invalid, missing, stale and timing-discontinuous samples and resets/reacquires
  the estimator. What should happen to *other* states is not specified by
  that adapter.
* For the regulator, enabled-invalid clears state; disabled bypass sets
  previous rho to one. With identical subsequent valid inputs and a 1/s
  rate limit, the chart and C recover at `rho=0.005` versus `rho=1`
  respectively. These are different documented chart paths, not a policy
  selection.
* In the separate protection chart, 50 qualifying samples produce `0.245 s`
  dwell. A nonfinite angle clears this unlatched dwell to zero; after 201
  new qualifying samples the latch remains asserted even if the next angle
  is nonfinite. The C candidate matched this probe. A nonfinite sensor input
  is therefore not itself guaranteed to trip this reference protection.
* The reference waveform with invalid PLL returns raw `0 m`, ramp 0. A
  governor initialized identically then receives one `0.0004 m` sample.
  In one **separate** trajectory, the reference governor steps on zero for
  ten samples; in the other it is not called, representing the C
  `raw_available=false` freeze policy. After an identical `0.0002 m` recovery
  input, both output numerical `0.2 mm` here, but predicted peak speed is
  `0.5238980` versus `0.6477881 rad/s`, and state velocity is
  `0.00138742` versus `0.00411707 m/s`. The C binary64 candidate reproduces
  each trajectory's chart values within `1e-12` and returns unavailable
  status 8 without state change during the freeze. This demonstrates a real
  lifecycle divergence, not which behavior is safe. A later constraint
  decision could differ; it is not asserted from this single probe.

The original chart has no availability flag and makes no general prediction
for malformed or nonfinite inputs. Distinguish reference assertions, C
non-OK status with unchanged state, deliberate mode-0 reset, and no-call
freeze. An actual production fault policy and recovery sequence remain open.

### Reproduction and limits

```powershell
python validation\stage8a\run_reference_review.py
python -m unittest discover -s validation\stage8a -p 'test_*.py' -v
```

The wrapper verifies the four authoritative chart hashes, uses temporary
copies and a temporary MATLAB preferences directory, and does not open/save
the model. The regulator instrumentation exposes internal states and checks
all original outputs against an unmodified chart copy. Governor
instrumentation only exposes state; Stage 6's full fixture independently
compares instrumented and original chart outputs. The two generated
Stage 8A fixtures, [metrics](reference_metrics.json) and
[600-sample sequence](target_sequence.csv), were byte-identical across
consecutive runs. MATLAB R2026b and existing native GCC were used; no
packages were installed. C tests exercise three separate probes and pass
`1e-12` provisional absolute comparison gates; these are not physical
acceptance tolerances. Pylance found no syntax errors in the new Python files.

## Regression and preservation

This stage actually ran:

| Test | Result |
|---|---|
| PLL reference harness; Stage 1C tests | 10 + 3 passed |
| PLL Stage 1E.1 | Ten datasets, interface checks and 108 recorded hashes passed |
| PLL Stage 1E.2 | Interface and passive stationary replay passed |
| Scheduler / compensation / scaling / waveform / governor / regulator+protection | 6 / 7 / 7 / 6 / 6 / 6 passed |
| New Stage 8A isolated tests | 3 passed; reference fixtures repeatable |
| Existing `desktop/tests/test_firmware*.py` | 118 passed, 16 subtests; one third-party AnyIO pytest deprecation warning |

All **376** recorded Stage 4 baseline hashes matched. A separate snapshot of
580 pre-existing firmware source, library, validation, capture, diagnostic
and desktop source/test files also matched at the recheck. An additional 24
explicitly recorded Stage 5–7 source/fixture, model, dictionary and archived
P/PI trace hash checks matched; sets overlap. The Stage 1E.1 run separately
verified 108 hashes. These checks cover named files, not every untracked
file in both repositories. The original Stage 4 manifest and the Stage 8A
snapshot are session artifacts; old saved datasets and tables were not
regenerated. The prior 376-file snapshot includes archived artifacts and
passive captures; the actual current model/dictionary hashes are above.

No full Workbench suite, full firmware build, target execution-time/stack
measurement, fresh full model simulation, in-running target tuning, or
physical experiment was performed. Prior passive-diagnostic tests use fake
serial and a previous Workbench regression used a mocked dialog; the firmware
contract suite is not proof of actual device interaction. Earlier validation
fixtures and provisional tolerances remain as documented; existing synthetic
and archived rows are not independent physical acceptance tests.

## Classified engineering decisions

| Issue | Classification | Evidence / decision required |
|---|---|---|
| Degree vs historical radian target | **Resolved and verified** as a chart/source discrepancy | Current chart uses degrees; old script overrides a different radian variable. Unit round trips and target-change chart behavior verified above. Historical model identity and live parameter delivery remain unverified. |
| Scheduler binary64, regulator/protection binary64, governor binary64 | **Reference-consistent disconnected candidate** | Agreement holds for stated host fixtures; neither embedded precision nor physical conservatism is generally proven. |
| Stage 3 boundary policy | **Requires an engineering decision** | Choose original-domain validation versus narrowed-domain behavior and characterize all transition points without silently changing reference gates. |
| Stage 3 actuator model | **Requires separate physical validation** | Simulated converter identification is not hardware characterization. Validate dynamics, backlash, origin, operating range and model uncertainty separately. |
| Stage 4 scaling conservatism | **Requires an engineering decision**; pre-integration blocker | Choose and demonstrate a conservative numerical method and margin treatment against the original-domain reference; binary64 alone or these finite tests are not proof. Retain all three gate and near-tie discrepancies. |
| Stage 5 phase lifetime | **Requires an engineering decision** | Choose storage, conversion and any phase-reduction policy; test full expected durations and phase continuity without silently changing PLL equations. |
| Stage 6 binary32 and governor feasibility | **Requires an engineering decision** | Binary32 is unqualified; agree precision, status recovery and independently justified conservative bounds. Binary64 agreement is not a physical guarantee. |
| PLL invalidity, mode transitions and state evolution | **Requires an engineering decision** | Choose whether to advance reference zero, freeze, reset, or use another explicitly specified transition; assess regulator, governor, protection, reacquisition and fault handling jointly. Alternatives are not equivalent or safety-approved. |
| Stage 7 input precision and sensor faults | **Requires an engineering decision** | Set precise sample-time/angle representation, confirmation timing, separate invalid-sensor stop behavior, and latch ownership; 599 rows are input-narrowing effects. |
| Target delivery and retuning | **Requires an engineering decision** | Decide permitted target domain, parameter delivery, state retention/reset, and any bumpless transfer. Chart-level tunability is not evidence that a running model or Workbench performs it. |
| Timing, numerical conversions and resource allocation | **Requires an engineering decision** | Define synchronized snapshots, conversion order, error/status propagation and consistent mode/configuration; measure linked worst-case timing, stack and memory on the target under load. |
| Sensor, calibration, intersample limits, homing and independent shutdown | **Requires separate physical validation** | Numerical agreement, passive limited-range measurements and model limits do not establish safe hardware operation. |

## Proposed Stage 8B, subject to approval

Only after explicit approval and resolution or explicit experimental isolation
of the above choices: build an **offline, non-actuating** multi-module replay
against archived Simscape signals, with fully specified sample ordering,
units, typed conversions, configuration IDs, independent states and status
propagation. Include complete sequences, startup/acquisition, target changes,
invalidity/reacquisition, mode and reset transitions, mixed-precision boundary
cases and long unwrapped-phase scenarios. Compare each intermediate signal,
internal state and branch, recording initial mismatches separately from
cascades and retaining Stage 4 discrepancy reports. Use reference datasets
without overwriting them; document missing independent signals and avoid
reconstructing absent ones as ground truth. Report reference agreement and
unknown conservatism separately.

This proposed offline replay does not authorize an active execution path,
parameter tuning, firmware upload, physical motion, or any claim of operating
readiness. Safety architecture and physical validation require separate review.
