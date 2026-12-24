# Sensor-only adaptive Fourier diagnostic

Environment: `adaptive_fourier_live_160_v4_softfp` (default).
Self-reported identity: `adaptive_fourier_live_160_v4`.
This firmware has no actuator-control path. It is not approval for pivot motion.
Independently isolate all actuators through upload, startup, reset, serial
connection, testing and shutdown. Opening a serial port can reset a board.

In the existing VS Code folder, use PlatformIO > Project Tasks >
`adaptive_fourier_live_160_v4_softfp` > General > Build, then Upload only after
the operator has verified isolation. Upload is never automatic. Use PuTTY at
115200 baud, 8-N-1, no flow control. Commands are single letters; Enter is
optional. Commands are case-insensitive.

1. `B`: run the 3,000-sample synthetic workload. It may take substantially
   longer than 15 seconds because the held-response analysis is done separately
   after every timed controller call. Wait for `STACK`.
2. With the pendulum stationary, `Z`: capture the zero from one plausible
   sensor sample. Require `ZERO,1,...`; `ERR` is not a successful zero.
3. `S`: run 2,000 scheduled slots (nominally 10 seconds) stationary. Wait for
   `END` and `STACK`.
4. `F`: run 6,000 scheduled slots (nominally 30 seconds) with the freely
   swinging pendulum. Wait for `END` and `STACK`.
5. `X`: end a live run early; `?`: display commands. `X` does not interrupt
   the synchronous synthetic benchmark. Tests cannot start before zeroing.

Each transmitted ASCII record ends with `,CCCC`, the four-hex-digit
CRC-16/CCITT-FALSE of all preceding ASCII characters on that line (excluding
the comma before the CRC and CRLF). Capture the original serial output and
check each CRC and sequence; PuTTY does not validate them. Missing final
records, CRC errors, sequence gaps, any reported UART drop/error, or a reset
make the capture incomplete. Counters do not prove that the final record was
received.

`S` live records contain:

```
S,index,time_us_hex,theta_urad,phase_urad,frequency_urad_s,amplitude_urad,scaling_ppm,rho_ppm,command_um,measurement_valid,pll_valid,protection_stop,adapter_status,CRC
```

Time is a 64-bit hexadecimal microsecond timestamp since boot, taken just
before acquisition. Records are decimated by schedule index to approximately
50 Hz; acquisition, adapter checks, controller updates, and counters are
performed at every attempted 200 Hz slot. Missed slots are not fabricated.
Live settings are target 25 degrees, stroke 7.5 mm, mode 5, regulator enabled,
and low-amplitude protection enabled. The existing benchmark's regulator
configuration uses `ki = 0`, so its integral action is disabled. Invalid or
mistimed samples reset the downstream controller state and emit zero diagnostic
command. An invalid angle is reported as zero with `measurement_valid=0`; it
must not be interpreted as a measurement. `command_um` is the ungoverned
diagnostic waveform; a `protection_stop=1` flag does not erase it. No command
is sent to an actuator.

`BENCH,3000,valid,max_cycles,sum_cycles_hex,deadline_count,command_hash,CRC`
reports controller-only timing. The hash is FNV-1a over the little-endian
binary64 command-mm bytes for all 3,000 samples. `NUM` reports final phase,
frequency and amplitude in micro-units, scaling and rho in ppm, raw command
in nanometres and diagnostic command in micrometres. `MODEL` reports modeled
stroke, speed and acceleration violation-window counts, followed by peak
stroke in nm, peak speed in nm/s and peak acceleration in micrometres/s².
The model is evaluated outside the timed controller call, using the original
held-response equations; it is not measured motion.

`TIM` has four groups of `count,max_cycles,sum_cycles_hex`: sensor acquisition,
PLL adapter plus controller, telemetry formatting/queueing, and scheduled-update
work. Divide cycle counts by nominal 160 MHz; the mean is sum/count. Scheduled
update timing includes the scheduler call through telemetry enqueue and
interrupts that preempt that interval. UART interrupts outside that interval,
idle time and final summary transmission are not included. `END` fields are:

```
END,mode,slots,attempts,missed_slots,executed_deadline_misses,sensor_invalid,
timing_rejections,max_interval_jitter_us,max_lateness_us,dropped_frames,
uart_errors,rx_drops,controller_errors,dropped_bytes,CRC
```

The deadline test includes measured slot lateness plus scheduled-update cycles;
missed slots are counted separately. Jitter is relative to consecutive actual
read-start times, including gaps. UART and formatting counters are cumulative
since boot; other counters reset per live run. `STACK` reports the stack
watermark in bytes and formatting errors. Reset, clock, GPIO, IRQ, AS5600 and
timing behavior have not been verified on the target by the build alone.
