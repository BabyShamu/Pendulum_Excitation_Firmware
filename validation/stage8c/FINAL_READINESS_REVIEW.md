# Stage 8C.1 final benchmark-readiness review

## Decision

**A, B and C are each blocked for target execution pending the same
pre-target decisions:** an engineer must establish that the specific
board, supply, temperature and HSI/PLL tolerance keep the *actual* clock
within device limits; approve the non-actuating isolation and fault/timeout
procedure; and approve field-specific target-versus-host numerical
tolerances. No target access is authorized by this report. Resolving these
gates and separately approving Stage 8C.2 are the minimum actions needed
before the proposed measurements. Physical-controller blockers below are
not prerequisites for a properly isolated computation-only measurement,
but remain blockers for production use.

The previously linked [170 MHz images](build170_verified/manifest.json)
and earlier 16 MHz images remain unchanged. Those accepted images have
default fault handlers that can silently loop; they are baselines, not the
proposed measurement images. The fault-reporting variants below preserve
the benchmark workload and controller equations. Their output and fault
handling have **not** been executed on the target.

## Images for review

All three use the nominal 170 MHz diagnostic clock and reserve 16 KiB
normal stack plus a separate 1 KiB static emergency fault stack. RAM figures
include the normal stack reservation, a 512 B minimum heap reservation,
the fault stack and other linked static storage. No heap use is intended.

| Candidate | Configuration | Build | Flash / linker RAM | Readiness |
|---|---|---|---|---|
| A | binary64, `-mfloat-abi=soft` | linked | 49,392 / 21,408 B | Blocked by gates above |
| B | mixed, `-mfloat-abi=soft` | linked | 53,716 / 21,320 B | Blocked by gates above |
| C | mixed, `-mfpu=fpv4-sp-d16 -mfloat-abi=softfp` | linked | 50,596 / 21,312 B | Blocked by gates above; FPU operation also requires target verification |

SHA-256 of exact proposed images:

| Candidate | File | SHA-256 |
|---|---|---|
| A | [ELF](build170_fault_review/high_soft/benchmark.elf) | `f7593feafc8d15371fa2f7ea9fde3a2548fb374a65ab817199c8d18db6384b2f` |
| A | [BIN](build170_fault_review/high_soft/benchmark.bin) | `cbd000496e607b542a4ede258f9c91cc5e23a2703877888fc30a1a523de8f525` |
| B | [ELF](build170_fault_review/mixed_soft/benchmark.elf) | `020f6832c0d66d85c7066b7e6f63af474232fcbdbc2ba30cdbd1800bba2b6096` |
| B | [BIN](build170_fault_review/mixed_soft/benchmark.bin) | `c102c1edfd0f65fa852b048339b3847a1439bc9c21e6d6e8e73c4ba81ccf848a` |
| C | [ELF](build170_fault_review/mixed_softfp/benchmark.elf) | `24023dc000bffbeac10ad09ecb8d6336a86a53536ba98aa9864fafd1a5f130cf` |
| C | [BIN](build170_fault_review/mixed_softfp/benchmark.bin) | `cf6268610f5c1398e3733f8e7d673a6c227d963cab6f4f2213089eec8ff6edff` |

The diagnostic build ID is `78c0d7d13e3a4444`; it identifies the benchmark
and fault-source combination, **not** the complete binary or toolchain.
Use candidate and full file hash for image identity.
[Build manifest](build170_fault_review/manifest.json) SHA-256:
`2008f2c54f095fb6456c107366fd201c050c4018f8a28de7bb1320a1eaf0b7ec`.
It records 106 build artifacts, source hashes and compiler/linker commands.
The [build script](build_fault_review.py) verified the accepted 13 checkpoint
artifacts, 101 linked-build artifacts and 27 inputs both before and after
the new build. Earlier preservation results remain historical evidence in
[preservation_170_verified.json](preservation_170_verified.json); they were
not all rerun here. Production source, models and prior artifacts were not
modified.

## Static findings

