# Adaptive Fourier production shadow

The current `nucleo_g474re` source identifies itself as
`stage10.4-v80-locked`. It contains a physical STEP/DIR backend, but
the commissioning gate remains locked and cannot be released by a terminal
command. The firmware commands the servo latch open at startup. Keep all
actuators isolated for software verification; serial `stop` is not an
independent emergency stop.

## Motor power interruption and restart

The operator reports an installed, independent interruption of TB6600 driver
power: the STM32 remains USB-powered, and driver power returns immediately
when the emergency stop is released. The operator also reports PA6/D12
monitoring is connected and passed on-target checks. Separately, the carriage
is reported to descend slowly under gravity after driver power loss, with a
bottom rail stop preventing further travel. These are operator-reported
observations, not measurements independently available in this repository.
The operator further reports that Roman, the laboratory engineer, and
Prof. Itzik Bucher reviewed and approved this E-stop configuration, including
immediate power restoration and passive descent to the bottom stop, and
indicated no E-stop hardware modification was necessary for this workbench.
This is operator-reported approval, not independently authenticated
certification. Record the approved configuration, conditions, and evidence
before extending it to a different arrangement or operating envelope.

PA6 uses an internal pull-up: LOW means the NC contact is closed; HIGH means
the contact is open or disconnected. A trip latches in the EXTI path, clears
pending plans, disables TIM6/TIM7 and their pending update events, releases
STEP, drops timer ownership, invalidates home, and cancels physical
authorization. Active virtual Fourier sessions record `source=estop` and
`code=6`; an earlier genuine scheduler fault remains the first-fault record.
The fault starts latched after reset. Releasing the button does not clear it.
`estop ack` requires a released input and no pending event; acknowledgement
does not restore home, resume a session, or authorize motion.

PA6 is **software monitoring**, not driver-power feedback: it cannot prove the
driver supply is off or detect a short to ground, welded contact, or MCU
failure. The separately reported power interrupter is the independent
mechanism that removes driver power. Since power returns immediately on
release, the no-restart behavior depends on the MCU having latched the PA6
event; the locked firmware additionally requires fresh explicit commands and
home remains invalid. The physical Adaptive Fourier backend remains locked.
The lock does not disable legacy motion commands, so keep actuators isolated
during software tests.

Confirm the reported approval covers the as-built power-switching device and
its load, the credible carriage/load and motion envelope, and immediate power
restoration. The switch's component and DC/inrush/inductive ratings are not
identified in this record; do not infer a DC rating from the button's stated
5 A rating when its DC voltage rating is unspecified. Physical travel, usable
stroke, velocity, acceleration, limit-switch response, STEP/DIR polarity/timing,
and combined controller/interrupt timing remain subject to verification.

### Non-actuating PA6 monitor check

For non-actuating checks, keep the physical backend locked and isolate all
actuators, including the servo latch; securely support the carriage. The
operator reports that pressing the emergency stop independently removes
TB6600 power, but these terminal checks do not test its switching capacity or
carriage retention.

Using the `nucleo_g474re` environment, use VS Code's PlatformIO **Build**
button, then its **Upload** button manually. Connect PuTTY at 115200 baud,
8-N-1, no flow control. The startup identity must be
`stage10.2-estop-session-locked`. This build starts latched even if the button
is released. With the button released, send:

```
estop status
estop ack
estop status
```

The first status reports `input=released latched=1 home=0`; acknowledgement
reports `estop acknowledged: home required; explicit restart required`, and
the second status reports `input=released latched=0 home=0`. Each status also prints the non-actuating
firmware inhibit fields: `step_active`, `tim6_cen`, `tim7_cen`, timer `owner`,
`af_authorized`, `af_requested`, and `pending_plans`. After acknowledgement
expect `step_active=0`, both timer enables and authorization/request flags zero,
and `pending_plans=0`. These are MCU state/pin readings, not driver-power
feedback or measured carriage position. `pending_plans` counts valid buffer
flags, not just unexpired plans; during an active session one of those buffers
can contain an expired plan. Both flags must be zero after a session stops or
exits. An
`estop latched` event may also be printed while the pending stop is serviced.

