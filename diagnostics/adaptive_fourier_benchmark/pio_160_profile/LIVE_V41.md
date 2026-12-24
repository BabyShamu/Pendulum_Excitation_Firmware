# V4.1 non-actuating diagnostic

Environment: `adaptive_fourier_live_160_v4_1_softfp`.
Identity: `adaptive_fourier_live_160_v4_1_lut`.
V4 remains the default environment; explicitly select V4.1 in the existing
PlatformIO Project Tasks sidebar for both Build and Upload.
Do not upload or connect an actuator automatically. Independently isolate
actuators during upload, reset, serial connection and all tests. This diagnostic
does not authorize physical pivot motion.

The source generator derives V4.1 from the unchanged V4 and excitation-scaling
sources and fails the build if expected source patterns change. At startup it
initializes two binary32 tables (5,160 bytes) with the target `sinf` and `cosf`
on the original 129-point grid and five harmonics. The same binary32 phase
expressions are used. Constraint equations, interpolation correction and
margins are unchanged. The tables replace 1,290 trigonometric evaluations per
valid scaling call. Initialization is outside all test timing; `LUT,0,cycles`
confirms completion. Nonzero initialization status halts command processing.

The V4.1 executable uses the V4 compile flags (`-Os`, strict FP,
`-mfpu=fpv4-sp-d16`, `-mfloat-abi=softfp`) and nominal 160 MHz clock setup.
The map shows that V4 and V4.1 link `thumb/v7e-m/nofp` libm, whose `sinf`
kernel uses software floating-point helpers. The earlier optimized profiling
image linked `thumb/v7e-m+fp/softfp` libm, whose kernel uses FPU instructions.
That difference is a plausible contributor to the V4 timing regression, not a
measured attribution: workload and instrumentation also differ. V4.1 retains
the V4 library to avoid an unvalidated simultaneous math-library change.
The clock is configured and checked in firmware; its actual timing remains a
target measurement.

## Results available before target measurement

The host comparison covered 10,204 MATLAB scaling fixtures, including 9,548
valid cases. Status, gain, bounds, limits and branch were byte-identical to
the original C scaling; existing MATLAB numerical screening gates passed.
Compared with MATLAB, the pre-existing near-tie fixture has one branch
difference and a gain difference of -5.96046e-8; three binary64-to-binary32
input gate differences also remain. None are new lookup differences.
Maximum positive `gain * bound - margin * limit` residuals in host binary64
arithmetic applied to the binary32 results were 8.36e-11 m, 6.39e-9 m/s,
4.16e-10 m and 1.15e-7 m/s², respectively; the lookup-minus-original
residual difference was zero. These are numerical model residuals, not
physical constraint measurements.

For all 3,000 host workload samples, complete outputs and controller states
matched the V4 reference byte-for-byte; 2,818 were valid. The existing
single-PLL bridge test passed, with host command hash `6CA6595F` and modeled
violation windows 0 stroke, 0 speed, 438 acceleration. Target libm and
interrupt behavior differ from the host, so the STM32 hash, timing and
numerical equivalence still require target verification.

PlatformIO reported 64,644 bytes flash and 8,600 bytes static RAM, plus
16 KiB stack reservation and 512 bytes heap reservation. The linker reports
the existing nano-libc unimplemented file-I/O stubs and an RWX LOAD segment.
No motor/stepper control symbols were found in the linked image. Source and
symbol inspection is not a substitute for independent actuator isolation.
An earlier invocation using a different PlatformIO Core replaced the SCons
package. This build used the existing PlatformIO Core 6.2.0 executable; no
packages were reinstalled or restored for V4.1.

## Operator procedure

1. In PlatformIO Project Tasks, select `adaptive_fourier_live_160_v4_1_softfp`
   and use its General > Build and, only after isolation, General > Upload.
   The standard bottom-bar actions follow the selected environment.
2. Connect PuTTY at 115200 baud, 8-N-1, no flow control. Capture the complete
   raw session. Require the V4.1 `INIT` identity and `LUT,0,...`.
3. Send `B`, wait for `BENCH`, `MODEL`, `NUM`, `STACK` and `CPEND`.
4. With the pendulum stationary, send `Z`; require `ZERO,1,...`.
   Send `S` for 2,000 stationary slots, then `F` for 6,000 freely swinging
   slots. Wait for `END`, `STACK`, all `CP` records and `CPEND` after each.
   `X` stops a live run; `?` displays help. `B` is synchronous and cannot
   be stopped with `X`.
5. Validate every CRC and sequence, check all error/drop counters, and retain
   raw cycle counts. Divide by 160,000 for milliseconds; compare full update
   maximum and missed/deadline counts against the 5 ms requirement.

Existing records, sensor zeroing, timing, UART integrity and model caveats are
specified in [LIVE_V4.md](LIVE_V4.md). The sampling period, invalid-sensor
handling and timing rejection policy are unchanged. Profiles add overhead to
the reported total times, so these are instrumented rather than bare timings.

After each `B`, `S`, or `F` run the added records are:

```
CP,id,count,max_cycles,sum_cycles_hex,CRC
CPEND,dropped_frames,uart_errors,format_errors,CRC
```

IDs 0 through 7 are PLL adapter, PLL bridge, scheduler, actuator compensation,
excitation scaling, amplitude regulator, Fourier command and low-amplitude
protection. The adapter runs the real PLL for live measurements; the bridge
returns its cached result. In the synthetic test the bridge runs the PLL and
the adapter count is zero. Counts include calls rejected early by a component.
Component timing includes interrupts occurring within the call but excludes
some wrapper bookkeeping; the full timed update includes profiling overhead.
Do not sum components as though they partition the full update. `CPEND` and
all eight distinct IDs must be present and CRC-valid; counters are cumulative
since boot. Missing records, nonzero errors, resets or invalid CRCs make the
capture incomplete.

No target run has been performed for V4.1; meeting 5 ms is not established.
