"""Bounded, monotonic host-loop diagnostics. No serial I/O or disk writes."""

import math
import hashlib
import platform
import uuid
from collections import deque
from pathlib import Path


def distribution(values):
    values = sorted(values)
    if not values:
        return None

    def percentile(fraction):
        position = (len(values) - 1) * fraction
        left = int(position)
        right = min(left + 1, len(values) - 1)
        return values[left] + (values[right] - values[left]) * (position - left)

    return {
        "min": values[0],
        "median": percentile(0.5),
        "p95": percentile(0.95),
        "p99": percentile(0.99),
        "max_observed": values[-1],
    }


def summarize_cycles(rows):
    return {
        "samples": len(rows),
        "deadline_misses": sum(row["deadline_missed"] for row in rows),
        "deadline_miss_fraction": sum(row["deadline_missed"] for row in rows) / len(rows)
        if rows
        else None,
        "schedule_resets": sum(row["schedule_reset"] for row in rows),
        "metrics_ms": {
            key: distribution(row[key] for row in rows if row[key] is not None)
            for key in (
                "period_ms",
                "release_jitter_ms",
                "execution_ms",
                "response_ms",
                "feedback_age_ms",
            )
        },
    }


class LoopTiming:
    def __init__(self, interval, capacity=6000, architecture="current_asyncio_backend"):
        if not math.isfinite(interval) or interval <= 0 or capacity < 1:
            raise ValueError("Timing interval and capacity must be positive")
        self.interval = interval
        self.architecture = architecture
        self.rows = deque(maxlen=capacity)
        self.session_id = str(uuid.uuid4())
        sources = (
            "timing.py",
            "control.py",
            "serial_manager.py",
            "execution.py",
            "pid.py",
            "motor_controller.py",
            "config.py",
            "sequential_serial.py",
            "process_serial.py",
        )
        digest = hashlib.sha256()
        for name in sources:
            digest.update(name.encode())
            digest.update(Path(__file__).with_name(name).read_bytes())
        self.software = {
            "source_sha256": digest.hexdigest(),
            "source_files": list(sources),
            "python": platform.python_version(),
            "platform": platform.platform(),
        }
        self.total = self.deadline_misses = self.schedule_resets = 0
        self.previous_start = None

    def record(
        self,
        release,
        started,
        finished,
        telemetry,
        *,
        real_running=False,
        proximity_paused=False,
        simulation_running=False,
        schedule_reset=False,
    ):
        self.total += 1
        missed = finished > release + self.interval
        self.deadline_misses += missed
        self.schedule_resets += schedule_reset
        age = telemetry.get("age")
        age_ms = age * 1000 if isinstance(age, (float, int)) and math.isfinite(age) else None
        sensor = telemetry.get("proximity") or {}
        transport = telemetry.get("transport") or {}
        self.rows.append(
            {
                "cycle": self.total,
                "scheduled_release_s": release,
                "started_s": started,
                "finished_s": finished,
                "deadline_s": release + self.interval,
                "period_ms": (started - self.previous_start) * 1000
                if self.previous_start is not None
                else None,
                "release_jitter_ms": (started - release) * 1000,
                "execution_ms": (finished - started) * 1000,
                "response_ms": (finished - release) * 1000,
                "deadline_missed": missed,
                "schedule_reset": schedule_reset,
                "feedback_sequence": telemetry.get("sequence"),
                "feedback_age_ms": age_ms,
                "feedback_valid": bool(telemetry.get("valid")),
                "transport_rx_dropped_chunks": transport.get("rx_dropped_chunks", 0),
                "transport_worker_pid": transport.get("worker_pid"),
                "proximity_state": sensor.get("state", "unavailable"),
                "real_running": bool(real_running),
                "proximity_paused": bool(proximity_paused),
                "simulation_running": bool(simulation_running),
            }
        )
        self.previous_start = started

    def snapshot(self, *, after=None, limit=1000):
        # Caller is the event-loop owner. Summaries can run on a worker copy.
        rows = list(self.rows)
        selected = (
            [row for row in rows if row["cycle"] > after][:limit]
            if after is not None
            else rows[-limit:]
        )
        return {
            "schema": "host-loop-timing-v1",
            "session_id": self.session_id,
            "architecture": self.architecture,
            "software": dict(self.software),
            "clock": "time.perf_counter (host monotonic seconds)",
            "interval_ms": self.interval * 1000,
            "capacity": self.rows.maxlen,
            "latest_cycle": self.total,
            "oldest_retained_cycle": rows[0]["cycle"] if rows else None,
            "overwritten_total": max(0, self.total - self.rows.maxlen),
            "deadline_misses_total": self.deadline_misses,
            "schedule_resets_total": self.schedule_resets,
            "samples": selected,
        }