Press and hold the button, then send `estop status` and `estop ack`. Expect
`input=open latched=1 home=0` and `estop ack rejected: input open or event
pending`. Release the button: status must show `input=released latched=1
home=0`. Send `estop ack`; the acknowledgement above must appear and status
must then show `latched=0 home=0`. Releasing alone must never clear the latch.

To check an open circuit, power down the STM32 before disconnecting the PA6
signal wire. Power it back up with the wire open: `estop status` must show
`input=open latched=1 home=0`, and `estop ack` must be rejected. Power down
again before restoring the wiring. Finally, start the MCU with the button
pressed and confirm the same open/latched status and rejected acknowledgement.
After releasing it, acknowledge explicitly and verify `home=0`.

After a virtual-live E-stop, use `af vfault`, `af vreport`, `af status`, and
`estop status`. Expected first-fault output is `source=estop code=6` if E-stop
was the first cause; the virtual report must be terminated and counts must
remain unchanged on repeated reports after release. Then acknowledge only
with the button released; expect `home=0`, `motion_authorized=0`, and no
automatic restart. A pre-existing scheduler fault must not be overwritten.
These checks do not prove driver-terminal signal quality, switching-device
rating, or safe carriage descent.

For the focused target regression of this newer build, use the isolated
virtual-live setup below. After `af arm` and observed virtual operation, press
E-stop, then send:

```
estop status
af vfault
af vreport
```

Expect a latched open input, `source=estop code=6` if no earlier fault,
`end=3`, and zero timer enables, authorization and pending plans. Release
E-stop; repeat `estop status` and `af vreport`, and verify no automatic
restart and unchanged virtual counts. Then:

```
estop ack
estop status
af status
af vexit
```

Send an empty line after `af vexit`; `home=0` and `motion_authorized=0` must
remain. An active synthetic `af vtest` interrupted during its one-second run
must likewise report `end=3`, `source=estop code=6` and allow `af vexit` after
the stop. These checks do not require homing or powered actuators.

Use PuTTY at 115200 baud, 8-N-1, with no flow control. With the pendulum
stationary, run `zero`. Configuration is changed while shadow is idle:

```
live 0
af lp5
af target 40
af stroke 7.5
af duration 15
af shadow 1
af trace 1
```

For a stationary check, run `af start`, wait about 10 seconds, then `af stop`
and `af diag`. Acquisition can continue indefinitely until stopped or faulted;
the configured duration does not start at `af start`.

For a passive free-swing check, start shadow with `af start`, allow the isolated
pendulum to swing, and inspect trace rows or `af status` until `lifecycle=ready` and
`pll_valid=1`. Send `af arm`; the configured duration starts at that command.
The output is still non-actuating. After termination run `af diag`. To stop
early, use `af stop`.

`af trace 1` produces a separate, optional 10 Hz row:

```
af_sample,index,time_us,angle_deg,phase_rad,frequency_rad_s,amplitude_deg,scale,rho,raw_mm,pll_valid,protection,lifecycle
```

The row is diagnostic, not a motion-authorized command. `af trace 0` disables
it without changing `live` or `record`. Counters and timing are reset at each
successful `af start`; UART errors are cumulative since boot. `af diag` reports
mean and maximum controller and complete update durations, maximum absolute
sampling jitter, minimum/maximum actual intervals, maximum sample-start
lateness, missed slots, deadline exceedances, sensor and timing
rejections, valid PLL samples and trace drops. The complete update includes
sensor acquisition, controller execution and trace formatting/queueing; it does
not include unrelated work between updates or UART transmission after enqueue.
The `af_timing` build identifier matches the startup banner. The `af_diag`
field `commanded_position_mm` replaces `actual_position_mm`; it is calculated
from commanded steps and is not a measured physical position.
Any rejected measurement, schedule discontinuity or deadline exceedance faults
the shadow run; low-amplitude protection inhibits an armed run. A fault or
inhibit remains latched after `af stop`: resolve the cause, then issue
`af rearm` followed by an explicit `af start` and, after acquisition, `af arm`.

