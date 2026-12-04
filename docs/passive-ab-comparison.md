# Passive sequential/concurrent comparison protocol

This first controlled comparison is **idle only**. It does not exercise active
PID actuation, Path motion, planning, simulation, obstacle events or stopping
distance. No RUN/REARM is requested by the experiment tools.

## Fixed protocol

- Same Raspberry, USB device, firmware, model, gains and host source revision.
- Five paired repetitions, 60 s per architecture, 10 s warmup after readiness.
- Pair order AB, BA, AB, BA, AB (A sequential, B concurrent).
- Restart a fresh backend for each run on loopback port 8002, one Uvicorn worker.
- Production backend stopped for exclusive USB ownership; no browser on test port.
- Same 1 Hz GET timing/health collection and Linux resource sampling.
- No affinity, priority, artificial CPU load or control/firmware changes.
- MoveIt remains idle. Ordinary OS background work is not fully controlled.
- Abort on RUN, nonzero PWM, invalid/blocked telemetry, reboot, worker replacement,
  changed source/session identity or failed shutdown. Never merge partial runs.

`backend/tools/compare_architectures.py` requires Linux and explicit confirmation
that the production service has been stopped. The runner only uses GET requests.
Run under a transient systemd unit with `KillMode=control-group`; stop that unit
before restoring production, including on failures or SSH disconnect.

## Measurements

- Raw completed host cycles, 10 ms deadline misses, release jitter, observed period,
  response/execution duration and feedback age.
- Absolute measurement window: include cycles with start timestamps in `[t0,t0+D)`.
  Do not pad missing cycles or count the warmup period.
- CPU of backend **and all descendants**, including serial and IPC helpers. CPU
  percentages are normalized to one core (100% = one full core), using actual
  sample elapsed time and `/proc` CPU ticks. Host utilization is separate.
- Aggregate PSS where available. RSS sums are also retained but double-count
  shared pages and must not be presented as unique physical memory use.
- Temperature/frequency, memory availability, process affinity/scheduler, sampled
  throttling flags, health/boot identity and IPC drop counts.
- Collection gaps and raw artifact hashes. Same-host monotonic timestamps only.

The sampler itself adds load, and sampling another process has a cost. Identical
sampling rules are not a guarantee of identical overhead. CPU tick quantization
and 1 Hz environmental sampling also limit interpretation.

## Reproduce and analyze

After confirming exclusive port ownership on the Pi:

```bash
/home/eduardo/digitaltwin/.venv/bin/python backend/tools/compare_architectures.py \
  --project /home/eduardo/digitaltwin \
  --output /home/eduardo/digitaltwin/backend/data/timing/NEW-EXPERIMENT \
  --serial-port /dev/serial/by-id/ACTUAL-ESP32-IDENTITY \
  --duration 60 --warmup 10 --repetitions 5 --exclusive-port-confirmed
```

Use a new directory. Do not run this while the production backend owns the port.
Wrap launch/cleanup in service management as above; the Python script does not
stop or reconfigure production itself.

Offline analysis, without any robot connection:

```powershell
.\.venv\Scripts\python.exe backend/tools/analyze_comparison.py PATH-TO-EXPERIMENT
```

Outputs: `analysis.json`, `runs.csv`, `report.md`. Pooled percentiles are computed
from raw cycles, not averaged run percentiles. Paired differences are descriptive;
five pairs do not establish general statistical superiority. Execution scope differs
between architectures and is not end-to-end actuator latency or guaranteed WCET.

The protocol above was defined before collection. The completed 5 × 60 s results
are in [ab-idle-results.md](ab-idle-results.md). Raw data and reproducible analysis
are linked there; the operational service was restored with RUN off.
