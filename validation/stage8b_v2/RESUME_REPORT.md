# Stage 8B resumed work: incomplete offline validation

This report supplements the earlier timing checkpoint in `README.md`. These
are disconnected numerical experiments, not authorization for physical
operation. Stage 8B is **not complete**; Stage 8C is not recommended yet.

## Preservation and timing

On resumption, all ten artifacts listed in the prior partial manifest, all
50 historical Stage 8B result hashes, and all five preservation manifests
matched. The recorded inventory also matched all 57 historical files' sizes
and modification times to the recorded one-second precision. The seven
original source placeholders were still empty. The model, dictionary, and
scheduler table hashes matched the checkpoint.

The compiled copy established current held-angle input to the PLL for the
tested configuration; the previous-sample historical Stage 8B datasets are
counterfactual, not authoritative. No extra inter-module delay was inserted.
The historical full-model run emitted CAD traversal errors; its successful
101-sample angle-boundary observation does not validate mechanical behavior.
No new full-model simulation was performed in this continuation.

## Implemented offline candidates

`reference_pipeline.m` composes seven hash-verified MATLAB charts, including
the chart that contains both compensation and scaling, for eight numerical
components. It uses current input, separate chart persistent states, and a
5 ms grid. The scheduler uses the hash-verified archived lookup table. The
explicit test configuration is mode 3/5/0, stroke 7.5 mm, radius
6.366197723675814 mm, motor speed 20 rad/s, acceleration
314.15926535897927 rad/s2, actuator and regularizer constants 0.02 and
0.0001 s, margin 0.98, ramp 1 s, target in degrees, regulator Kp
`1/deg2rad(15)`, Ki 0, rate 1/s, and protection threshold 3 degrees with
1 s confirmation. These values are simulation assumptions, not physical
limits. The runner accepts per-sample target, mode, enable and reset values.

`offline_pipeline.c` holds PLL, regulator, governor and protection states in
each caller-owned instance. The binary64 path uses binary64 PLL, scheduler,
regulator, governor and protection, with separately generated binary64
compensation, scaling and waveform source copies. The mixed path uses the
existing binary32 PLL, compensation, scaling and waveform and binary64
scheduler, regulator, governor and protection. It narrows explicitly at
binary32 boundaries and multiplies scaling and regulation gains in binary64
before narrowing for the mixed waveform. Protection receives the original
binary64 replay angle. Candidate gate statuses are recorded; the governor
is advanced with the waveform's reference-gated zero rather than silently
freezing on PLL invalidity. Sensor-fault policy is not implemented.

The MATLAB reference is a computational replay, not an independently
simulated closed-loop plant. Reset of every chart at a marked input row is
an explicit test action, not an established production lifecycle policy.

## Numerical results

The binary64 experimental variants were compared independently against
existing MATLAB chart fixtures in both original and widened-binary32-input
domains:

| Module | Rows | Maximum absolute error, original / narrowed |
|---|---:|---:|
| Compensation, complex components in m | 10,192 | 1.13e-16 / 5.03e-17 |
| Scaling gain | 10,204 | 2.45e-15 / 6.67e-16 |
| Waveform raw output in m | 12,300 | 1.37e-15 / 2.43e-16 |

The independent original-domain scaling comparison satisfies `1e-11` on
these rows. The historical `7.086953046631095e-08` failure remains
unexplained because its exact inputs and source are unavailable; it is not
classified as either reproduced or resolved. These finite comparisons do
not prove conservative scaling, especially for the pre-existing binary32
constraint-bound issue.

| Replay | Samples | Binary64 maximum governed error | Mixed maximum governed error | Status |
|---|---:|---:|---:|---|
| Archived `L1_combined_samples.csv` | 3,021 | 2.67e-15 mm | 0.001384 mm | Numerical outputs compared; other archived cases remain. |
| Synthetic lifecycle | 1,000 | 1.78e-15 mm | 0.000152 mm | Target, mode, zero-angle, latch and reset probe; incomplete lifecycle coverage. |
| Existing stationary passive capture | 6,003 | 0 mm | 0 mm | PLL never acquired; this is not a dynamic physical validation. |