During acquisition or an armed run, `af status` reports the lifecycle and
safety flags without floating-point formatting. `af diag` captures one
snapshot and acknowledges it immediately; the full report is formatted only
after shadow stops, terminates or faults. A second request is rejected while a
snapshot is pending. The deferred report describes the request-time state, not
the later termination or fault. After it is printed, send `af diag` again for
final counters and the post-fault code. `af config` is similarly deferred
while active. `af stop` remains available throughout.

The scheduler is serviced before serial commands, with a 250 us foreground
admission margin and at most one received character processed per active-loop
pass. This is a conservative software guard, not a measured worst-case
execution-time guarantee. Active shadow rejects unrelated commands and
configuration changes; `af start` rejects active legacy live/record telemetry
or a pending report. Trace formatting and interrupts still consume time.

The firmware configures nominal 160 MHz HSI-derived PLL, range-1 boost and four
flash wait states, checks the clock and FPU configuration, and reinitializes
SysTick. A startup clock check failure halts before actuator initialization and
lights LD2. USART2 and I2C1 use HSI16; TIM2, TIM6, TIM7 and TIM8 derive their
nominal 1 MHz timer clocks from their APB clocks. Actual oscillator frequency,
board supply and temperature must meet the assumptions in
[the clock envelope](../validation/stage8c/CANDIDATE_C_160_READINESS.md).
`af diag` reports register-derived clocks, not independently measured frequency.
The legacy speed ramp now advances at most once per 10 ms instead of once per
main-loop iteration; delayed iterations do not catch up with a speed jump.

The old 16 MHz observations with 61–62 us jitter exceeded the unchanged
provisional +/-60 us PLL interval tolerance, resulting in `fault=7`. They do
not identify the exact source of the jitter. The scheduler uses actual sensor
read-start timestamps and rejects rather than conceals late samples. UART now
receives using circular DMA; after an RX discontinuity the current command is
discarded through a line ending. If the line ending was also lost, send an
empty line before reissuing the command. UART traffic, command parsing and
interrupts still contend with sampling; check for faults after commands.

The operator reported successful Stage 9.2B stationary and passive free-swing
tests; the logs were not available locally for independent review. Those tests
do not establish a timing budget with motor interrupts or validate STEP/DIR
pulses, acceleration, servo PWM, homing, timeouts or interlock response.

The operator reports that a 15-second armed virtual LP5 experiment completed on
`stage10.2-plan-cleanup-locked`: 2,999 armed samples, 306,489 virtual ticks,
62,416 virtual edges, no virtual fault, and zero missed slots, deadline,
sensor or timing rejections. Maximum integrated update was 3,152.9 us and
maximum virtual interrupt was 8.19 us. Both before and after `af vexit`,
`pending_plans=0`, timers were stopped, and physical authorization was zero.
These are operator-reported target results; the full raw log was not supplied
here and they do not prove physical timing or worst-case behavior.

The operator reports that E-stop cancellation on the preceding
`stage10.2-estop-cancel-locked` target build produced `source=estop code=6`
with no restart after release. The plan-cleanup build passed host E-stop tests.
Active virtual E-stop behavior on the current session-fix build has not yet
been reported.
The current record also lacks independently verified physical travel and motion
limits, driver-terminal STEP/DIR timing, and combined physical interrupt timing.
Physical commissioning remains blocked pending the physical acceptance items
and review of the evidence.

## Physical motion readiness: NO-GO

The physical STEP/DIR backend is implemented behind the flash commissioning
lock and shares the constrained planner and event-timed scheduler with the
virtual path. The displayed step count is commanded position, not measured
carriage position. The legacy V2 timer path is not used for Fourier output.
The physical backend's host-mocked results and the operator-reported virtual
results are not physical-motion validation. No terminal command releases the
lock. Existing legacy motion commands are not covered by that Fourier lock.

## Stage 10 disconnected replay

