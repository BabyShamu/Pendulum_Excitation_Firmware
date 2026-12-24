# Adaptive Fourier production shadow

The `nucleo_g474re` build reports `stage9.2a-shadow`. It does not send Fourier
requests to the stepper. It is not an actuator interlock: independently isolate
the stepper, latch, magnet and any other applicable actuators before upload,
reset, serial connection and testing. The normal firmware commands the latch
open at startup. Serial `stop` is not an independently verified emergency stop.

Use PuTTY at 115200 baud, 8-N-1, with no flow control. With the pendulum
stationary, run `zero`. Configuration is changed while shadow is idle:

```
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
Any rejected measurement, schedule discontinuity or deadline exceedance faults
the shadow run; low-amplitude protection inhibits an armed run. A fault or
inhibit remains latched after `af stop`: resolve the cause, then issue
`af rearm` followed by an explicit `af start` and, after acquisition, `af arm`.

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

Production execution times, 5 ms compliance, UART reliability, sensor
behavior, DMA servicing latency and interrupt effects remain unverified until
measured on an independently isolated target. Do not treat V4.1 diagnostic
timing as a production measurement. The nominal timing calculations do not
validate actual STEP/DIR pulses, acceleration, servo PWM, homing, timeouts or
interlock response after the clock/compiler changes.

Physical commissioning remains blocked on a verified clock/timing budget,
motion-path travel and acceleration protections, STEP/DIR timing, stale-input
handling, independent actuator-inhibit and emergency-stop verification, and
supervised hardware commissioning.
