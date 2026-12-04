# Infrared presence sensor

The current sensor is a reflective Flying Fish digital obstacle module, powered
from ESP32 3V3, with common GND and OUT connected directly to GPIO14. Remove the
HC-SR04 and its divider from this signal path. Never apply 5 V to an ESP32 input.

Build with `platformio run -e esp32dev_infrared`. The standard environment still
has no proximity sensor. Firmware and build environments support only digital
infrared presence now; the old sensor implementation and its bench sketch were
removed. Historical experiment records remain available for the report.

## Behavior

- Configured polarity: HIGH means clear; LOW means presence. HIGH was observed
  with the area clear; the physical LOW/presence correspondence still needs a
  supervised test before powered movement.
- Presence is sampled each loop and immediately latches motion inhibition.
- Clearance requires 2 continuous seconds HIGH, timed locally by the ESP32.
  Any LOW restarts this delay; sampling gaps also reset clearance qualification.
- During an already active RUN, presence pauses PWM and freezes the physical Path,
  profile clock, synchronized simulation and browser Path wait/delay. After the
  firmware confirms clearance, the backend automatically sends REARM and zero
  commands, waits for acknowledgement, resets PID/reference velocity and resumes
  the preserved target/Path. Old queued PWM is invalidated, not replayed.
- This automatic restart was explicitly requested by the user. Keep people out
  of the robot workspace: removing the obstacle can cause movement without RUN.
- Manual STOP, invalid/stale telemetry, a board reboot observed during the pause,
  loss of operator connection and arming failure cancel execution. Clearing the
  area never starts an idle/cancelled run. Initial startup still needs RUN.
- A gripper command already in flight is not blindly replayed if acknowledgement
  is lost; an uncertain gripper operation may interrupt a browser sequence.
- A Path step whose planning finishes during the pause receives `physical_deferred`
  rather than an execution error. The browser preserves the step and repetition,
  suspends its acknowledgement timeout, and submits it after resume. A gripper
  step not yet submitted to the serial operation can likewise be deferred;
  an already submitted/uncertain operation is never automatically retried.
- Sampling gaps over 150 ms latch inhibition. Backend stale telemetry protection
  and the command watchdog remain enabled.
- GPIO14 uses INPUT_PULLDOWN to bias a disconnected OUT toward inhibition. This
  is not comprehensive wire-fault detection: stuck-HIGH/short-to-3V3 can look clear.
- Digital presence does not measure distance. Sensitivity depends on the module
  potentiometer, target reflectivity and ambient light. This is an educational
  interlock, not a certified protective device.

## Telemetry

`IR1,state,latched,-1,age_ms,clear_remaining_ms` uses state 0=unknown,
1=clear (2 s qualified), 2=presence/clearance pending. The countdown is 0..2000.
Five-field legacy IR1 is still parsed, but cannot authorize automatic resume.
FB2 is unchanged. Backend exposes `kind: infrared` and `distance_mm: null`.
Dashboard and viewer display presence and latch without inventing a distance.

## Required physical validation (actuator power disconnected)

Check clear → presence → clear, local PWM zero, the full 2-second delay, obstacle
return resetting the delay, and automatic resume of an active Path only. Check
STOP and communication loss during the wait prevent restart. Do not treat initial
clear telemetry as validation of stopping performance. No RUN is activated by
deployment scripts.
