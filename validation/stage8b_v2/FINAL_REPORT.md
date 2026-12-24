# Stage 8B disconnected validation report

## Status and scope

This is a numerical research checkpoint, **not completed physical or
embedded validation**. Significant lifecycle, nonzero-integral, discrete
execution and conservatism questions remain. Do not start Stage 8C or use
these outputs to operate an actuator on this evidence alone. The reference
is a MATLAB computational chart replay driven by recorded or synthetic
inputs, not a closed-loop Simscape plant simulation.

The firmware baseline is `master` at
`4410439217ed06fbeacb317b12dc42686c7f1046`; the Thesis baseline is `main`
at `b32a203cc031e2f2f481b6fc8347ed69e662921d`. Both had pre-existing dirty
changes. The prior [checkpoint report](RESUME_REPORT.md) and
[timing audit](README.md) document the reference and earlier observations.
The [final manifest](final_manifest.json) records current Git status,
reference hashes, result hashes, test counts and preservation verification.

## Six independent conclusions

1. **Mathematical reference agreement:** the binary64 integrated candidate
   agrees closely with the composed MATLAB chart reference for the tested
   trajectories. This is finite test evidence, not proof for all inputs.
2. **Mixed precision:** agreement is trajectory- and duration-dependent.
   The archived governed-output error is about 0.0014 mm, but a ten-minute
   synthetic sequence reaches 0.1024 mm against the binary64 candidate.
   No application acceptance threshold has been approved.
3. **Discrete execution:** the current-sample PLL input is directly verified
   in compiled copied models. The replay's sequential dependencies and
   chart-owned state match the tested computational composition; a complete
   compiled execution-order proof for every relevant configuration is
   **not established**.
4. **Numerical conservatism:** **not established**. Positive scaling-bound
   residuals are observed in both original and narrowed input domains.
   Governor comparisons and predicted-peak checks do not prove global
   conservative enforcement.
5. **Embedded timing:** **not assessed**. Host execution and host state
   sizes cannot establish target WCET, stack, memory or deadline compliance.
6. **Physical validation:** **not performed**. Numerical commands and
   predicted quantities are not measured pivot motion, actuator feasibility,
   independent shutdown, or evidence of safe operating readiness.

## Reference and replay results

The [MATLAB composition](reference_pipeline.m) calls seven hash-checked
charts for eight components. The [C evaluation](offline_pipeline.c) has
separate caller-owned PLL, regulator, governor and protection states.
Binary64 uses experimentally generated double versions of the float-only
components; the mixed path keeps the existing binary32 PLL, compensation,
scaling and waveform with binary64 scheduler, regulator, governor and
protection. Boundary conversions are explicit. Both use a 5 ms sample
grid, and the target input is in degrees.

The tested configuration uses stroke 7.5 mm, radius 6.366197723675814 mm,
speed 20 rad/s, acceleration 314.15926535897927 rad/s2, actuator and
regularizer time constants 0.02 and 0.0001 s, scaling margin 0.98, ramp
1 s, regulator Ki 0, and a 3-degree/1-second protection setting. These
are numerical configuration values, not certified physical limits. Archived
replays use a 40-degree target with regulation disabled.

| Input | Samples | Binary64 max governed error vs MATLAB | Mixed max governed error vs MATLAB |
|---|---:|---:|---:|
| Archived L1 combined | 3,021 | 2.665e-15 mm | 0.00138312 mm |
| Archived L2 combined | 3,021 | 2.665e-15 mm | 0.00138312 mm |
| Archived L1 friction | 3,061 | 1.777e-15 mm | 0.00131666 mm |
| Synthetic lifecycle | 1,000 | 1.777e-15 mm | 0.00015104 mm |
| Stationary passive recording | 6,003 | 0 mm | 0 mm |

L1 and L2 combined recordings have identical numerical input angles at
3,019 of 3,021 samples, so they are not independent dynamic coverage. The
stationary recording never acquired PLL validity and is weak evidence.
Per-sample reference, output and signed-difference CSVs are in the
`archived_combined_results`, `archived_l2_combined_results`,
`archived_friction_results`, `synthetic_results_v2` and `passive_results`
directories. [Combined diagnostics](archived_diagnostics.png) and
[friction diagnostics](archived_friction_diagnostics.png) show numerical
requests, predicted limits, status and comparison errors.

On the combined trace, the first mixed phase/frequency/amplitude differences
above the diagnostic 1e-11 marker occur at acquisition sample 172. Raw
first exceeds that marker at 186, governed output at 173 and governor lambda
at 331. These are first *observable* differences at that marker, not a claim
that each downstream quantity has an independent cause. An independent
archived PLL comparison gave maximum phase difference 7.11e-14 rad and zero
validity mismatches; it does not independently establish all downstream
full-model outputs. Experimental binary64 compensation, scaling and waveform
were separately tested in both original and widened-binary32-input domains.
The largest scaling-gain errors were 2.443e-15 and 6.662e-16, respectively,
below the unchanged 1e-11 fixture gate.

## Extended phase precision

