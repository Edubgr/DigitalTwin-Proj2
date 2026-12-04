# Concurrent host variant: process-isolated serial transport

## Scope and selection

Use `HOST_ARCHITECTURE=concurrent` before backend startup. The existing default
remains `current_asyncio_backend`; the comparison reference is `sequential`.
Stop execution before restarting to change architecture. Startup never enables RUN.

This implementation is a deliberate variant of the initial project proposal:
the physical USB transport runs in a separate spawned process, while PID,
reference generation, API, shared FB2/IR1 parser/filter and experiment recording
stay in the parent backend. The parent's reader/writer threads bridge IPC.
The control loop and API are **not** isolated from each other, and recording
has **not** been moved into a third process. Do not draw or describe those as
implemented. Process separation permits overlap but does not prove speedup.

```mermaid
flowchart LR
  subgraph Parent[Backend process]
    API[HTTP / WebSocket] --> Control[Shared reference / PID / interlock]
    Parser[Reader thread: shared parser / filters] --> Control
    Control --> Writer[Latest-command writer thread]
    Control --> Recording[Existing simulation / recording / timing]
  end
  subgraph Worker[Exclusive serial transport process]
    IO[Bounded read / write and STOP precedence]
  end
  Writer -->|Bounded requests / matching replies| IO
  IO -->|Bounded timestamped RX chunks| Parser
  Control -->|STOP generation independent of TX queue| IO
  IO <--> ESP[ESP32 unchanged local interlock / watchdog]
```

## Limits and synchronization

- One process opens/closes the physical port; the parent has only an IPC adapter.
  Reconnection closes and joins/terminates the old worker before opening another.
- RX: 16 chunks of up to 256 bytes. Overflow discards chunks and increments
  `transport.rx_dropped_chunks`; parsing resynchronizes at line breaks. This is
  lossy telemetry, not an unbounded queue or a claim of lossless transport.
- TX: one pending request, two reply slots, one startup reply. Parent writer
  retains the same latest-command coalescing behavior as the existing backend.
- Replies are request-ID matched; late replies cannot confirm a later command.
- Physical write timeout stays 150 ms. IPC has a 250 ms request lifetime,
  including queueing/emission/reply. Expired commands are rejected before emission.
- STOP uses a shared generation checked before ordinary queued work. Old-generation
  commands are rejected. The child additionally requires explicit authorization
  from the current RUN generation; reconnect starts unauthorized. Already in-flight
  hardware writes cannot be recalled, and a blocked driver may delay the next STOP.
- Shared mutex acquisition is bounded to 50 ms. Shutdown uses a lock-free byte
  flag rather than an Event semaphore that a killed child could abandon. If a
  worker cannot be stopped, reconnect refuses to create a second port owner.
- Parent death is checked by the child. The ESP32 command watchdog and local
  sensor interlock remain independent of IPC and host process scheduling.

No SCHED_FIFO, affinity or real-time kernel changes were made. A process does not
guarantee the 10 ms host deadline; collect and report misses and failure behavior.

## Shared behavior and timestamps

The same host PID, limits, gains, hysteresis, filter, Path pause/resume and gripper
protocol are used. The ESP32 firmware is unchanged: LOW inhibits locally; 2 s
continuous HIGH qualifies clearance, after which an already active run can resume.
Manual STOP, stale telemetry and communication failure still cancel execution.

Raw serial chunks are timestamped **in the transport process** with host
`time.perf_counter()`. The shared parser accepts that host receive timestamp,
so IPC delay cannot turn old FB2/IR1 into fresh telemetry. These are timestamps
from the same host monotonic clock, not ESP32/browser clock subtraction.
Connect starts draining immediately rather than sleeping 2 s in the parent;
fresh FB2/IR1 and the initial explicit RUN still gate any movement.

`GET /api/health` reports `execution.architecture: concurrent` and telemetry
`transport` with worker PID, liveness, RX drops and last RX timestamp. Timing raw
samples include worker PID and RX drop count. Counter values may be unknown after
worker death; diagnostics do not wait indefinitely on a dead worker's mutex.

## Selection and collection

Locally, from `backend/`:

```powershell
$env:HOST_ARCHITECTURE = "concurrent"
..\.venv\Scripts\python.exe -m uvicorn main:app --host 0.0.0.0 --port 8000 --workers 1
```

On the Pi, set the active EnvironmentFile key and restart only after STOP, as
described in `docs/sequential-reference.md`. Never launch two backends on one USB
port. The timing collector in `docs/timing-measurements.md` records the architecture.

## Validation

285 backend tests and 13 frontend tests passed. New tests spawn real processes
against a fake serial device and cover exclusive ownership, STOP generation,
unauthorized/expired commands, RX saturation, worker death, stale timestamps,
arming, presence pause/resume, gripper and cleanup. A full-suite test exposed a
deadlock when killing an Event-waiting child; shutdown signaling was corrected
and the full suite then passed.

Raspberry passive smoke validation: approximately 10.666 s, 20 health checks,
1018 cycles, backend PID 4248 and serial PID 4258. All checks had valid telemetry,
PWM zero and no RX chunk drops. Zero deadline misses observed in that short sample.
No RUN/REARM was requested. This uncontrolled smoke test is **not** evidence of
superiority over the sequential mode or the earlier default-backend samples.

Artifacts: `docs/experiments/concurrent-idle-validation.json`, compressed timing
data next to it, and `concurrent-validation-restored-health.json`. The default
service was restored with RUN off and valid feedback. Powered robot trials and
the controlled repeated A/B comparison are still pending.