The Stage 10 additions described in this section are host-only validation,
not a production trajectory integration. `af motion` remains rejected.
Isolated AF trajectory verification on the STM32 and physical motion are both
**NO-GO**. Stage 10.1 adds the diagnostic-only live virtual path described below.

The host test replays the angles and actual timestamps from the measurement
window in `adaptive_pll_D2PUEW3XZXYOE5B7_dynamic02.bin` through the production
Practical AF controller, then into the existing disconnected V4 continuous
trajectory model. It checks the raw BIN hash, measurement-window provenance,
sequence and timestamp continuity, and agreement with the decoded CSV. The
recorded diagnostic firmware identified itself as `D2PUEW3XZXYOE5B7`; this is
an older passive recording, not either Stage 9.2B trial. The measurement-window
report found no detected loss, while the whole capture has 13 unsynchronized
bytes before that window. Firmware identifiers are self-reported, not
cryptographic attestation. The model advances at an ideal 5 ms; it does not
model target interrupt latency or physical motor behavior.

For illustration only, the trajectory model uses a +/-7.5 mm envelope,
125 mm/s maximum speed, 2000 mm/s^2 maximum acceleration, and 40 steps/mm.
These are not approved physical limits. On 5,456 armed samples (27.28 s), the
modeled position peaked at 7.348 mm, segment velocity at 122.263 mm/s and
segment acceleration at 2000 mm/s^2. The 15 s modeled tracking error was
1.752 mm RMS and 3.943 mm maximum; over the available 27.28 s it was 1.852 mm
RMS and 4.046 mm maximum. The full-window unnormalized cross-correlation
estimated a 25 ms lag at 5 ms resolution. These are commanded continuous-model
results, not measured carriage tracking or proof of pumping effectiveness.
There is not enough recorded armed input for independent 30 s or 60 s runs;
none was synthesized or repeated to fill the gap.

The pulse checker examines ideal step crossings with illustrative 5 us high,
5 us low, 5 us direction hold after STEP falls, and 10 us direction setup. It
found no violations in this particular recording (minimum ideal edge gap
204.676 us), but rejects the existing synthetic reversal counterexample
(6.325 us between opposite-direction edges). It does not schedule pulses or establish
first-edge setup, interrupt latency, GPIO behavior, or driver-terminal timing.
The PUFEIDE TB6600 module's actual timing and polarity requirements remain
unverified; bare TB6600HG specifications are not module specifications.

The separate host stop-policy model distinguishes normal braking, latched
fault braking and a request for independent safety action. It rejects new
commands after stopping and requests safety action if the modeled braking
endpoint is outside its envelope or the caller reports untrustworthy braking.
Limit, E-stop, watchdog and timing-source failures take priority in the model.
This tests policy logic only: a software state is not an implemented
independent safety chain, and the production firmware has not acquired these
motion-braking or UART authorization protections.

The carriage is vertical. Removing stepper power may remove holding torque and
allow descent. Before designing or testing a physical motion path, obtain
reviewed usable travel and margins, speed and acceleration limits, module
interface timing and polarity, a suitable load-retention and stopping design,
and an independently verified E-stop, watchdog and supervisory chain. A prior
5,217-step homing span and 40 steps/mm are commanded-step observations, not
proof of usable physical travel or holding safety.

Run the disconnected checks with:

```
python -m pytest -q -s validation\stage8c\test_stage10_replay.py
```

For the unchanged non-actuating shadow firmware, select the existing
`nucleo_g474re` PlatformIO environment and use VS Code's Build button. Upload
only after independently isolating all applicable actuators; use the standard
Upload button manually. To repeat a passive shadow test in PuTTY:

```
zero
live 0
af lp5
af target 40
af stroke 7.5
af duration 15
af shadow 1
af trace 1
af start
```

Wait for `af status` to show `lifecycle=ready` and `pll_valid=1`, then send
`af arm`. Use `af stop` to stop early and `af diag` after termination. These
are shadow-only commands, not isolated STEP/DIR measurement commands.

## Stage 10.1 live and synthetic TIM6 diagnostics