The [phase harness](phase_lifetime.py) runs 120,000 samples at 5 ms over
600 s using a synthetic 0.6 rad, 5.2 rad/s cosine input. It compares
binary64 and mixed full pipelines and separately evaluates waveform-only
counterfactuals; neither PLL equation nor state is wrapped or modified.
Maxima are calculated at every sample, while the CSV stores one sample per
second and the final sample.

| Quantity | Maximum absolute difference | Sample |
|---|---:|---:|
| Mixed vs binary64 wrapped PLL phase | 0.00606250 rad | 78,917 |
| Mixed vs binary64 raw output | 9.83049e-5 m | 78,898 |
| Mixed vs binary64 governed output | 0.102328 mm | 78,961 |
| Narrowed unwrapped high-phase waveform vs wide same-input waveform | 4.22511e-6 m | 117,741 |
| Bounded high-phase waveform vs wide same-input waveform | 4.95283e-9 m | 377 |
| Bounded already-accumulated mixed-phase waveform vs wide high-phase waveform | 9.34424e-5 m | 78,898 |

The waveform-only high-phase reduction uses the waveform's pi-periodicity
before binary32 narrowing. It greatly reduces the tested interface/evaluation
error but does not repair errors already accumulated in the binary32 PLL
state. These two waveform comparisons also retain other binary32 arithmetic
effects; they do not prove a deployable phase-wrapping scheme. In the
separate counterfactual governor trajectories, bounded-high and bounded-mixed
maxima relative to the complete high pipeline are 0.023344 and 0.102658 mm.
They include upstream mixed-input and governor-state effects, not phase alone.
No lifetime beyond this one synthetic ten-minute sequence is established.
The independent repeat and per-sample hash are recorded in the manifest.

## Lifecycle and discrete behavior

The [disconnected lifecycle probe](lifecycle_probe.c) exercises 13 fault
cases for both precision paths: invalid zero, missing sample, no read
attempt, sensor failure, rejected and stale measurement, nonfinite angle,
timing rejection, session and session-metadata discontinuities, schedule and
attempt discontinuities, and nonmonotonic timestamps. The existing firmware
adapter rejects each and resets its PLL; accepted samples are checked
sample-by-sample against the offline pipeline's PLL output. Each build
produced 10,179 scenario/policy rows. The synthetic input reacquires at
absolute sample 544 following the fault at 400.

Three deliberately distinct, **non-production** downstream alternatives
were compared at the fault: advance regulator-invalid and governor-zero;
freeze both; or reset both. In the missing-sample binary64 case, regulator
and governor state first differ at sample 400. The first comparable
governed-output difference is sample 401: advance gives -5.63656 mm,
freeze -6.00953 mm, and reset 0 mm. The immediate fault sample is explicitly
marked unavailable for freeze/reset; its zero-filled diagnostic field is
not an issued command. Subsequent differences are cascades of those state
choices. The probe freezes protection for the fault sample as an explicit
test assumption and selects **no** physical fault-response policy.

The probe also exercises mode changes, target changes, and regulator
disable/re-enable; with regulation disabled the chart bypass gain becomes
one. The earlier independent synthetic reference latched low-amplitude
protection at sample 600, reset charts at 700, and reacquired at 907.
The integrated replay uses Ki = 0. Nonzero-Ki regulator behavior has
standalone fixture tests, but nonzero-Ki integrated lifecycle/anti-windup
behavior is **not tested**. Missing/stale input cannot be represented by
the finite-angle MATLAB replay; the adapter-policy comparison is therefore
not an independent MATLAB fault-policy oracle.

The copied compiled model showed the PLL-path Unit Delay SID 1405 is
commented through and receives the current held angle, not a prior-sample
angle: 101 full-copy observations and 401 isolated observations matched.
The historical previous-sample input is a counterfactual: in ten independent
archived PLL traces it first differed at sample 172 and acquired one sample
later. The active angle and protection zero-order holds are controller
relevant; delays/transitions in inactive variants and plant/release-only
Memory/Unit Delay blocks are not imported as controller delays. PLL,
regulator, governor and protection persistent states update in the chart
order used by the replay, without artificial inter-component delays.
The static block inventory and tested composition do not prove the entire
compiled model schedule or every variant's state semantics. CAD traversal
errors during the copied full-model run limit that result to the observed
PLL boundary, not mechanical or full closed-loop validity.

## Constraint conservatism

The [scaling assessment](scaling_conservatism_results/metrics.json)
evaluated 10,204 existing chart-fixture rows; 9,548 candidates were
accepted. It observed three original-domain gate mismatches and one
narrowed-domain near-tie branch mismatch. For each accepted compatible row
and each bound, the reported signed residual is:

`candidate gain * recorded chart bound - margin * recorded chart limit`.

