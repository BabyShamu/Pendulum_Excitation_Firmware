# Adaptive Fourier production shadow

The `nucleo_g474re` build reports `stage9.1-shadow`. It does not send Fourier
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

For a passive free-swing check, start shadow with `af start`, set the isolated
pendulum swinging, and inspect `af status` until `lifecycle=ready` and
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
sampling jitter, missed slots, deadline exceedances, sensor and timing
rejections, valid PLL samples and trace drops. The complete update includes
sensor acquisition, controller execution and trace formatting/queueing; it does
not include unrelated work between updates or UART transmission after enqueue.
Any rejected measurement, schedule discontinuity or deadline exceedance faults
the shadow run; low-amplitude protection inhibits an armed run. A fault or
inhibit remains latched after `af stop`: resolve the cause, then issue
`af rearm` followed by an explicit `af start` and, after acquisition, `af arm`.

The firmware uses the existing clock configuration; it does not switch to the
diagnostic's 160 MHz configuration. The production startup source uses the
STM32 reset HSI clock (nominally 16 MHz); PlatformIO's `F_CPU=170000000` is a
build definition, not a clock setup. `af diag` reports the clock calculated from
the actual RCC register configuration, the TIM2 input clock and timebase check.
Those are not independent frequency measurements. Production execution times,
5 ms compliance, UART reliability, sensor behavior and interrupt effects remain
unverified until measured on an independently isolated target. In particular,
the existing 16 MHz software-floating-point build may not meet the deadline.
Do not treat the V4.1 diagnostic timing as a production measurement.
Command parsing and status/diagnostic output also consume time and can disrupt
the schedule; check for a latched timing fault after issuing commands.

Physical commissioning remains blocked on a verified clock/timing budget,
motion-path travel and acceleration protections, STEP/DIR timing, stale-input
handling, independent actuator-inhibit and emergency-stop verification, and
supervised hardware commissioning.