The same build supports `af vtest` (synthetic) and `af vlive` (live shadow).
Live armed Fourier output is fed through the V4 continuous trajectory and a
one-period-ahead plan to a GPIO-free virtual STEP/DIR scheduler. TIM6 is
reserved by a separate diagnostic owner; no physical step or direction pins
are driven by this path. This is not a physical trajectory implementation or
an actuator interlock. Legacy commands remain available after the session.
The virtual session rechecks timer ownership and timer activity with
interrupts masked before reserving TIM6; this does not authorize or implement
any physical Adaptive Fourier motion.
Live initialization prints `virtual live initializing` followed by
`virtual live prepared` on success. A stale TIM6 pending interrupt is cleared
before reservation, and an interrupt received before the live timer starts is
ignored. The console retains echo and a prompt during a live virtual session;
this does not alter legacy-motion or synthetic-test console behavior.

The design uses 40 steps/mm, a 5 ms plan, at most 80 mm/s, 2000 mm/s^2
and the configured stroke (at most +/-15 mm). The provisional minimum virtual
step period is 200 us. The live planner applies a lower speed ceiling for
sufficiently long configured pulse periods. The virtual TIM6
owner uses one-shot event timing for a pending STEP fall and the next eligible
rising-edge time, with a maximum nominal 50 us polling interval; the synthetic
test still uses 50 us. Actual interrupt latency can lower achievable throughput,
and timing and processor load must be measured on target. The two-step tracking
fault threshold is unchanged; the diagnostic faults rather than emits catch-up
pulses. It also faults for a late tick, stale plan, invalid input or out-of-stroke
trajectory. Operator stop and shadow faults request bounded
virtual braking while the trajectory and timing remain trustworthy; a timing
or trajectory failure stops the virtual edge stream. Nothing here guarantees
physical braking, load retention, or safe operation of a real driver.

The `af vtime` parameters are provisional simulation values, **not approved
driver requirements**. STEP high, STEP low, DIR setup and DIR hold default to
5/5/10/5 us. Up to 12 timestamped virtual decisions are retained. The live
`af vreport` includes actual 5 ms sampled tracking errors, finite-difference
peaks, planned velocity/acceleration peaks and residuals. `plan_a_mm_s2`
describes the continuous plan; `step_a` is a finite difference of quantized
5 ms samples and is not measured physical acceleration. Its phase and
harmonic ratios are PLL-synchronous estimates, affected by nonstationarity
and spectral leakage; a missing fundamental is reported as unavailable. The
virtual position snapshot can be up to one timer interval old. `virtual_irq`
measures the diagnostic ISR body, excluding interrupt dispatch/return and
early-stop paths. The complete update time in `af diag` includes virtual
interrupts that preempt it; do not add the two measurements.

After a fault and virtual stop, `af vfault` reports the first captured source,
virtual code, timestamp, tick interval, command age, plan index, desired and
commanded steps, last virtual edges and continuous trajectory state. Timestamps
are 32-bit TIM2 microseconds; plan index 4294967295 means no plan was selected.
For `source=shadow`, `detail` contains the lifecycle in its upper 16 bits and
the adaptive PLL input status in its lower 16 bits; for `source=uart`, detail
bits 0, 1 and 2 indicate the overflow flag, a new RX overflow, and a UART error.
For publish failures, detail is the attempted plan index. `virtual_test fault=4`
is a virtual position error, caused either by a tracking error greater than two
steps (`source=step_scheduler`) or an out-of-stroke braking reference
(`source=brake_stroke`). In contrast, `af_counts fault=4` is the generic
adaptive PLL input-rejected status and does not by itself identify the cause.
The snapshot records the first observed cause, not necessarily every later fault.

After securing the vertical load against descent and independently isolating
all applicable actuators, review the procedure before an isolated target test.
At 115200 baud, 8-N-1, no flow control, configure while stationary:

```
live 0
zero
af lp5
af target 40
af stroke 7.5
af duration 15
af shadow 1
af trace 0
af vtime 5 5 10 5
af vtest
```