Positive values indicate that the binary32 candidate does not conservatively
satisfy that recorded chart-bound inequality. Original-domain positive counts
were 0 displacement, 405 speed, 1,676 compensated command and 1,829
acceleration; maxima were respectively 0, 4.140e-8 m/s, 2.067e-9 m and
4.839e-7 m/s2. Narrowed-domain counts were 0, 415, 1,331 and 1,439, with
maxima 0, 3.836e-8 m/s, 2.015e-9 m and 3.988e-7 m/s2. Counts overlap across
constraints. This demonstrates a numerical bound-conservatism issue,
**not** an observed physical limit violation.

The default binary64 governor's existing 2,440-case chart fixture had zero
status, branch and fallback mismatches and max command error 5.152e-14 mm.
In the L1 combined replay, all recorded reference/high/mixed selected
predicted quantities satisfied their respective numerical guarded thresholds
and all fallbacks were feasible. The closest recorded high/reference
acceleration prediction was only 2.02e-13 m/s2 below its guarded threshold.
These are checks of each implementation's calculated peaks, not independently
certified continuous-time bounds. Global conservatism remains unresolved.
The separate experimental binary32 governor, **not used in the mixed
pipeline**, exhibited fallback/branch differences in Stage 6.

The historical `7.086953046631095e-08` scaling failure cannot be attributed
or reproduced without its exact inputs and source. It is neither confirmed
as a current failure nor declared resolved. No comparison tolerance was
relaxed to obtain these results.

## Tests, preservation and complexity

Final focused regressions passed: Stage 8B v2 **4**, Stage 4 scaling **7**,
Stage 6 governor **6**, and regulator/protection **6**, for **23 tests**.
The lifecycle executables independently checked 13 scenarios, three
policies and two precision paths. Earlier checkpoint evidence of 54
disconnected stage tests and 118 desktop tests remains recorded, not
recharacterized as newly rerun.

[Lifecycle state diagnostics](lifecycle_state_diagnostics.png) show the
PLL validity, regulator state, governor position and previous-command
states, and numerical outputs for the three fault alternatives.

At the last preservation check, all five manifests matched (322, 44, 376,
580 and 586 entries); all 62 checkpoint artifacts and all 50 historical
result hashes matched; and the 57 historical files retained their recorded
sizes and UTC+02 modification timestamps to one second. The seven original
placeholders remained empty. Final manifest generation repeats these
checks; it does not overwrite the original Stage 8B files.

The waveform, compensation, scheduler, regulator and protection use bounded
per-step work. Scaling evaluates 129 points over five harmonics, including
1,290 trigonometric evaluations. The predictive governor uses bounded
searches including up to 28 bisection and 52 root-search iterations per
bracket. Host state sizes were 152 bytes for binary64 and 112 for mixed;
these are not target measurements.

## Requirement completion

| Requirement | Status |
|---|---|
| Current-sample PLL behavior | Verified in copied compiled models for the observed configuration. |
| Full active discrete execution | Partial; chart composition and selected boundaries tested, full compiled ordering unverified. |
| Eight-component MATLAB replay and both C paths | Implemented and compared on the listed disconnected inputs. |
| Independent intermediate reference | PLL archive and component fixtures checked; full-model downstream traces remain unavailable. |
| Archived, synthetic and passive input cases | Tested as listed; not all archived cases or configurations. Passive capture remained invalid. |
| Original and narrowed numerical domains | Component fixtures and scaling bound checks completed for the documented rows. |
| Extended phase and alternatives | One synthetic 600 s sequence and separate repeat; longer or other-regime lifetime unverified. |
| Lifecycle and resets | Fault/status alternatives, mode, target, latch and reset exercised; no approved physical policy or integrated nonzero Ki. |
| Scaling conservatism | Investigated; observed nonconservative numerical bound residuals remain a blocker. |
| Governor behavior and conservatism | Fixture and replay checks completed; global conservatism unresolved. |
| Per-sample comparisons and diagnostic plots | Available for the listed replays and lifecycle state alternatives. |
| Historical comparison | PLL-delay discrepancy analyzed; historical source and failure provenance unavailable. |
| Regression and reproducibility | Focused suites and independent phase/synthetic repeats completed; not an exhaustive regression of all configurations. |
| Preservation and provenance | Historical hashes, timestamps and checkpoint verified; final manifest records new evidence. |
| Complexity | Static host-side operation counts only; no target WCET or resource result. |
| Physical operation and Stage 8C | Not performed or authorized by this report. |

## Remaining work and decisions

* Establish a conservative scaling implementation and independently verify
  governor boundary/continuous-time behavior without arbitrary margins.
* Decide original- versus narrowed-domain gates and phase representation,
  then validate more signal regimes and durations.
* Specify and independently test fault, protection, reset, enable and
  reacquisition policies, including nonzero Ki in the integrated pipeline.
* Complete compiled execution-order and active state-boundary verification
  for all relevant configurations; expand independently recorded
  intermediate-output and archived-case coverage.
* Measure target timing, stack and memory, and separately validate sensor,
  actuator, calibration, intersample limits and independent shutdown before
  any physical operation. None is established by this disconnected work.

**Recommendation:** retain Stage 8B as an incomplete numerical checkpoint;
resolve and review the blockers before considering Stage 8C. No hardware,
serial port, firmware upload, or actuator was used.
