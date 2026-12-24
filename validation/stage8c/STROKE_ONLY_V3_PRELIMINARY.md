# Stroke-only V3: preliminary disconnected results

**Not validated for target measurement or physical motion.** The V3 binary is
an experimental build; the complete requested validation and a V3-specific
target report verifier are not yet available. V2 remains the default
PlatformIO environment. Do not upload or connect V3 to an actuator based on
this report.

## Mathematical and implementation notes

For a held command `u`, the existing model is
`z(t) = u + d exp(-bt) + (A + Bt) exp(-at)`, with `a = 1/tau_a`
and `b = 1/tau_r`. It is affine in `u` for fixed initial state and parameters,
but need not be monotone in time: for example `u = z(0) = d = 0`, `B > 0`
gives `z(t) = Bt exp(-at)` and an interior maximum at `t = 1/a`.
The V3 implementation retains the original bisection-based search for the
zeros of `z'(t)`, the endpoint evaluations, the conservative post-horizon
stroke tail, the original stroke margin, and the 28-step lambda search. It
removes the separate velocity- and acceleration-extrema calls and their
feasibility checks. No change was made to the original, V1 or V2 governors.

For fixed state, each exact `z(t)` is affine in command. The intersection of
the constraints `|z(t)| <= limit` over time is convex in command. However,
the implemented floating-point feasibility predicate also uses a conservative
tail and finite root searches; this observation does not establish a safe
closed-form replacement for its lambda search. No direct replacement was made.

On successful active calls V3 returns NaN for the velocity and acceleration
peak fields, explicitly indicating they were not computed. The disconnected
pipeline propagates these unavailable values; they are not constraint data.
The benchmark P-row root count refers only to the displacement-extremum solver.
Offline extrema calculations are in the test harness and are not linked into
the timed firmware.

## Preliminary host results

The independent Python stroke model checked all 2,440 fixture inputs, including
2,435 successful V3 calls. Maximum errors were 1.78e-15 mm for reported
stroke peak, zero for lambda, 1.11e-16 mm for command, and 2.09e-17 in
the numerically compared state components. Maximum stroke residual against
the existing guarded limit was -3.07e-12 mm. This is finite test evidence,
not a proof of conservative floating-point enforcement.

The 3,000-sample mixed host benchmark completed for both original and V3.
Both produced 2,818 valid samples and checksum 496376414; original limited
460 samples and V3 limited none. First command difference was sample 350;
maximum and RMS command differences were 2.41711 mm and 0.250935 mm.
The checksum is based on scheduler status and sample index, not the command;
matching it does not demonstrate numerical equivalence.

Independent evaluations of held responses on the finite interval [0, 1] s
gave the following maximum absolute modeled peaks:

| Quantity | Maximum | Configured limit | Samples with a positive residual |
|---|---:|---:|---:|
| Stroke | 7.348081 mm | 7.5 mm | 0 / 3000 |
| Linear velocity | 0.1200845 m/s | 0.1273240 m/s | 0 / 3000 |
| Linear acceleration | 7.184098 m/s² | 2 m/s² | 438 / 3000 (14.6%) |

The longest run of positive acceleration-prediction windows was 19 samples
(95 ms of sample timestamps); these windows overlap and do not establish the
duration of a physical acceleration violation. The worst acceleration window
begins at sample 2400. These are model predictions, not measured motion.
Waveform scaling alone did not prevent the observed predicted acceleration
violations.

The existing production stepper trajectory code uses a per-step trapezoidal
profile: it caps demanded step rate and uses an acceleration-dependent
braking rate; direction reversal resets speed. See
[`src/main.c`](../../src/main.c). It has not been integrated with V3, nor
shown to enforce these predicted bounds for the combined architecture.
Command limiting does not prove actual mechanical motion follows the command.

## Build and outstanding work

Environment: `governor_optimized_160_v3_softfp`; identity:
`governor_optimized_160_v3_stroke_only`. A disconnected PlatformIO build
linked successfully: flash 50,296 B, reported static RAM 4,796 B; the
benchmark linker configuration reserves 16 KiB normal stack and 1 KiB
emergency fault stack. BIN SHA-256:
`1741D7BDA180E1D479AB8B3B618E986B0DD73CE686903350855C9B48CC08F55E`.
The existing PlatformIO 6.2.0 and tool-scons 4.41101.0 were used without a
reported package replacement.

Still required: comparative V1/V2 and MATLAB status coverage, complete
independent velocity/acceleration assessment across all specified archived
inputs and 60-second synthetic workloads, precision and boundary coverage,
plots, V3-specific host expectation and target-report verifier, and an
assessment of any failures. The 155.4652 MHz lower frequency is a characterized
calculation under stated assumptions, not a measured board clock. No target
V3 timings, 5 ms compliance or 4 ms margin are established.
