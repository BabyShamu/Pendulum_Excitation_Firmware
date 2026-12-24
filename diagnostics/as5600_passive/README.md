# AS5600 passive diagnostic

This is a standalone STM32Cube/PlatformIO project for sensor-only acquisition.
Its `platformio.ini` selects only the files in this directory's `src` folder.
It does not use production `src/main.c`, production motor or trajectory code,
the latch or magnet drivers, excitation controllers, homing, or release logic.
It configures only USART2, I2C1, and TIM2. It does not configure a motor, latch,
or magnet GPIO output.

This project is **not approved for physical use by this implementation task**.
The diagnostic binary and software boundary do not replace the independent
physical actuator isolation and lab approval required before connecting it to a
board. Opening a serial port can reset a Nucleo board; keep the approved
hardware inhibit in place during startup, reset, capture, and shutdown.

## Sensor behavior

- TIM2 is configured as a free-running 1 MHz timer. A software extension
  maintains a 64-bit local clock; on-wire timestamps are its low 32 bits in
  microseconds and wrap about every 71.58 minutes.
- The diagnostic-local `SysTick_Handler` calls `HAL_IncTick()` and
  `HAL_SYSTICK_IRQHandler()` for the STM32Cube HAL 1 ms timebase. The sampling
  schedule and measurement timestamps continue to use TIM2.
- The scheduler uses a 5,000 us nominal period and separate schedule-slot and
  read-attempt counters. A slot delayed by at least one full period is recorded
  as missed, with no fabricated measurement. The next due slot is not
  backfilled.
- Each attempted read records timestamps immediately before and after the
  blocking I2C operation. The read has a 3 ms timeout. Failed reads remain
  explicit records; the firmware does not repeat a previous value or silently
  reacquire.
- Raw angle is read from AS5600 register `0x0C`, masked to 12 bits. The
  circular plausibility rule rejects steps greater than 512 counts (45°),
  matching the existing firmware threshold. Rejected raw counts remain in the
  record and do not replace the last accepted count.
- The zero reference starts invalid. Sending the exact ASCII command `ZERO`
  requests capture from the next successful, plausible scheduled sample. That
  sample becomes the zero count and is recorded as `zero_captured` with a
  valid zero-degree measurement. This is a single-sample reference capture,
  not a mechanical alignment check or a calibrated zero-quality test.
- Invalid zero, I2C error/timeout, raw-range failure, plausibility rejection,
  and missed slot have distinct classifications. Missing angles are never
  replaced with zero.

## Binary protocol v1

All integers are little-endian. A frame is:

| Offset | Size | Field |
|---:|---:|---|
| 0 | 2 | Sync bytes `A5 5A` |
| 2 | 1 | Protocol version (`1`) |
| 3 | 1 | Frame type: session `1`, sample `2`, stats `3` |
| 4 | 2 | Payload byte length |
| 6 | N | Payload |
| 6+N | 2 | CRC-16/CCITT-FALSE over version through payload |

The maximum payload is 64 bytes. Sync bytes are not escaped; the decoder uses
the length and CRC to validate frames and scans for the next sync after damage.

**Sample payload (34 bytes; 42-byte encoded frame):**

| Field | Encoding |
|---|---|
| `schedule_index`, `attempt_index` | uint32 |
| `scheduled_time_us`, `read_start_time_us`, `read_end_time_us`, `tx_enqueue_time_us` | uint32 timer values |
| `raw_count`, `zero_count` | uint16 |
| flags | uint8: bit 0 attempted, bit 1 zero valid, bit 2 measurement valid |
| classification | uint8 |
| `angle_microdegrees` | int32, signed microdegrees |

For a missed slot, `attempt_index` is `0xFFFFFFFF`, the attempted flag is clear,
read timestamps are zero, raw count is `0xFFFF`, and angle is `INT32_MIN`.
For a failed attempted read, the attempted flag is set and the transaction
timestamps are retained, but raw count and angle use their missing sentinels.
Valid raw counts are 0–4095. The zero count is meaningful only when the zero
valid flag is set.

`tx_enqueue_time_us` marks when a sample frame is offered to the UART queue,
not the instant its final bit leaves the MCU. The stats payload (36 bytes; 44
byte frame) reports the last UART interrupt-transfer completion timer value,
completed byte count, dropped frames/bytes, UART errors, and cumulative sample
counters. That completion timestamp is per completed UART transfer chunk, not
per sample. The host capture sidecar records serial-read chunk offsets and
host monotonic read-completion timestamps; the decoder associates a frame with
the chunk containing its final byte. Host receipt time is not sensor time.