The complete archived combined PLL replay agreed with its independently
recorded PLL phase, frequency, amplitude and elapsed values to maximum
absolute errors of 7.11e-14 rad, 5.51e-14 rad/s, 1.20e-14 rad and
1.78e-15 s; validity matched. Other pipeline outputs are newly computed
chart outputs, not independently recorded closed-loop reference outputs.

In the synthetic case, both numerical paths first acquired at sample 182;
the reference latched low-amplitude protection at sample 600 and reset all
charts at sample 700. Validity reacquired at sample 907. The mixed path's
first observed phase/frequency/amplitude differences occur at acquisition.
At sample 182, narrowing angle changes the chart's phase by 7.65e-11 rad;
the remaining difference from the mixed PLL is 1.51e-7 rad. This isolates an
input-narrowing contribution from subsequent float arithmetic/state effects,
but does not assign every downstream deviation to a unique cause. At sample
352, the governor lambda difference includes state-dependent effects and
must not be treated as an independent initial failure.

The separate synthetic reference and candidate executions produced
byte-identical reference, high and mixed CSVs. The CSVs include per-sample
outputs and signed differences. The earlier smoke result and first synthetic
reference used MATLAB's default 15-digit CSV formatting; they are retained
as preliminary artifacts. The later reference files use 17 significant
digits for round-trip precision.

The passive replay uses every recorded valid, zero-referenced measurement
in schedule order, without interpolation. Its nominal 5 ms time grid is
not a claim that physical acquisition timestamps were exactly periodic.
The reference PLL remained invalid throughout and protection latched at
sample 200; identical numerical outputs are therefore weak evidence for
the dynamic pipeline.

## Tests and complexity

Four new focused tests passed: the three fixture comparisons above and
interleaved independent C-instance/reset testing for both builds. Existing
54 Stage 1-8A tests and 118 desktop tests are prior checkpoint evidence,
not rerun in this continuation. No physical device or serial port was opened.

The compensation, scheduler, regulator, protection and waveform have bounded
per-step work. Scaling evaluates 129 phase points across five harmonics,
including 1,290 sine/cosine calls, plus fixed-size bounds and corrections.
The governor has bounded search loops including up to 28 bisection steps
and root searches of up to 52 iterations per bracket. Host C state sizes
were 152 bytes for binary64 and 112 bytes for mixed precision; these are not
target memory, stack, cycle or worst-case real-time measurements.

## Outstanding requirements and engineering decisions

* **Incomplete:** remaining archived datasets and configurations, detailed
  independent intermediate-reference checks beyond PLL, expanded synthetic
  boundary cases, full scenario plots, and end-to-end regression evidence.
* **Incomplete:** nonzero Ki and integral-state tests in the integrated
  runner; PLL invalid-after-lock, missing/stale/nonfinite samples, and
  alternative governor advance/freeze/reset lifecycle policies. The current
  finite-angle replay rejects nonfinite inputs rather than specifying a
  production fault response.
* **Incomplete:** long-duration unwrapped-phase analysis, focused scaling
  conservatism and governor feasibility/branch studies, and complete active
  discrete state/update-order verification across every configuration.
* **Incomplete:** complete generated-artifact provenance, final preservation
  verification and a final Stage 8B report. The supplemental manifest records
  this checkpoint only; it is not a final Stage 8B manifest.
* **Engineering decision required:** original versus narrowed-domain gates,
  precision and phase lifetime, failure/recovery semantics, and conservative
  limit enforcement. Binary64 numerical agreement is not a proof of
  conservatism or physical safety.
* **Separate physical validation required:** sensor timing and validity,
  actuator identification, calibration, intersample limits, homing,
  independent shutdown and target resource/timing measurements.

Do not proceed to Stage 8C or physical operation on this evidence alone.