After one second send `af vreport`, then `af vexit` and an empty line. For the
live idle-console check, enter `af vlive`, confirm both initialization messages
and the prompt, then enter `af status`, `af vexit` and an empty line. Repeat
the idle-console check before the passive free-swing diagnostic:

```
af vlive
af start
```

Start the isolated pendulum swinging and use `af status` until it reports
`lifecycle=ready` and `pll_valid=1`, then send `af arm`. The 15-second
experiment begins at arm. Send `af stop` for an early stop. Once stopped and
virtual braking has finished, send `af diag`, wait for its output, then send
`af vreport`, `af vfault`, and `af vedges`, waiting for each report. Finally
send `af vexit` and an empty
line. Exiting discards buffered input; the empty line clears that discard
state. Following a stop or fault, exit and explicitly start a new session.
`virtual_test end=1` is synthetic completion, `end=2` normal stop and `end=3`
fault. Edge codes are 1=positive DIR, 2=negative DIR, 3=STEP rise, 4=STEP fall.
These are decisions, not physical transitions. No target timing has yet been
measured for this combined build.

## Inhibited calibrated-motion check

`af pcheck` exercises the existing live virtual planner and TIM6 scheduler,
starting at the legacy commanded position and applying the legacy motor
direction sign. It does **not** authorize or exercise the physical backend.
Its virtual edges do not drive those GPIO pins,
and `simulated_motor_steps` is neither a physical command nor a measured
carriage position. Legacy motion and homing remain separate.

The check requires an existing valid home, 40 steps/mm, a stroke no greater
than 15 mm, enough calibrated travel for that stroke plus the existing
2 mm margin at each end, a commanded position within the stroke, both
switches inactive, and the same timer and fault interlocks as `af vlive`.
Do not perform homing merely to run this check while actuators are isolated;
if a valid home is unavailable, use `af vlive` instead. A stored commanded
position or switch reading does not independently prove physical position,
travel or switch operation.

While the virtual timer runs, either limit switch, loss of homing, a changed
calibration, changed commanded position or a closed-loop fault stops the
virtual edge stream and latches `source=physical_interlock`. Its detail bits
are 1=upper switch, 2=lower switch, 4=homing/calibration/commanded-position
change and 8=closed-loop fault. Other live faults and first-fault reporting
remain unchanged. This check is not an actuator inhibit or an emergency stop.

After independently securing the load and isolating actuators, configure the
sensor and shadow parameters as above, replace `af vlive` with `af pcheck`,
and use the same `af start`, readiness check, `af arm`, report and `af vexit`
sequence. `af vreport` includes `physical_check authorized=0`, the simulated
motor steps, the initial legacy commanded steps and `gpio_edges=0` for this
diagnostic path. An isolated logic analyser may confirm that no STEP/DIR edges
occur during the diagnostic; no command in this build authorizes an isolated
physical STEP/DIR output test. Target interrupt timing for `af pcheck` has not
been measured.

## Locked physical backend

The candidate physical owner shares the live planner and event-timed scheduler.
It maps virtual direction through the legacy command sign, writes the existing
STEP/DIR pins and updates the legacy **commanded** step count on STEP assertion.
The continuous plan is limited to 80 mm/s and 2000 mm/s^2; physical
quantization is kept inside the configured stroke. These are not verified
physical motion limits or measurements. The existing Auto-Resonance V2 path is
unchanged: its speed reset at reversal and arrival is not used by this backend.

The timing configured by `af vtime` applies to the shared scheduler; default
5/5/10/5 us high/low/setup/hold values remain provisional and are not approved
TB6600 module requirements. `SHIFTER_NON_INVERTED` configures the existing GPIO
polarity at build time; its setting must be independently checked at the driver.
Physical edge timestamps are read after the GPIO write to conservatively enforce
the next minimum interval. Target interrupt latency, signal timing at the driver,
and the complete 5 ms workload have not been measured for this backend.

At 115200 baud, the locked-interface check is:

