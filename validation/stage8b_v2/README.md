# Stage 8B restart: incomplete offline timing investigation

This directory is not an integrated controller or a validated implementation.
It contains disconnected timing probes. Do not use any output for actuation.

## Preserved baseline

Before creating this directory, the original Stage 8B inventory contained
57 files with matching sizes and modification times, including seven empty
placeholders. All 50 recorded result hashes matched. The Stage 3 baseline
and diagnostic manifests, Stage 4 baseline (376 files), Stage 8A snapshot
(580 files), and pre-Stage-8B snapshot (586 files) also matched.
After the timing probes, all five preservation manifests still matched,
all 50 historical result hashes matched, all 57 historical files remained
present, and all seven placeholders were still empty. Their original
modification times were checked before the restart; a complete final
timestamp comparison has not yet been performed.

The firmware checkout was `master` at
`4410439217ed06fbeacb317b12dc42686c7f1046`; the Thesis checkout was `main`
at `b32a203cc031e2f2f481b6fc8347ed69e662921d`. Both had pre-existing
uncommitted changes. The model and dictionary hashes were respectively
`060349828f935c95bc702c256f024844337c8ec2aae47c86fc35c6d922dde0ce`
and `2a7902021ffcb524c17d8c8565b5346a383aa5941341e02b125a63d1247eb9c6`.

## PLL timing evidence

The current dictionary selects `controlMode=6`, `Practical_Fourier_Mode=5`,
and `Controller_Ts=0.005 s`. The practical controller is in the
`controlMode == 6` variant. The copied model reports the PLL-path Unit Delay
SID 1405 as `through`; its input is supplied by the angle zero-order hold,
and its output feeds the adaptive PLL. A commented-through delay bypasses
its configured state; this is not evidence that every other part of the full
model has been compiled or its execution schedule verified.

`probe_pll.py` extracts the active PLL chart only after verifying its SHA-256
`ca74c8448ed08e77e1f0cbbf3be4a9b02ba9f89f4eb0b999785646c391b44666`.
It executes independent MATLAB copies with current-input and one-sample-delay
inputs and compares both against ten archived Simscape PLL traces. The
counterfactual initializes the delay with the first recorded angle; it is
not the active model's reference behavior. Inputs are not interpolated.
The archived traces originate from an older validation model and are
independent of the unrecovered Stage 8B datasets.

Across all ten traces, direct input had zero validity mismatches and maximum
wrapped phase error `7.105427357601e-14 rad`. Both the archive and direct
chart acquired at zero-based sample 172. The delayed alternative first
diverged at sample 172 and acquired at 173, with one validity mismatch per
trace and maximum wrapped phase error `0.0288348244107475 rad`. These archived
traces are independent evidence, but are not the current model.
Three separate runs wrote byte-identical comparison files. One repeat exited
nonzero because a new source file was deliberately added while it ran; the
original source hashes remained unchanged. A subsequent repeat completed with
a stable source inventory.

The current model was subsequently copied with its dictionary and compiled
without changing the original. Its PLL-path delay was confirmed as
`Commented=through`. Added workspace sinks on the copy recorded identical
sampled-angle and PLL-input time series for all 101 samples over 0.5 s; the
angle changed during the run. The controller therefore receives the current
held angle, not a prior-sample delay, in this configuration. A separate
compiled copy of the isolated PLL subsystem confirmed the same behavior for
401 synthetic samples over 2 s. Compiled PLL and protection chart sample
times were both 0.005 s. MATLAB reported repeated CAD traversal errors during
the full-model run, although compilation and the timing observations
completed. These observations establish this PLL boundary, not the complete
controller's execution or numerical equivalence.

The archive-level discrete-block inventory distinguishes:

| Block | Recorded status and scope |
|---|---|
| SID 1154, angle zero-order hold | Controller-relevant; active in the selected `controlMode == 6` branch; sample time `Controller_Ts`. |
| SID 1405, PLL-path Unit Delay | Commented through. Its recorded initial angle and 5 ms sample time do not create an active delay while bypassed. |
| SID 1516, protection zero-order hold | Active experiment monitor input; sample time `Controller_Ts`; separate from PLL validity. |
| SID 1205 | Rate transition in the inactive `controlMode == 3` variant. |
| SIDs 1231, 1234 | Unit Delays inside the commented-out phase tracker of the inactive `controlMode == 4` variant. |
| SID 1289 | Rate transition in the inactive `controlMode == 4` variant. |
| SID 651 | Memory block in target-contact detection, outside the computational controller. |
| SID 528 | 1 ms Unit Delay in the release controller, outside the computational controller. |

These are block-level observations, not a complete compiled execution-order
or state-update audit. The PLL, regulator, governor, and protection charts
also own persistent internal states; their chart contracts are documented in
the Stage 8A review.

## Scaling and preserved regressions

The Stage 4 fixture stores both original-input and binary32-narrowed-input
MATLAB chart results. Among 10,201 non-gate-discrepancy rows, their scaling
gains differ by up to `9.013601698359963e-08`; three additional rows have
input-narrowing gate differences. This demonstrates that comparing different
input representations can exceed `1e-11`, but does not reproduce or explain
the historical `7.086953046631095e-08` failure: its source and exact inputs
remain unavailable. Binary32 scaling conservatism remains an independent
pre-integration blocker.

The existing Stage 1 through Stage 8A unittest suites passed 54 tests. The
separate Stage 1E.1 and 1E.2 PLL and passive-recording regressions passed,
including 108 reference-hash checks. The desktop firmware-contract tests
passed 118 tests and 16 subtests with one third-party AnyIO warning. These
are existing disconnected regressions, not integrated Stage 8B validation.

## Completion status

The integrated MATLAB reference, both C evaluation paths, per-sample
integrated comparisons, lifecycle and long-duration experiments, plots,
and full provenance manifest have not yet been completed. The manifest in
this directory describes only the partial timing work. Real-time
feasibility, numerical conservatism, physical constraint compliance, and
hardware operating readiness have not been established.
