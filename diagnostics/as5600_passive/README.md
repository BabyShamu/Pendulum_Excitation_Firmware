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
associated manifest path and hash, and the raw capture SHA-256. If no expected
identifier is supplied, the capture utility uses the identifier from the
associated manifest. The sidecar initially marks provenance as pending until
the captured session frame can be decoded. The local source/configuration hash
identifies local files; it does not prove which image is running on a board.
The utility uses the existing `pyserial` dependency and does not add or install
packages.

From the repository root, after separate physical-safety approval:

```powershell
python diagnostics\as5600_passive\host\capture_serial.py COM5 captures\trial.bin --seconds 30 --zero-on-connect --build-manifest diagnostics\as5600_passive\.pio\build\nucleo_g474re_as5600_passive\firmware.build-manifest.json
python diagnostics\as5600_passive\host\decode_capture.py captures\trial.bin
```

To pin an independently expected build, also pass
`--expected-firmware-id <16-character-id>` to capture and/or decode. The
decoder associates the manifest recorded in the capture sidecar unless an
explicit `--build-manifest` is provided. It preserves the raw `.bin` and
sidecar and writes derived CSV/report files even when provenance fails. Its
exit status is `2` for unverified provenance.

`--zero-on-connect` sends only the diagnostic `ZERO` reference-capture command
after the first bytes arrive from the diagnostic firmware. Omit it to record
raw counts while keeping zero invalid. Confirm a `zero_captured` sample in the
decoded CSV; the host-side write alone does not prove the device accepted it.
Do not connect this diagnostic to an actuator or release mechanism.

The decoder leaves `.bin` and `.bin.capture.json` unchanged and writes:

- `.csv`: decoded sample rows, including raw and unwrapped MCU times, validity,
  classification, sequence status, and host receipt timestamp when available.
- `.report.json`: input SHA-256, session/stats metadata, detected CRC/truncation
  issues, sequence gaps, duplicates, out-of-order records, and firmware
  provenance status/reasons.

No missing samples are reconstructed. CSV is derived only; the original binary
capture is the authoritative received byte stream.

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
BIN hashes; a capture report is marked verified only when its expected,
observed session, and manifest identifiers agree, manifest artifact hashes
validate, and the recorded raw capture and manifest hashes are consistent.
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
PlatformIO package cache. The build used a temporary PlatformIO core populated
from copies of already-cached packages/platform files, with those staged
directories read-only and process-local `PLATFORMIO_CORE_DIR`,
`PLATFORMIO_PACKAGES_DIR`, and `PLATFORMIO_PLATFORMS_DIR` settings. The cached
`toolchain-gccarmnoneeabi@1.120301.0` was selected explicitly; no packages were
installed or replaced.

Build command, from the repository root, with those temporary paths set:

```powershell
python -m platformio run -d diagnostics\as5600_passive -e nucleo_g474re_as5600_passive
```

The verified environment used PlatformIO Core 6.1.19, ST STM32 platform
19.6.0, STM32CubeG4 1.6.1, linker scripts 0.2.0, SCons 4.40801.0, and ARM GCC
12.3.1. The project adds `-std=gnu11 -Wall -Wextra`; the platform release
configuration uses `-Os`, section garbage collection, nano libc, and nosys
stubs.

The build produced `firmware.elf`, `firmware.bin`, and `firmware.map` under
`.pio\build\nucleo_g474re_as5600_passive\`. PlatformIO reported 10,508 bytes
of flash (2.0%) and 2,436 bytes of static RAM (1.9%). The binary file is
10,996 bytes; the linker also reserves 1,536 bytes for heap/stack.

Linking succeeded with warnings for the default `_close`, `_lseek`, `_read`,
and `_write` nosys stubs, plus an ELF load segment marked RWX. These warnings
were not suppressed. The application source filter and link map contain no
production motor, trajectory, latch, magnet, excitation, homing, or release
code. Only the six diagnostic application translation units are built from
this project's `src`; STM32 HAL and CMSIS startup/system sources are supplied
by the framework.

This was a compile/link-only check. No upload, hardware connection, actuator
operation, or physical measurement was performed. Software isolation is not
evidence of physical actuator isolation; the independent hardware inhibit and
lab approval described above remain prerequisites.