```
af mode physical
af authorize
af status
af mode shadow
```

`af authorize` must be rejected and `af status` must show
`authorized=0 commissioning_locked=1`. No terminal command or software-only
authorization bypass can release this build's flash-resident commissioning lock.
The implemented lifecycle requires separate physical selection, authorization,
`af start` for acquisition and `af arm` after a valid PLL; the last two cannot
activate the physical path while this lock is present. Any configuration change,
stop, fault or completion revokes excitation authorization. During a normal
controlled stop or a recoverable controller fault, `braking=1` means only
bounded braking is being scheduled; no new excitation plans are accepted.
Limit, timing, trajectory or safety-interlock faults instead cut the pulse stream
immediately, which cannot guarantee bounded physical deceleration.

The physical owner uses the calibrated travel, 2 mm margins, homing, commanded
position, switches, sensor safety and existing fault latch. The shared geometry
check now runs before accepting authorization, during idle authorization service,
and before and during timer reservation. It rejects nonfinite or invalid stroke,
wrong calibration, a stroke outside usable travel, and a commanded position
outside the requested stroke. A rejected fresh authorization clears any prior
one. These are commanded-position and firmware-policy checks, not independent
verification of physical position or approved driver limits. The actual production
flash gate remains locked, including in a separate source-extracted host check;
physical backend lifecycle tests still substitute a mock gate. `af vfault` retains
the first virtual/physical fault; `source=physical_interlock` detail bits include
1=upper limit, 2=lower limit, 4=homing/calibration/position change, 8=existing
motion fault, 16=authorization/sensor/output interlock, 32=inconsistent edge
state, 64=legacy safety/stop-path interruption and 128=expired plan.
`af vreport` reports `physical_backend` commanded steps and `physical_irq`
execution times after a physical session; these are not independently measured
carriage motion. `af diag` complete update timing includes preempting TIM6 work.

No isolated physical-output verification command is available in this locked
build. Before a separately reviewed firmware can permit isolated STEP/DIR
verification, establish and verify test isolation and vertical-load retention.
Driver-terminal timing and polarity can then be checked with the driver safely
unable to move the mechanism. Before supervised motion, verify the external
inhibit/restart arrangement, calibrated usable travel, physical velocity and
acceleration limits, isolated signals and combined timing. Agree the measurement
method with the lab engineer; MCU timer capture is only a candidate and does not
by itself prove electrical isolation or driver-terminal signal levels. Do not remove the
commissioning lock as a software-only substitute for those prerequisites.

### Input-capture feasibility

The production firmware uses TIM2 for the microsecond timebase, TIM6 for the
trajectory scheduler, TIM7 for manual stepping and TIM8 for latch PWM.
TIM4 is not configured in the production source. The installed STM32G474RE
package pin map lists PB6 as TIM4_CH1 and PB7 as TIM4_CH2 (AF2); neither is
assigned in production firmware. This is only a software pin-map candidate:
physical connections, board revision, alternate functions, voltage levels,
and DMA-channel availability still require verification.

A separately implemented capture could timestamp STEP and DIR transitions and
report pulse widths, periods, direction setup/hold, and edge counts. DMA could
reduce interrupt load, but the implementation must detect timer overcapture,
DMA errors/buffer overflow, counter wrap ambiguity and unknown initial signal
state. Shared-clock captures are not independent clock calibration. MCU input
capture does not establish driver-terminal voltage, slew, ringing, loading,
electrical isolation, or physical motion safety. The current firmware has no
such capture, no verified isolated-output generator, and no command that
performs this measurement. Do not connect test wiring or issue physical motion
commands on the basis of this candidate alone.

For the archived input, ideal 50 us host replay with the agreed 127.324 mm/s
upper limit and 2000 mm/s^2 gave 1.852 mm RMS / 4.046 mm maximum continuous
error versus raw; quantized versus continuous error was 0.00783 mm RMS /
0.01806 mm maximum. Raw 5 ms finite differences reached 158.745 mm/s and
3535.786 mm/s^2, exceeding the respective limits in 749 and 1115 samples.
These results support constraint-induced tracking error rather than step
quantization as its dominant source; they do not prove a unique cause or
physical performance. The replay peaked at 122.262 mm/s, below both the
agreed and the diagnostic's nominal 125 mm/s ceilings. The separate ideal
6.325 us reversal counterexample became a 20 us virtual gap with a provisional
20 us period and 1 us host ticks, not with the production 50 us tick.

