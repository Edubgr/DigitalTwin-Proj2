"""Durable, queued experiment manifests, samples and events (SQLite/WAL)."""

import base64
import json
import math
import queue
import sqlite3
import threading
import time
import uuid
from pathlib import Path


class ExperimentStore:
    def __init__(self, path):
        self.path = str(path)
        self.connection = None
        self.lock = threading.Lock()
        self.queue = queue.Queue(maxsize=20000)
        self.thread = None
        self.error = None

    def open(self):
        self.error = None
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.path, check_same_thread=False)
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.executescript("""
            CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, created REAL, manifest TEXT);
            CREATE TABLE IF NOT EXISTS samples (run_id TEXT, payload TEXT);
            CREATE TABLE IF NOT EXISTS events (run_id TEXT, created REAL, payload TEXT);
            CREATE TABLE IF NOT EXISTS artifacts (hash TEXT PRIMARY KEY, payload BLOB);
        """)
        self.connection.commit()
        self.thread = threading.Thread(target=self._write_loop, daemon=True)
        self.thread.start()

    def _put(self, operation):
        if self.error:
            raise OSError(self.error)
        try:
            self.queue.put_nowait(operation)
        except queue.Full as exc:
            self.error = "Recording queue exhausted; the experiment is no longer complete"
            raise OSError(self.error) from exc

    def start(self, manifest, artifacts=None):
        run_id = str(uuid.uuid4())
        manifest = dict(manifest)
        manifest["artifacts"] = {}
        for name, payload in (artifacts or {}).items():
            import hashlib

            digest = hashlib.sha256(payload).hexdigest()
            manifest["artifacts"][name] = digest
            self._put(("artifact", digest, payload))
        self._put(("run", run_id, json.dumps(manifest, allow_nan=False)))
        return run_id

    def sample(self, run_id, sample):
        self._put(("sample", run_id, json.dumps(sample, allow_nan=False)))

    def event(self, run_id, event):
        self._put(("event", run_id, json.dumps(event, allow_nan=False)))

    def _write_loop(self):
        while True:
            item = self.queue.get()
            if item is None:
                self.queue.task_done()
                return
            batch = [item]
            while len(batch) < 100:
                try:
                    item = self.queue.get_nowait()
                except queue.Empty:
                    break
                if item is None:
                    self.queue.task_done()
                    break
                batch.append(item)
            try:
                with self.lock:
                    for kind, run_id, payload in batch:
                        if kind == "artifact":
                            self.connection.execute(
                                "INSERT OR IGNORE INTO artifacts VALUES (?,?)",
                                (run_id, sqlite3.Binary(payload)),
                            )
                        elif kind == "run":
                            self.connection.execute(
                                "INSERT INTO runs VALUES (?,?,?)", (run_id, time.time(), payload)
                            )
                        elif kind == "sample":
                            self.connection.execute(
                                "INSERT INTO samples VALUES (?,?)", (run_id, payload)
                            )
                        else:
                            self.connection.execute(
                                "INSERT INTO events VALUES (?,?,?)", (run_id, time.time(), payload)
                            )
                    self.connection.commit()
            except sqlite3.Error as exc:
                self.error = str(exc)
            finally:
                for _ in batch:
                    self.queue.task_done()

    def list_runs(self):
        with self.lock:
            return [
                {"id": row[0], "created": row[1], "manifest": json.loads(row[2])}
                for row in self.connection.execute(
                    "SELECT id,created,manifest FROM runs ORDER BY created DESC LIMIT 100"
                )
            ]

    def get(self, run_id):
        with self.lock:
            row = self.connection.execute(
                "SELECT manifest FROM runs WHERE id=?", (run_id,)
            ).fetchone()
            if row is None:
                return None
            samples = [
                json.loads(item[0])
                for item in self.connection.execute(
                    "SELECT payload FROM samples WHERE run_id=? ORDER BY rowid", (run_id,)
                )
            ]
            events = [
                json.loads(item[0])
                for item in self.connection.execute(
                    "SELECT payload FROM events WHERE run_id=? ORDER BY rowid", (run_id,)
                )
            ]
            manifest = json.loads(row[0])
            artifacts = {}
            for digest in set(manifest.get("artifacts", {}).values()):
                artifact = self.connection.execute(
                    "SELECT payload FROM artifacts WHERE hash=?", (digest,)
                ).fetchone()
                artifacts[digest] = (
                    base64.b64encode(artifact[0]).decode("ascii") if artifact else None
                )
            metrics = summarize(samples)
            metadata = manifest.get("model") or {}
            metrics["sensors_calibrated"] = bool(metadata.get("sensors_calibrated", False))
            metrics["actuators_calibrated"] = bool(metadata.get("actuators_calibrated", False))
            metrics["time_qualities"] = sorted(
                {sample.get("telemetry", {}).get("time_quality", "unknown") for sample in samples}
            )
            return {
                "run_id": run_id,
                "manifest": manifest,
                "artifacts_base64": artifacts,
                "samples": samples,
                "events": events,
                "metrics": metrics,
                "storage_error": self.error,
                "recording_complete": self.error is None
                and any(
                    event.get("type") in ("recording_stopped", "stop", "fault") for event in events
                ),
                "outcome": events[-1] if events else None,
            }

    def close(self):
        if self.thread:
            self.queue.join()
            self.queue.put(None)
            self.thread.join(timeout=5)
        if self.connection:
            self.connection.close()


def summarize(samples):
    valid = [sample for sample in samples if sample.get("residual") is not None]
    count = len(valid)
    joints = len(valid[0]["residual"]) if valid else 0
    result = {
        "samples": len(samples),
        "comparable_samples": count,
        "rmse_degrees": [
            math.sqrt(sum(sample["residual"][index] ** 2 for sample in valid) / count)
            for index in range(joints)
        ],
        "max_error_degrees": [
            max(abs(sample["residual"][index]) for sample in valid) for index in range(joints)
        ],
    }
    if len(samples) >= 2:
        duration = samples[-1]["time"] - samples[0]["time"]
        simulated = (samples[-1].get("simulation") or {}).get("time", 0) - (
            samples[0].get("simulation") or {}
        ).get("time", 0)
        result["simulation_real_time_factor"] = simulated / duration if duration > 0 else None
    return result