The session payload (36 bytes; 44 byte frame) reports nominal period, timer
resolution, UART baud, I2C timing register, initial zero state, 7-bit sensor
address, and a 16-byte build identifier. The initial zero state can be invalid;
subsequent sample records carry the current zero count and validity.

## UART capacity

The sample frame is exactly 42 bytes including the 6-byte header and 2-byte
CRC. At 200 sample frames/s this is 8,400 bytes/s. With 8-N-1 framing
(10 transmitted bits per byte), the sample stream requires 84,000 bit/s, or
**72.92%** of the configured 115,200 bit/s UART line. One 44-byte stats frame
per second adds 440 bit/s, for approximately **73.30%** steady-state line
utilization. The one session frame adds 440 bit once at startup. These
calculations include protocol and UART framing overhead but not host-side USB
behavior or bursts caused by queued data.

The 2,048-byte MCU TX ring has 2,047 usable bytes, about 0.24 seconds of sample
traffic at the nominal rate. Queue overflow is counted; sequence gaps and
periodic stats expose losses when later frames get through. There is no
retransmission or flow control.

## Host files and commands

The capture program writes the received bytes unchanged to a new `.bin` file.
It creates a `.bin.capture.json` sidecar with host capture metadata, UART
read-chunk receipt timestamps, the expected firmware identifier, the
associated manifest path and hash, the raw capture SHA-256, session and zero
outcomes, reset events, measurement byte boundaries and host monotonic times.
If no expected identifier is supplied, the capture utility uses the identifier
from the associated manifest. A valid matching manifest is required before
measurement. The sidecar marks a successful capture's provenance as pending
until decoded. The local source/configuration hash identifies local files; it
does not prove which image is running on a board.
The utility uses the existing `pyserial` dependency and does not add or install
packages.

From the repository root, only after the separate operator and lab-engineer
approval and physical-isolation checks below, use a new output name for each
capture:

```powershell
python diagnostics\as5600_passive\host\capture_serial.py COM6 captures\stationary_D1EJDQO6OYXLII33_trial02.bin --seconds 30 --zero-on-connect --session-timeout 30 --zero-timeout 5 --completion-timeout 0.1 --expected-firmware-id D1EJDQO6OYXLII33 --build-manifest diagnostics\as5600_passive\.pio\build\nucleo_g474re_as5600_passive\firmware.build-manifest.json
python diagnostics\as5600_passive\host\decode_capture.py captures\stationary_D1EJDQO6OYXLII33_trial02.bin --expected-firmware-id D1EJDQO6OYXLII33 --build-manifest diagnostics\as5600_passive\.pio\build\nucleo_g474re_as5600_passive\firmware.build-manifest.json
```

Confirm `COM6` is the approved port and choose a fresh trial
filename if that output or any derived output already exists. The capture
utility refuses to overwrite the raw file or sidecar; the decoder refuses to
overwrite the CSV or report. Both commands pin the expected candidate ID and
manifest explicitly. A matching identifier is self-reported by firmware and
is not cryptographic attestation.

The host preserves received bytes while waiting for a complete CRC-valid v1
session frame, checks its ID against the expected ID and validated manifest,
and only then sends `ZERO` when requested. It waits for a valid
`zero_captured` sample with a valid matching reference before starting the
measurement. Timeout, mismatch, interruption, or a later session frame stops
the capture as unverified. The host does not issue a reset command. It requests
inactive DTR/RTS before opening, but USB/serial drivers may still pulse control
lines and reset the board. Omit `--zero-on-connect` to skip requesting a zero
reference; do not assume the zero state of a running device is invalid.

The session, zero, and completion timeouts are configurable in seconds. A
positive `--seconds` is the requested measurement interval after the session
and, if requested, zero confirmation. `--seconds 0` runs until interrupted;
an interrupted capture is reported as incomplete. Session acquisition and
calibration data remain in the raw capture, but are marked pre-measurement.
Host timestamps and byte boundaries are based on serial-read chunk completion,
not the time a sensor measurement occurred.

The decoder leaves `.bin` and `.bin.capture.json` unchanged and writes:

- `.csv`: decoded sample rows, including raw and unwrapped MCU times, validity,
  classification, sequence status, and host receipt timestamp when available.
  Version-3 capture sidecars also add `capture_phase` to each sample.
- `.report.json`: input SHA-256, session/stats metadata, detected CRC/truncation
  issues, sequence gaps, duplicates, out-of-order records, and firmware
  provenance status/reasons.

No missing samples are reconstructed. CSV is derived only; the original binary
capture is the authoritative received byte stream.

At the measurement deadline, the host waits up to `--completion-timeout` for
an already-started frame to complete. Any bytes received remain in the raw
file. If a partial frame remains, the report records `boundary_incomplete` and
retains the trailing truncation issue; it does not declare that the frame began
after the deadline. The report's `measurement_integrity` separately evaluates
frames within the host byte boundaries. It cannot prove that no frames were
lost before the first or after the last received frame. Earlier protocol-v1
captures and version-2 sidecars remain readable without invented boundaries.

## Supervised stationary capture checklist

This is a procedure for review, not authorization to perform a measurement.
Physical measurement requires separate operator approval and lab-engineer
approval for the specific setup.

### Before connecting

1. Independently verify physical isolation of the motor, latch, and
   electromagnet, and keep that isolation in place through board startup,
   serial-port opening/reset, capture, and shutdown. A software stop command,
   diagnostic firmware boundary, or absence of observed motion is not proof of
   physical isolation.
2. Confirm the board is connected only for passive sensor observation and that
   the pendulum/sensor is stationary and mechanically secure. Stop and follow
   the lab safety procedure if any unexpected movement or actuator response
   occurs.
3. Confirm the candidate manifest is present beside its ELF/BIN and has the
   firmware ID `D1EJDQO6OYXLII33`. The manifest recorded SHA-256 is
   `6943b385de11cf3b0e3e6961f850a0795eacb6618c2d52736b966fb5cfefea42`.
   The capture command pins both this expected ID and the manifest path; this
   checks provenance records, not the physical image by attestation.
4. Select a new capture filename. The example above uses `trial02`; use a new
   trial suffix for every subsequent attempt rather than overwriting evidence.

### Capture and decode

1. Run the capture command above. Keep the approved inhibit in place: opening
   `COM6` or pressing reset can restart the Nucleo. When the terminal displays
   `Waiting for session frame`, manually press the STM32 reset button if the
   session has not arrived, within the configured session timeout. Do not
   reset again during acquisition.
2. Confirm the terminal displays `Session acquired: firmware ID
   D1EJDQO6OYXLII33 matches manifest.`, followed by `ZERO sent`,
   `Zero calibration confirmed (zero_captured).`, and `Measurement started.`
   The requested 30 seconds begins at that last message, after zero
   confirmation and a host frame boundary. A timeout, mismatch, or unexpected
   reset leaves the capture unverified; preserve its files and stop.
3. Run the decoder command against that exact `.bin`. It creates the derived
   `.csv` and `.report.json`; it does not change the `.bin` or its
   `.capture.json` sidecar.
4. Preserve all four files together:
   - `.bin`: original received byte stream.
   - `.bin.capture.json`: host capture metadata, expected ID, manifest
     association/hash, raw-stream SHA-256, and receive-chunk timestamps.
   - `.csv`: derived sample records.
   - `.report.json`: frame/integrity counters, sequence gaps, session/stats
     records, provenance result, and raw-stream SHA-256.

### Review evidence

- In `.report.json`, require `provenance.verified` to be `true`,
  `provenance.status` to be `verified`, and
  `provenance.expected_firmware_id`,
  `provenance.observed_session_firmware_ids`, and
  `provenance.build_manifest.firmware_build_id` to agree with
  `D1EJDQO6OYXLII33`. Also require `provenance.build_manifest.valid` to be
  `true`, `provenance.issues` to be empty, and the capture sidecar's raw hash
  to equal `provenance.raw_capture_sha256` and `report.input_sha256`.
- Confirm a CSV row has `classification` equal to `zero_captured`,
  `zero_valid` and `measurement_valid` true, `angle_deg` equal to zero, and
  matching `raw_count` and `zero_raw_count`. The session's initial zero state
  is expected to be invalid before this sample. No `zero_captured` row means
  zero confirmation failed; do not treat the host-side command as an
  acknowledgement.