### E-stop interlock at authorization, timer reservation and plan publication

The commissioning lock remains unchanged. This revision closes a software race
window between the entry-time E-stop check and the interrupt-protected timer
reservation, plan publication, or authorization assignment. It checks the
input/latch again at each commit point. The targeted host tests inject an
E-stop latch just before each critical section. These are mocked tests, not
physical stop measurements. The firmware identity is
`stage10.2-estop-reservation-locked`. No GPIO output test or new commissioning
unlock is provided. The earlier operator-reported approvals and full-duration
virtual validation remain applicable as historical evidence, not verification
of the new firmware or of driver-terminal waveforms.

### Commissioning stroke profile

The baseline `nucleo_g474re` environment remains the default and is flash-locked.
The separate opt-in `nucleo_g474re_af_lowstroke` environment uses the same source
and preserves default shadow mode, explicit authorization/start/arm, travel
checks, E-stop latch, and normal braking. It permits a stroke setting greater
than zero and at most 15 mm, 15 s duration, and 5/5/10/5 us STEP/DIR timing
with a 200 us minimum period. Stroke is the one-sided amplitude: 15 mm permits
commands from -15 to +15 mm. Calibrated travel must accommodate the amplitude
and the 2 mm margin at each end, requiring at least 34 mm for a 15 mm setting.
The planner ceilings are 80 mm/s and 2000 mm/s^2. The 80 mm/s ceiling was
chosen to provide scheduling margin after an observed tracking fault; its
effectiveness and physical motion limits have not been verified on hardware.
Physical authorization and reservation require an already-valid home and
commanded center (zero steps). Set the desired amplitude with `af stroke <mm>`
before selecting and authorizing physical mode. No serial command unlocks the
default build or widens the 15 mm cap.
Earlier reported approvals concerned the original 0.5 mm commissioning profile;
they do not establish approval of the expanded range. This is not independent
measurement of waveform quality, carriage position, stopping performance or
hardware safety. Target compilation and independent isolated-output verification
are not established by host tests. The default firmware and commissioning
candidate have different identities; the latter must not be used for motion
before the responsible laboratory supervisor reviews the build and the actual
first-motion procedure, including the hardware stop and restart response.

### Physical session console messages

The commissioning build identifies itself as `stage10.4-v80-commissioning`.
Physical start awaits explicit arm. An accepted physical arm warns that the
pivot may move immediately. In status, `shadow=0` during a physical session
describes output routing. The same convention applies to `af config`.
The internal calculation engine is shared by both routes. Check the separate
`af_physical` authorization and braking flags. A stop request may be followed
by braking. Session exit and timer state do not measure carriage motion.
Legacy virtual_* report keys are retained for data analysis. The physical_backend
record identifies physical output. No timing, authorization or motion limits changed.

### AS5600 pre-arm recovery

Before arm,
a failed AS5600 transaction with a valid zero and valid timing clears the
estimate and request. The next scheduled 5 ms slot attempts a fresh read.
The third consecutive failure faults. Separated failures remain counted for
diagnostics but no longer cause a fault solely due to their cumulative count.
No blocking bus clear, old-angle substitution or automatic arming occurs.
Wait for ready and pll_valid=1 again before explicit arm. A recovered read
alone does not establish lock. Angle plausibility, invalid zero, timing and
armed feedback faults retain immediate rejection. Existing interlocks remain
independent. AF diagnostics after stop include af_recovery if applicable.
read_recoveries counts streaks followed by an accepted sample, pll_relocks
counts returns to a valid PLL, and limit_faults counts exhausted budgets.
These thresholds are engineering defaults, not measurements of bus reliability.
