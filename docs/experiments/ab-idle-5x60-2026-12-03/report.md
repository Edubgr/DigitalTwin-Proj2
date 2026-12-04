# Passive sequential × concurrent comparison

Idle; RUN/simulation off; clear IR; no browser on test backend

5 runs × 60 s per mode; 10 s warmup; alternating paired order.

| Mode | Completed cycles | Misses / fraction | Jitter p99 (ms) | Period p99 (ms) | Median run CPU (% one core) | Median run PSS (MiB) |
|---|---:|---:|---:|---:|---:|---:|
| sequential | 30000 | 372 / 1.240% | 10.836 | 14.134 | 8.51 | 82.99 |
| concurrent | 30000 | 373 / 1.243% | 11.812 | 13.522 | 38.06 | 98.36 |

CPU includes backend and all descendant processes (including IPC resource helpers), not just the API PID.
Pooled quantiles are recalculated from raw cycles, never averaged run percentiles.

## Paired differences (concurrent minus sequential)

| Pair | Deadline miss rate (percentage points) | Jitter p99 (ms) | Mean CPU (percentage points) |
|---|---:|---:|---:|
| 1 | -0.017 | +0.058 | +29.39 |
| 2 | +0.083 | -2.988 | +29.50 |
| 3 | -0.033 | +2.453 | +29.86 |
| 4 | -0.033 | +0.077 | +29.54 |
| 5 | +0.017 | -3.916 | +29.95 |

## Limits

- Idle only: no active PID actuation, Path, simulation or planning
- Background OS work not fully controlled; same measurement cadence is not identical overhead
- Execution scopes differ: sequential includes serial I/O; concurrent offloads it
- Only completed host cycles are counted; these are not guaranteed WCET or actuator latencies
- RSS sums double-count shared pages; prefer aggregate PSS
- Five pairs support descriptive results, not a general claim of statistical superiority

## Environment warnings

No active throttling or process-tree changes were reported at the sampled points.

See `analysis.json`, `runs.csv`, per-run manifests/resources and compressed raw cycles for reproducibility.


Offline charts: [charts.html](charts.html).