* HSI16 / 4 × 85 / 2 gives nominal 170 MHz: 4 MHz PLL input, 340 MHz
  VCO, PLL R output. The code selects range 1 boost, four flash wait states,
  AHB/APB divisors of one, and temporarily uses AHB / 2 while switching.
  Register-derived `SystemCoreClock` is checked; this is **not** a
  measurement of actual clock frequency. The
  [STM32G474 datasheet](https://www.st.com/resource/en/datasheet/stm32g474re.pdf)
  specifies a maximum 170 MHz core/PLL output. A 170 MHz nominal HSI-derived
  configuration leaves no demonstrated positive-frequency tolerance.
  Supply, oscillator tolerance, temperature, actual clock and startup
  conditions are unresolved; do not assume the nominal configuration
  satisfies the maximum in the intended environment.
* A/B link the `thumb/v7e-m/nofp` multilib; C links
  `thumb/v7e-m+fp/softfp`. C's disassembly contains `vmul.f32` and
  `vadd.f32`; its `SystemInit` enables CP10/CP11. Softfp retains the
  base calling convention, and double arithmetic remains software. These
  are static ABI/instruction findings, not executed FPU validation.
* Each linked vector has a strong HardFault, MemManage, BusFault and
  UsageFault handler rather than the previous default alias. The
  [isolated handler](../../diagnostics/adaptive_fourier_benchmark/v170_fault/fault.c)
  switches MSP to the separate emergency stack, records code and fault
  registers for a debugger, attempts bounded UART `FAULT,1` through
  `FAULT,4`, then stops. UART availability, exception entry and actual
  fault output are untested. A fault before UART initialization, a broken
  UART, exception stacking failure or fault in the handler can still
  yield **no report**. NMI and unexpected IRQs still use the default
  handler. Treat missing or truncated output as failure, not success.
  No exception handler can guarantee reporting after arbitrary corruption.
* Main masks normal interrupts. Only diagnostic USART2 TX on PA2 and
  internal TIM2 are configured; no TIM2 output or IRQ is enabled. Linked
  symbol checks found no production actuator/motion-control functions.
  Board pin routing and electrical isolation require independent physical
  verification. This is not a measurement with production interrupt load.
* USART2 uses HSI16, BRR 139 and nominal 115200 baud with bounded polling.
  DWT CYCCNT nominal resolution is 5.88 ns and wraps in about 25.26 s.
  TIM2 runs nominally at 1 MHz; a measured call at least 25 s is rejected,
  and unsigned subtraction handles an ordinary single wrap. A hung CPU
  or a whole TIM2 wrap of approximately 71.6 minutes is not reliably
  detected. No finite-run maximum establishes WCET.
* The stack linker assertion separates static allocation/heap from the
  16 KiB normal stack. The watermark paints only the inactive area below
  MSP, leaving 512 B untouched, and checks its lowest sentinel. It can miss
  startup peaks, overflow and coincidental pattern values. Earlier partial
  governor call-chain sums were approximately 1,888 B A and 1,632 B B/C,
  excluding math-library frames and exceptions; they are not whole-program
  stack bounds. The fault handler's compiler-reported frame is 16 B, but
  its 1 KiB emergency stack and actual fault behavior are unverified.
* All links report nosys `_close`, `_lseek`, `_read`, `_write` warnings and
  an RWX LOAD-segment warning; no undefined symbols were reported. They
  are recorded rather than treated as evidence of target functionality.

## Workload, output and acceptance rules

One **unpaced** run executes 12,000 inputs at a simulated 5 ms sample
period. IDs 0, 1 and 2 are cumulative 3,000-, 6,000- and 12,000-sample
snapshots, representing 15, 30 and 60 simulated seconds, not separate runs
or wall-clock durations. Each completed step calls all eight modules;
the accepted host trace has 182 initial PLL-invalid samples, when some
substantial work is gated. The workload covers acquisition, LP3/LP5,
regulator on/off, target changes and governor limiting. It does **not**
cover integrated nonzero Ki, unavailable/stale input or fallback failure.

The diagnostic runs each input twice from cloned state: the plain call
first and instrumented call second; it checks their output structs for
equality within that image and advances the instrumented state. This is
not host/ARM bit equivalence. Normal expected output, only after the
computation completes, is:

```
STAGE8C170,<candidate>,78c0d7d13e3a4444,170000000,115200
W,<id>,<samples>,<valid>,<limited>,<fallback_false>
T,<id>,<component>,<count>,<min>,<max>,<sum>,<over_5ms>
N,<id>,<eight binary64 hexadecimal fields>
END,0,12000,<stack_used>,<checksum>,<report_cycles>
```

There must be three W rows, 33 T rows and three N rows. Timing IDs 0–7 are
PLL, scheduler, compensation, scaling, regulator, waveform, governor and
protection; 8 is instrumented total, 9 plain total, and 10 the counter-read
probe. Each module/total count equals that snapshot's sample count; probe
count is 1,000. Mean is sum/count; maximum and number above 850,000 nominal
cycles are reported. Percentiles are unavailable. Compare plain and
instrumented means as an overhead indication, with fixed-order/cache
bias; do not subtract their independent maxima as worst-case overhead.
Input generation, copies and UART are excluded from computation timing.
`report_cycles` excludes the END line and final TX-complete wait. The
checksum mixes scheduler status and index and is **not** a numerical-output
checksum.

For structural acceptance require correct image/header, all expected rows
without duplicates, `END,0,12000`, nonzero stack estimate strictly below
16,384 B, and internally consistent nonnegative timing/count values.
Independently check that maxima and over-deadline counts agree. The
existing verifier checks many, but **not all**, of these bounds; in
particular it does not reject every negative or inconsistent deadline
count. Retain the raw log and inspect it rather than relying solely on
its success result. For the limited computation-only 5 ms budget assessment,
require zero over-deadline calls for both total IDs 8 and 9; any exceedance
is a measured budget failure for that run, not necessarily a failure to
collect useful benchmark data.

The expected host valid/limited/fallback-false counts are respectively
`2818/460/0`, `5818/873/0`, `11818/1803/0`. Treat any mismatch as a
numerical/branch investigation trigger, not automatic evidence of a
hardware defect. Numerical milestone fields are phase (rad), frequency
(rad/s), amplitude (rad), scaling, rho, raw request (m), governed request
(mm), and lambda. **No target-versus-host absolute tolerances have been
approved for any of the eight fields.** Host cross-precision differences
and Stage 8B reference tolerances are not substitutes. Before judging
numerical acceptance, agree and document justified finite nonnegative
absolute tolerances for each field; do not silently relax earlier
reference-validation tolerances. The
[offline verifier](verify_170_output.py) accepts a saved log, the new build
manifest and a JSON object with exactly `phase`, `frequency`, `amplitude`,
`scaling`, `rho`, `raw`, `command`, `lambda_` numeric tolerances. It does
not access a serial port.

## Proposed Stage 8C.2 operator procedure — separate approval required

1. Before powering the board, obtain the clock/voltage/tolerance assessment,
   approved tolerance JSON and a finite operator timeout. Establish the
   exact Nucleo-G474RE board/revision, supply and 3.3 V PA2/USART2 routing;
   independently disconnect and isolate all motor drivers, actuator
   power, mechanical excitation and other motion-capable peripherals.
   Verify the debugger/serial connections and common-ground/isolation
   arrangements are safe for that board. Stop if anything is uncertain.
2. After explicit authorization only, verify the chosen ELF or BIN hash
   above immediately before use; identify the image and verify device and
   memory target. Suggested order A, then B, then C, capturing each run
   independently. Reset between runs; repeated experiments must start from
   reset, not an assumed retained state. Do not mix image/manifest versions.
3. Capture USART2 TX at 115200 baud from reset. Output is deferred until
   after the unpaced computational loop; simulated 60 seconds is not a
   predicted wall-clock time. Observe the separately agreed timeout.
   Verify the clock's actual safe frequency using an approved independent
   method; register-derived `SystemCoreClock` alone is not sufficient.
   The code checks that DWT and TIM2 advance, but their frequency and
   rollover behavior require target verification. Any fault, failed clock
   check, missing/incomplete output or timeout terminates the attempt.
4. Save the complete raw log, image hash, board/supply/environment,
   actual-clock evidence, candidate, operator and wall-clock duration.
   For each snapshot retain all T rows, compute mean and record maxima and
   over-5-ms counts for IDs 8 and 9, component counts and counter probe.
   Do not conflate reporting time or enabled production interrupts with
   computation timing. The diagnostic does not record percentiles.
5. Apply the structural and numerical checks above using the approved JSON:
   `python validation\stage8c\verify_170_output.py --report <saved-log>
   --manifest validation\stage8c\build170_fault_review\manifest.json
   --tolerances <approved-json>`. Review timing-field bounds separately.
   Save differences and any failed counts; do not replace them with a
   checksum or assume identical host and ARM math libraries.
6. Record the stack watermark and inspect the sentinel/fault registers via
   the approved debugger procedure if needed. A value within the reservation
   is necessary but is not proof of a safe worst-case stack bound. On a
   `FAULT,1`–`FAULT,4`, nonzero END code, missing END, bad identity,
   timeout, unsafe clock or unexpected board behavior, stop and retain all
   evidence. Missing output can mean a fault or reporting failure. Do not
   actuate or transition to production firmware as part of this procedure.

## Validation and outstanding blockers

Focused disconnected run: `python -m pytest -q
validation\stage8c\test_170.py validation\stage8c\test_fault_review.py`
reported **7 passed, 3 subtests passed**, with one unrelated pytest-plugin
deprecation warning. The three added cases inspect the actual linked vectors,
strong handlers, emergency-stack addresses/instructions and artifact
hashes. The other four exercise the host workload, rollover guard and
synthetic reports. Pylance reported no syntax errors in the new Python
files. None of these tests executes the STM32 images or fault hardware.

Scaling/governor numerical conservatism, long-duration mixed-precision
error, integrated nonzero-Ki lifecycle, production fault-response policy,
and physical actuator-model/experiment validation remain unresolved. Host
numerical agreement does not establish conservatism, embedded real-time
feasibility or physical operating readiness.
