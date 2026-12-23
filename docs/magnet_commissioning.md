# Electromagnet MOSFET commissioning

The `nucleo_g474re_magnet_test` PlatformIO environment builds a separate,
stationary electrical-test image. It controls only the electromagnet input on
PB5 (Arduino D4) and the ST-LINK virtual COM port on USART2. It does not build
or initialize the stepper, servo, homing, sensor, or excitation firmware.

## Safety and startup

Use this image only for stationary electrical testing with no attached or
suspended load. The firmware commands PB5 LOW during startup and never
energizes the magnet automatically. Its reported state is the commanded GPIO
state; there is no MOSFET, coil-current, or magnetic-field feedback.

Firmware initialization alone does not guarantee the MOSFET input state during
hardware reset, before PB5 is configured. Verify that the external driver
provides a safe input state during reset and that the MOSFET input is compatible
with the STM32's 3.3 V logic before connecting the 24 V supply. Active-high
polarity and trigger compatibility remain assumptions until physically
validated.

## GPIO and serial interface

PB5 is configured as a low-speed push-pull output with an internal pull-down.
The output data register is written LOW before the pin is configured as an
output. The existing `nucleo_g474re` environment and its motor functionality
are unchanged.

Connect to the board's ST-LINK virtual COM port at 115200 baud. Supported
commands and example responses:

```text
maint 101 magnet_on
maintenance: id=101 type=magnet_on ok=1 state=on commanded=1

maint 102 magnet_off
maintenance: id=102 type=magnet_off ok=1 state=off commanded=1

maint 103 magnet_status
maintenance: id=103 type=magnet_status ok=1 state=off commanded=1

stop
stop: type=magnet_off ok=1 state=off commanded=1
```

Request IDs are parsed from the command and echoed in correlated maintenance
responses. `help` prints the available interface. Other commands, including
motor, homing, servo, and excitation commands, are rejected.

## UART startup troubleshooting

The commissioning image supplies its own `SysTick_Handler`, calling
`HAL_IncTick()` just like the normal firmware. `HAL_Init()` enables the 1 ms
SysTick timebase. Without this handler, the first SysTick interrupt enters the
startup file's infinite-loop default handler: at 115200 baud, only about 11
characters of the startup banner can reach the terminal before execution stops.

UART transmission uses a checked 1000 ms timeout, not a 1 ms timeout. USART2
uses PA2/PA3 at 115200 baud, 8N1, with no flow control. Both images use the
reset HSI clock; this commissioning image polls RX without enabling USART2
or DMA interrupts. A zero-timeout one-byte receive checks for an available
byte without waiting; no-data timeouts are normal. Fatal UART errors command
the magnet OFF and enter `Error_Handler`.

After manually uploading the corrected image, reset the STM32 and verify the
complete startup banner and help listing. With no attached or suspended load,
send `help`, `maint 103 magnet_status`, and `stop`; these checks do not command
the magnet ON. Hardware confirmation is still required.

## Build, upload, and restore

Build either image without programming the board:

```powershell
pio run -e nucleo_g474re
pio run -e nucleo_g474re_magnet_test
```

To manually upload the commissioning image, connect the board and run:

```powershell
pio run -e nucleo_g474re_magnet_test -t upload
```

To restore the normal firmware, run:

```powershell
pio run -e nucleo_g474re -t upload
```

Neither build command uploads firmware. Upload only after reviewing wiring,
confirming the stationary-test conditions, and intentionally running the
selected upload command.
