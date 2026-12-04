# HC-SR04 — historical experiment only

The robot now uses the digital infrared sensor. The HC-SR04 implementation,
diagnostic/bench firmware and associated build environments have been removed
from the current ESP32 sources. The notes below document earlier experiments,
not the current wiring or firmware. See `infrared-sensor.md` for the active sensor.

The standard `esp32dev` build leaves the new sensor **disabled**. Existing behavior
is preserved. `esp32dev_ultrasonic` opts in with `ULTRASONIC_ENABLED=1`.
The standard build (sensor disabled) was initially flashed through the Pi.
At the user's later request the ultrasonic build was tested, restored temporarily,
and then enabled permanently for diagnosis. It is now the active firmware.

## Wiring and physical action — verify before enabling

- TRIG: GPIO13; ECHO: GPIO14, through a suitable 5 V to 3.3 V interface.
- Conventional HC-SR04 supply: regulated 5 V; common ground.
- Do not connect the 5 V ECHO output directly to the ESP32. User is arranging
  a divider/converter; physical availability of pins and voltage must be checked.
- The inhibit requests zero PWM on the three DC-driven modified servos. It
  prevents new gripper commands but **holds the last gripper position**. It
  not attach the gripper PWM at boot in the ultrasonic build; the first permitted
  explicit gripper command initializes it. Firmware does not report an assumed
  open gripper at boot in that build.
  does not remove servo power, brake the mechanism or guarantee safety against gravity.
  Establish the safe mechanical behavior before supervised powered tests.
- This is an experimental proximity interlock, not a safety-rated presence sensor.

## Acquisition and interlock

No `pulseIn`, blocking echo wait or delay is used. TRIG is managed by a microsecond
state machine; an interrupt captures ECHO edges, protected by short ESP32 critical
sections. A measurement is attempted every 60 ms, with a 26 ms acquisition timeout.
Pulse widths outside 116–25000 microseconds are unknown. Data older than 150 ms
also becomes unknown. Missing echo does not establish that the space is clear.

- Presence at <=200 mm inhibits immediately at the next guard update.
- Release requires three valid samples >=250 mm. These are provisional thresholds.
- Unknown/timeout inhibits. Thus a disconnected sensor or no reflective target
  within range may prevent RUN; document false stops during real characterization.
- The stop stays latched even after clearance. `REARM` clears it only if currently
  clear and valid, and always zeros old commands. A new CMD2 is then required.
- CMD2 and SERVO commands cannot bypass the local inhibit. The existing command
  watchdog and bounded serial parser remain in place.

Additional telemetry, without changing FB2:

```text
PROX1,state,latched,distance_mm,age_ms
```

State: 0 unknown, 1 clear, 2 blocked (including clearance stabilization).
`distance_mm=-1` means invalid/unknown. Firmware reports DT2 1.2.

## Integration status

Backend parses/expires PROX1 and displays distance, validity and interlock on both
pages. A blocked/unknown/expired sensor prevents real RUN. During physical execution,
inhibition cancels execution/Path and requests STOP. Clearance alone never restarts
motion. A deliberate new RUN with clear, fresh data sends REARM; arming confirmation
requires the sensor latch to be released. This has software tests, but the physical
sensor still reports no valid echo, so powered movement/rearm has not been tested.
Also test disconnect/reconnect/reboot, stale frames and queued commands.

Deterministic host test: `tests/firmware/test_proximity.cpp`. Firmware compilation
does not validate echo timing, electrical latency or stopping distance. Those
require physical measurements and are recorded separately in the project diary.