- Review `.report.json` `issues`, `schedule_sequence_gaps`,
  `attempt_sequence_gaps`, `duplicate_sequences`, and
  `out_of_order_sequences`, plus the periodic `stats_records` for missed
  slots, sensor failures, UART-dropped frames/bytes, and UART errors. A
  provenance exit code of zero only means the provenance checks passed; it
  does not mean the capture is complete or free of CRC/data-quality issues.
  Investigate and document every nonzero counter or integrity issue. No
  jitter or missing-sample acceptance threshold is defined here.
- Check the capture metadata for `session_acquisition: matched`,
  `zero_confirmation: confirmed`, `measurement_status: complete`,
  the requested/actual durations, exactly one session event, and the
  measurement start/end byte offsets. Review `measurement_integrity` and use
  only rows marked `capture_phase: measurement` for interval analysis.
  A `boundary_incomplete` status needs review even when the separate
  provenance status is verified. Complete boundary handling does not prove
  absence of undetected loss.
- The decoder does not produce aggregate jitter or read-duration statistics.
  Derive and report them from ordered CSV rows with actual read timestamps:
  actual interval = current read-start minus the preceding read-start;
  start lateness = read-start minus that row's scheduled time;
  interval deviation = actual interval minus the nominal 5,000 us; and
  read duration = read-end minus read-start. Use the unwrapped `*_time_us`
  columns. Identify intervals spanning missed slots or attempt-index gaps
  rather than treating them as ordinary consecutive-sample intervals. The
  timer resolution is 1 us; the raw 32-bit timer wraps about every 71.58
  minutes. Do not derive timing across duplicate or out-of-order records.
  `host_rx_monotonic_ns` is a serial-read-chunk completion time, not an
  individual frame arrival or sensor measurement timestamp.
- A 30-second recording nominally spans about 6,000 5 ms slots. Compare actual
  sample records, sequence ranges, missed-slot counters, and capture duration;
  do not require a fabricated exact 5 ms grid. Do not interpolate, resample, or
  fill gaps to make the capture appear complete. The fixed-step offline
  validation harness requires uniform 5 ms inputs, so measured records with
  timing irregularities or gaps are not direct replay inputs without a
  separately approved conversion/validation method.
- Optionally record independent host-side file hashes after decoding:

  ```powershell
  Get-FileHash -Algorithm SHA256 -Path @(
      'captures\stationary_D1EJDQO6OYXLII33_trial02.bin',
      'captures\stationary_D1EJDQO6OYXLII33_trial02.bin.capture.json',
      'captures\stationary_D1EJDQO6OYXLII33_trial02.csv',
      'captures\stationary_D1EJDQO6OYXLII33_trial02.report.json'
  )
  ```

### Troubleshooting

- **No session or missing data:** Preserve the raw file and sidecar. Check
  `valid_frames`, `issues`, sequence gaps, the last `stats_records`, and
  `uart_dropped_frames`/`uart_dropped_bytes`; also compare `bytes_written`,
  `receive_chunks`, and capture duration in the sidecar. The protocol has no
  retransmission, and an absent final stats frame cannot certify that no tail
  data was lost. Do not fill gaps.
- **Zero remains invalid:** Check that `--zero-on-connect` was used and that
  the CSV contains `zero_captured`. The request is applied to the next
  successful, plausible read; I2C failures or plausibility rejections do not
  capture zero. A missing confirmation requires a new supervised capture or
  approved troubleshooting, not manual editing of the data.
- **CRC/frame issues:** Retain the original `.bin`; inspect `.report.json`
  `issues`, valid-frame count, truncation/resynchronization information, and
  sequence gaps. CRC failures are not repaired by the decoder. Preserve the
  capture as unverified/incomplete until reviewed.
- **Firmware identity/provenance mismatch:** Keep the raw `.bin` and sidecar.
  Check the observed session IDs against the explicit expected ID and the
  manifest ID, then check `provenance.issues`, manifest validity, and raw hash
  agreement. Exit status `2` means provenance is unverified; do not relabel or
  discard the capture. The raw recording is retained for diagnosis.

## Firmware identity and build manifest

Each build embeds a versioned `D1` identifier in the existing 16-byte session
field. The pre-build script computes it from canonical identity inputs,
including a per-build random nonce and UTC build-start time, the source Git
commit and working-tree status, diagnostic source/configuration hashes, board
and protocol identifiers, tool versions, and effective build settings. It
generates `diag_build_id.h` under the ignored PlatformIO build directory. The
post-link action writes `firmware.build-manifest.json` beside the ELF/BIN/MAP
and records the source snapshot, settings, versions, and final artifact SHA-256
hashes.

