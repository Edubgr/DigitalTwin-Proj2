# Host timing instrumentation

## Scope

The current backend is labelled `current_asyncio_backend`, **not** the sequential
reference or the final concurrent implementation. Measurements describe observed
soft-real-time behavior, not guaranteed WCET or certified safety performance.

The sequential reference is now selectable with `HOST_ARCHITECTURE=sequential`;
its manifest reports `architecture: sequential`. See `docs/sequential-reference.md`
for the precise scope and differences in serial work included in the measured cycle.
`HOST_ARCHITECTURE=concurrent` selects the process-isolated transport variant;
read `docs/concurrent-reference.md`. Its raw timing samples include worker PID and
RX chunk-drop count. Differences in cycle scope are architectural and must not
be confused with directly comparable end-to-end actuator latency.

`RobotControl.run()` records completed cycles into a 6000-entry bounded ring.
No diagnostic disk writes occur in that loop. Old entries are overwritten and
counted. On-demand summaries run on a worker using a copied snapshot. Polling
adds load and must be equivalent between comparison runs.

The instrumented work starts at loop entry and finishes after profile/control,
simulation and experiment sample work, before timing bookkeeping, overrun warning
handling and sleep. Execution includes any awaited simulation work. Serial writes
are asynchronous and **not** included as confirmed actuator application times.
Period measurements also reflect intervening work and scheduling delays.

## Definitions

All timestamps come from the host's `time.perf_counter()` clock. T and candidate
D are 10 ms. For release `r`, start `s`, finish `f` and previous start `p`:

- Observed period: `s - p` (first sample has no preceding period).
- Release jitter: `s - r`, signed; not the standard deviation of period.
- Execution duration: `f - s` within the scope above.
- Response time: `f - r`.
- Deadline miss: `f > r + D`.
- Schedule reset: existing policy rebases the next release after lateness exceeds
  five control intervals. No scheduler/affinity/priority policy was changed.

The legacy `overruns` field counts only these large schedule resets, **not all
10 ms deadline misses**. Do not substitute it for the new deadline-miss metric.
Only completed cycles are counted; a service stall/crash may leave unobserved
releases, not fabricated samples. The ring is bounded but the collector must also
run for a bounded duration (maximum one hour).

Feedback age is copied from the serial manager's host-side age estimate; it does
not measure physical sensor latency or permit subtracting ESP32/browser clocks.
Recorded context includes telemetry sequence/validity, presence state, RUN,
presence pause and simulation running state.

## Read-only API and collection

`GET /api/diagnostics/timing?after=0&limit=1000`

- `limit`: 1..6000. With `after`, returns earliest retained cycles after that ID;
  without it, returns the latest `limit` cycles.
- Includes session ID, host source hash, Python/OS, retained window, overwrite and
  cumulative miss counts. Summary percentiles apply to returned samples only.
- Reading diagnostics never starts RUN, rearms or changes targets.

From the repository root:

```powershell
.\.venv\Scripts\python.exe backend/tools/collect_timing.py --url http://eduardo.local:8000 --duration 60 --poll-interval 1 --output backend/data/timing/run-001 --scenario "Document the actual scenario here"
```

Use a new output directory. The collector writes JSONL, CSV and summary JSON,
reports collection gaps and rejects mixing sessions after backend restart.
Percentiles use linear interpolation between sorted values. `max_observed` is
an observed maximum, not a guaranteed upper bound. Source hash covers listed host
files, not every dependency, firmware binary or deployment configuration.

## Initial passive validation, 2026-12-03

15-second request, 15.116 s collector elapsed, 1504 cycles, zero collection gaps.
All captured cycles had physical RUN off, simulation off, valid FB2 and clear IR.
Browser/background load was not controlled. No motion commands were sent by the
collector. This is a diagnostic validation, not the final comparison experiment.

| Metric | Median | p95 | p99 | Observed maximum |
|---|---:|---:|---:|---:|
| Period (ms) | 10.346 | 12.259 | 15.499 | 40.545 |
| Release jitter (ms) | 1.186 | 4.477 | 18.296 | 31.623 |
| Execution scope above (ms) | 0.132 | 0.196 | 0.226 | 0.274 |
| Response (ms) | 1.322 | 4.626 | 18.437 | 31.778 |

27/1504 deadlines missed (1.795%), zero schedule resets. The difference between
small measured execution and larger response warrants investigating scheduling
and other load; this short uncontrolled run does not establish causality.

Manifest: `docs/experiments/host-timing-initial-idle-summary.json`.
Raw data: neighboring `host-timing-initial-idle-cycles.csv.gz` and `.jsonl.gz`.
Uncompressed originals are under ignored `backend/data/timing/2026-12-03-initial-idle/`.

Next: controlled scenarios, complete equivalent A/B implementations, alternate
run order, repeat measurements and validate local sensor/actuator timing with an
external reference. Keep the ESP32 interlock identical in both architectures.
