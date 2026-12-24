# Adaptive PLL firmware library

This PlatformIO-compatible library contains a single-precision copy of the
Stage 1C C estimator and a separate, opt-in firmware input guard. It is not
included from production `src/main.c`; no controller, trajectory, actuator,
HAL, timer, I2C, UART, or Workbench code calls it. The directory is under
`lib/` so future firmware code can depend on it explicitly without adding a
new translation unit to production `src`.

## Reference estimator

`adaptive_pll_reset` and `adaptive_pll_step` preserve the Stage 1C equations,
initial state, fixed sample time, acquisition rules, output timing, and limits.
The embedded default is `float` (`PLL_SINGLE_PRECISION=1`). A step consumes one
angle sample in radians, relative to a valid angular zero reference, at the
fixed 5 ms reference interval. Outputs are:

- `phi_rad`: unwrapped phase in radians, with
  `theta ~= amplitude_rad * cos(phi_rad)`.
- `omega_rad_s`: angular frequency in radians/second.
- `amplitude_rad`: estimated angle amplitude in radians.
- `valid`: acquisition-complete flag.
- `acquisition_elapsed_s`: seconds since acquisition; zero at first valid
  output.

The reference functions intentionally do not define behavior for nonfinite or
missing inputs. Use the firmware guard below rather than passing invalid data
to the raw estimator functions.

## Proposed firmware-facing input policy

`adaptive_pll_firmware_reset` clears estimator and timing history.
`adaptive_pll_firmware_update` is a candidate boundary policy, not behavior
specified by the Simscape chart:

1. Require a valid zero reference, an available sensor read attempt with a
   valid attempt index, a successful read, a valid/fresh finite measurement,
   and caller-approved timing (`timing_accepted`).
2. For subsequent samples require the schedule and read-attempt indices to
   advance by one, the nominal scheduled timestamp to advance by exactly
   5,000 us, and the actual measurement timestamp to increase monotonically.
   When session indices are supplied, require their availability to remain
   consistent and their value not to change within an accepted sequence.
3. On any rejected, missing, stale, nonfinite, zero-invalid, timing-rejected,
   session, sequence, or timestamp fault, reset the estimator and history and
   return an invalid estimate. Fault status distinguishes sensor-read failure,
   schedule and attempt discontinuities, session transitions, missing session
   metadata, and timestamp discontinuities.
4. On the next accepted sample, start a fresh acquisition. Return the
   difference between consecutive actual measurement timestamps as
   `actual_interval_us`; it is diagnostic information, not a variable-step
   estimator input.

No allowable jitter threshold is defined. The caller must explicitly provide
its timing decision; the library does not infer one from stationary capture
statistics. The nominal schedule grid is checked against the fixed 5 ms
reference. Actual read timestamps are retained and their interval reported;
they are not replaced in this interface. Whether reset-and-reacquire is the
desired production response, and what actual-timing policy should set
`timing_accepted`, require engineering approval before production integration.
Alternatives include holding the last estimate for a bounded interval or
resetting only on specified invalidity classes; neither is selected here.

Schedule and attempt indices use unsigned 32-bit consecutive arithmetic, so
their natural rollover is accepted. Scheduled timestamps are 64-bit and must
advance by exactly 5,000 us without overflow. Actual acquisition timestamps
must be strictly increasing 64-bit values; any raw 32-bit timer rollover must
be unwrapped upstream. If a session identifier is unavailable throughout a
sequence, the adapter cannot detect a session change from that identifier;
an availability change within a sequence is rejected. Host UART receipt time
is not an acquisition timestamp.

The guard and estimator remain disconnected from production execution paths.
The library does not convert sensor counts, establish zero validity, determine
freshness, or implement a hardware safety response.

## Disconnected validation

From the repository root:

```powershell
python validation\adaptive_pll\stage1e1\run_validation.py
python validation\adaptive_pll\stage1e2\run_validation.py
```

The Stage 1E.1 runner uses the existing MATLAB-bundled host GCC and temporary
output files. It verifies the Stage 1A chart digest and recorded Stage 1B/1C
hashes, compares this library's single-precision outputs on all ten archived
datasets against Stage 1B Python and Stage 1C C, checks byte-for-byte
repeatability, and runs the focused firmware-interface C tests.

The Stage 1E.2 runner adds lifecycle fault/recovery tests, checks the original
Trial 02 capture hashes before and after a 6,003-sample stationary replay, and
compares adapter outputs to the raw estimator after each accepted/reset
sequence. It reports metadata-only timestamp tests separately from synthetic
analytical timing cases: only in the latter are angle samples evaluated at
perturbed acquisition times. Its synthetic timing results characterize one
20-degree, 5.5-rad/s sinusoid driven by the Trial 02 interval-jitter pattern;
they are not dynamic hardware validation or a production timing threshold.

ARM compile-only check uses the existing cached compiler (no PlatformIO or
package operations):

```powershell
$cc = "$env:USERPROFILE\.platformio\packages\toolchain-gccarmnoneeabi\bin\arm-none-eabi-gcc.exe"
$cc -std=gnu11 -Os -Wall -Wextra -Werror -ffunction-sections -fdata-sections -mcpu=cortex-m4 -mthumb -mfpu=fpv4-sp-d16 -mfloat-abi=hard -I lib\adaptive_pll\src -c lib\adaptive_pll\src\adaptive_pll.c -o $env:TEMP\adaptive_pll.o
```

Compilation and host replay do not establish target execution time, runtime
integration safety, or dynamic hardware accuracy.
