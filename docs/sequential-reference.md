# Sequential host reference

## Selection and scope

Set `HOST_ARCHITECTURE=sequential` **before backend startup**. The default remains
`current_asyncio_backend`. Unknown values fail startup instead of silently changing
architecture. Changing mode requires stopping execution and restarting the backend;
there is no live mode switch, duplicate PID or second serial owner.

The sequential reference is the **host acquisition/control/output superloop**,
not the whole robot/network/browser system. FastAPI still serves requests and
WebSockets; the firmware still has its local loop/interrupts. MuJoCo uses the
same awaited worker call in both modes. Blocking gripper-ACK waits may use a worker,
but those workers never read or write the serial port in sequential mode.

The existing asyncio/threaded backend is preserved for operation, but is **not**
the process-isolated concurrent variant. That variant is now selectable as
`HOST_ARCHITECTURE=concurrent`; its actual scope differs from the initial proposal
and is documented in `docs/concurrent-reference.md`.

## Sequential cycle

1. Attempt connection if due; read at most 2048 available bytes without blocking,
   parse at most 64 complete lines, retain bounded partial input.
2. Snapshot telemetry and update the same presence interlock/reference/PID.
3. Flush STOP first, then valid rearm, latest PWM and at most one gripper request.
4. Perform the same simulation/experiment work as the existing backend.
5. Record the same timing fields and sleep toward the absolute next release.

`SequentialESP32Serial` reuses the FB2/IR1 parser, filters, timestamp estimation,
ACK tracking and command encoding from `ESP32Serial`. It has no reader, writer
or reconnect thread. Requests enqueue bounded intents; only the cycle owner
touches serial I/O, with synchronous cleanup after the loop stops.

```mermaid
flowchart LR
  API[HTTP / WebSocket] --> Intent[Target and bounded command intents]
  Intent --> Cycle[Sequential host cycle]
  Cycle --> Read[Bounded serial acquisition]
  Read --> PID[Shared interlock / reference / PID]
  PID --> Write[Priority STOP / rearm / latest output]
  Write --> Other[Shared simulation / recording / timing]
  Other --> Cycle
  Read <--> ESP[ESP32 local interlock and watchdog]
  Write --> ESP
```

Limits: 4096 pending receive bytes; one latest PWM command; one rearm; one gripper
operation; separate priority STOP. The same 150 ms serial write timeout as the
existing implementation is retained. This bound **does not guarantee a 10 ms
deadline**; a blocked write can miss deadlines. Opening/closing USB may also be
slow in the OS. These costs are measured rather than hidden in a worker.
Reconnection is attempted at 2 s intervals without sleeping in the superloop;
startup allows the device 2 s before applying the receive-idle watchdog.

## Behavior preserved

- Same PID gains, reference speed/acceleration limits, filters and command format.
- Same ESP32 firmware: GPIO14 IR, local inhibition and 2 s continuous clearance.
- Same pause/resume, deferred Path steps, explicit initial RUN and manual STOP.
- Clearing the area never starts an idle/cancelled run; telemetry failures cancel.
- Reconnect/READY invalidates old intents; old PWM cannot leak into a new boot.
- A gripper timeout before submission removes the request. An uncertain submitted
  command is not automatically replayed. Only the cycle submits a gripper command.
- Startup and changing architecture never enable RUN.

## Run locally

From `backend/`, using the repository virtual environment:

```powershell
$env:HOST_ARCHITECTURE = "sequential"
..\.venv\Scripts\python.exe -m uvicorn main:app --host 0.0.0.0 --port 8000 --workers 1
```

Use the real `SERIAL_PORT` and existing deployment settings. On the Raspberry,
change the active service EnvironmentFile (currently
`/home/eduardo/digitaltwin/deploy/raspberry/runtime.env`) and restart
`digitaltwin.service` **only after STOP**. Do not run a second backend on the same
serial port. To return, set `HOST_ARCHITECTURE=current_asyncio_backend` and restart.

Check `execution.architecture` in `/api/health`, and `architecture` in
`/api/diagnostics/timing`. The timing collector preserves this label in its manifest.
Read `docs/timing-measurements.md` for collection commands and metric definitions.

## Comparison precautions

Sequential execution duration includes serial acquisition/emission in the cycle;
the existing threaded mode does that work outside the measured host cycle. This
is an architectural difference, **not identical end-to-end latency measurement**.
Compare period, deadline misses, feedback age and separately instrumented ACK/
actuation events; do not call writer-queue submission confirmed motor application.

Keep firmware, gains, Path, payload, simulation/planning/browser load, logging,
measurement polling, scheduling and affinity equal. Do not add artificial delays
to make the sequential reference look worse. Passive smoke validation is not a
powered robot demonstration or the final repeated A/B experiment.

## Validation status

- Full backend suite: 278 tests passed (two dependency deprecation warnings).
- Software-in-the-loop covers single serial owner, arming/ACK, gripper, presence
  pause/resume, STOP, reconnect, boot invalidation and expired gripper tickets.
- Raspberry passive validation: 20 health checks over approximately 10.58 s,
  1014 completed cycles, valid telemetry and PWM zero throughout; no RUN activated.
  This short sample had zero observed deadline misses, but load was uncontrolled
  and it must not be compared as a final result against earlier idle samples.
- Results: `docs/experiments/sequential-idle-validation.json` and neighboring
  compressed timing data. The original backend service was stopped first to
  guarantee exclusive port ownership; afterwards the default backend was restored.
- No firmware change, persistent mode change or powered-motion validation was
  performed. The concurrent transport variant is now available; controlled A/B
  experiments and powered demonstrations remain.