The identifier is computed before linking and excludes final artifact hashes,
avoiding a circular dependency. The manifest verifies its recorded ELF and
BIN hashes and stores the exact canonical build-identity inputs so the
identifier and fingerprint can be recomputed. A capture report is marked
verified only when its expected, observed session, and manifest identifiers
agree, manifest identity and artifact hashes validate, and the recorded raw
capture and manifest hashes are consistent.
This is provenance bookkeeping, **not cryptographic attestation**: the
identifier is self-reported by firmware and does not prove that the physical
device is running the corresponding image.

## Disconnected tests and verified build

Run portable C and Python tests from the repository root:

```powershell
python diagnostics\as5600_passive\host\run_tests.py
```

The runner uses the existing MATLAB R2026b MinGW64 GCC by absolute path and
sets its `bin` directory on the child process `PATH` only. It compiles to a
temporary directory and makes no repository or persistent environment
changes.

The diagnostic firmware was compile-and-link verified without using the shared
PlatformIO package cache. The build used a temporary PlatformIO core and
temporary writable copies of the already-cached platform/packages, selected
through process-local `PLATFORMIO_CORE_DIR`, `PLATFORMIO_PACKAGES_DIR`,
`PLATFORMIO_PLATFORMS_DIR`, and `PLATFORMIO_CACHE_DIR` settings. The cached
`toolchain-gccarmnoneeabi@1.120301.0` was selected explicitly; no shared
packages were installed or replaced.

Build command, from the repository root, with those temporary paths set:

```powershell
python -m platformio run -d diagnostics\as5600_passive -e nucleo_g474re_as5600_passive
```

The verified environment used PlatformIO Core 6.1.19, ST STM32 platform
19.6.0, STM32CubeG4 1.6.1, linker scripts 0.2.0, SCons runtime 4.8.1, and
ARM GCC 12.3.1 / GNU ld 2.40. The project adds `-std=gnu11 -Wall -Wextra`;
the platform release configuration uses `-Os`, section garbage collection,
nano libc, and nosys stubs.

The build produced `firmware.elf`, `firmware.bin`, and `firmware.map` under
`.pio\build\nucleo_g474re_as5600_passive\`, plus
`firmware.build-manifest.json`. Firmware ID:
`D1EJDQO6OYXLII33` (protocol v1). PlatformIO reported 10,508 bytes of flash
(2.0%) and 2,436 bytes of static RAM (1.9%). The BIN is 10,996 bytes; the MAP
is 442,491 bytes; the linker also reserves 1,536 bytes for heap/stack.

Final artifact SHA-256 values:

| Artifact | SHA-256 |
|---|---|
| `firmware.elf` | `c34bebc73185ec8d2300a217d5c901b36083d79c5828bb47c8367875938c7820` |
| `firmware.bin` | `dc7f046530233527c34d082c948e73f2b7980399f96c126d4274bd9533961cd2` |
| `firmware.map` | `0c366693bbeec7566b5ef6688ea6c8c6a4dc3c2a50ce30b069e2b36a4c2707f1` |

The manifest SHA-256 is
`6943b385de11cf3b0e3e6961f850a0795eacb6618c2d52736b966fb5cfefea42`.
It records source commit
`4410439217ed06fbeacb317b12dc42686c7f1046` and a dirty working tree at build
time (the provenance implementation, build script, tests, and README were
modified).

Linking succeeded with warnings for the default `_close`, `_lseek`, `_read`,
and `_write` nosys stubs, plus an ELF load segment marked RWX. These warnings
were not suppressed. The manifest verifies ELF/BIN hashes and records the MAP
hash; the manifest itself is not signed. The application source filter and link
map contain no
production motor, trajectory, latch, magnet, excitation, homing, or release
code. Only the six diagnostic application translation units are built from
this project's `src`; STM32 HAL and CMSIS startup/system sources are supplied
by the framework.

This was a compile/link-only check. No upload, hardware connection, actuator
operation, or physical measurement was performed. Software isolation is not
evidence of physical actuator isolation; the independent hardware inhibit and
lab approval described above remain prerequisites.
