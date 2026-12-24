# Stage 1 completion: adaptive PLL

**PASS WITH LIMITATIONS.** This report records passive, sensor-only results;
it does not authorize actuator operation or establish closed-loop performance.

## Reference and software validation

The active Simscape `Adaptive_PLL` chart's source SHA-256 is
`ca74c8448ed08e77e1f0cbbf3be4a9b02ba9f89f4eb0b999785646c391b44666`.
The 5 ms estimator was compared with ten archived Simscape datasets in the
Stage 1B Python replay, Stage 1C native C precision validation, and Stage 1E
firmware-library regression. The Stage 1E.1 run checked all 108 recorded
reference-artifact hashes and passed the provisional numerical gates.
Stage 1D measured the passive AS5600 sampling characteristics; Stage 1E.2
tested the candidate reset-and-reacquire lifecycle and timing sensitivity.
The isolated Stage 1E.3 diagnostic does not command an actuator.
See [provenance](provenance.json), [replay details](README.md), and the
`stage1c`, `stage1e1`, and `stage1e2` validation directories.

## Passive hardware observations

| Recording | Window observations |
| --- | --- |
| AS5600 Trial 02 | 6,003 valid samples; 4.481 us interval standard deviation; 12 us maximum absolute interval deviation. |
| PLL stationary 02, original image | 42 timing rejections; 994 us maximum absolute interval deviation. |
| PLL stationary 03, original image | 36 timing rejections; 994 us maximum absolute interval deviation. |
| PLL stationary 04, corrected image | 6,002 window samples; no timing rejections, detected sequence gaps, missed slots, or reported UART losses; 23 us maximum reported absolute jitter. |
| Passive dynamic 01 | No acquisition. The zero was captured at count 2652; the recorded window ranged approximately -44.03 to +0.35 degrees. An incorrect equilibrium reference is a plausible cause, not independently proven. |
| Passive dynamic 02 | Zero captured at count 2402 after correcting the zeroing procedure; acquisition and results below. |

Stationary 02 and 03 exposed a recurring disturbance near one-second
statistics reports. The corrected diagnostic defers reporting until after a
sample and requires a provisional 3 ms slack. Stationary 04 no longer showed
the reported one-second disturbance or timing rejections. This observation
does not establish a worst-case execution-time bound.

The corrected diagnostic identifies itself as `D2PUEW3XZXYOE5B7`; its
[firmware BIN](../../diagnostics/adaptive_pll_passive/artifacts/D2PUEW3XZXYOE5B7/firmware.bin)
SHA-256 is `17f3482e59f13fbe98befbc0eb5babcbb0388b270706dc34667286ac9391d35a`.
Its build ID is self-reported provenance, not cryptographic attestation.

### Passive dynamic 02

[Raw recording](../../captures/adaptive_pll_D2PUEW3XZXYOE5B7_dynamic02.bin)
SHA-256: `3978a4ddfc7b67a7feaa8754c2e988490f91f47e4e659dc5f8fbcb9ef74beb38`.
The host-window angle ranged from -31.465 to +31.553 degrees. Acquisition
occurred at schedule index 544, 2.714991 s after the zero-confirmation sample,
with estimated amplitude 31.553 degrees. The post-session stream contains
5,458 valid estimates, of which 5,457 lie in the host-defined measurement
window; no subsequent validity loss was observed. The final estimate was
5.359 degrees.

The window had no timing rejections, detected sequence gaps, missed slots, or
reported UART losses. Maximum reported absolute sampling jitter was 32 us.
The last applicable cumulative statistics report gives adapter/PLL execution
mean/max 369/479 us and measured total processing mean/max 926/1,034 us.
These processing measurements exclude some telemetry and interrupt work.

[Offline replay](../../captures/adaptive_pll_D2PUEW3XZXYOE5B7_dynamic02.replay.json)
reported zero adapter-status and estimator-validity mismatches, wrapped-phase
RMSE 0.000093 degrees, maximum wrapped-phase difference 0.000466 degrees,
maximum frequency difference 1.2403e-5 rad/s, and maximum amplitude difference
0.000016245 degrees. It reuses the estimator implementation and demonstrates
numerical consistency, not independent accuracy.

The [decoder report](../../captures/adaptive_pll_D2PUEW3XZXYOE5B7_dynamic02.report.json)
marks firmware provenance verified and measurement integrity as no detected
loss. Its whole-capture status is **not clean**: 13 unsynchronized bytes
precede the matching session, so overall `verified` is false. Host byte
boundaries are not exact MCU measurement times, and the final statistics
cannot prove that no trailing data were lost.

## Limitations

- Only a limited passive amplitude range has been exercised; absolute angular
  calibration has not been independently validated.
- Measured acquired-estimator timing is not worst-case execution time.
- No active closed-loop estimator validation has been performed.
- Lifecycle and timing-acceptance policies remain characterization candidates.
- A physical system needs independent actuator isolation throughout startup,
  reset, connection, measurement, and shutdown.
