"""Pi-only passive A/B runner. GET requests only; never enables RUN or REARM.

Stop the production service externally, and restore it with a shell EXIT trap.
The runner refuses to run without explicit exclusive-port confirmation.
"""

import argparse
import gzip
import hashlib
import importlib.metadata
import json
import os
import platform
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from timing import summarize_cycles


def run_order(repetitions):
    return [
        (pair + 1, mode)
        for pair in range(repetitions)
        for mode in (
            ("sequential", "concurrent") if pair % 2 == 0 else ("concurrent", "sequential")
        )
    ]


def get(port, path):
    with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=8) as response:
        return json.load(response)


def require_idle(health, mode):
    if (
        not health["backend_ready"]
        or health["execution"]["architecture"] != mode
        or health["execution"]["running"]
        or not health["telemetry"]["valid"]
        or health["telemetry"]["applied_command"] != [0, 0, 0]
        or not health["telemetry"]["proximity"]["valid"]
        or health["telemetry"]["proximity"]["state"] != "clear"
    ):
        raise RuntimeError(
            "Passive experiment requires valid clear telemetry, RUN off and PWM zero"
        )


def read_process(pid, detailed=True):
    try:
        directory = Path(f"/proc/{pid}")
        fields = (directory / "stat").read_text().rsplit(") ", 1)[1].split()
        pss = None
        if detailed:
            try:
                for line in (directory / "smaps_rollup").read_text().splitlines():
                    if line.startswith("Pss:"):
                        pss = int(line.split()[1]) * 1024
            except (OSError, PermissionError):
                pass
        return {
            "pid": pid,
            "ppid": int(fields[1]),
            "start_ticks": int(fields[19]),
            "cpu_ticks": int(fields[11]) + int(fields[12]),
            "rss_bytes": int(fields[21]) * os.sysconf("SC_PAGE_SIZE"),
            "pss_bytes": pss,
            "scheduler": os.sched_getscheduler(pid) if detailed else None,
            "affinity": sorted(os.sched_getaffinity(pid)) if detailed else None,
        }
    except (OSError, ValueError, ProcessLookupError):
        return None


def resource_sample(root):
    processes = {}
    for directory in Path("/proc").iterdir():
        if directory.name.isdigit():
            row = read_process(int(directory.name), detailed=False)
            if row:
                processes[row["pid"]] = row
    wanted = {root}
    while True:
        expanded = wanted | {pid for pid, row in processes.items() if row["ppid"] in wanted}
        if expanded == wanted:
            break
        wanted = expanded
    rows = [row for pid in sorted(wanted) if (row := read_process(pid)) is not None]
    cpu = list(map(int, Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))

    def number(path, scale=1):
        try:
            return float(Path(path).read_text().strip()) / scale
        except (OSError, ValueError):
            return None

    memory = {
        line.split(":")[0]: int(line.split()[1]) * 1024
        for line in Path("/proc/meminfo").read_text().splitlines()
        if line.startswith(("MemTotal:", "MemAvailable:"))
    }
    return {
        "at_s": time.perf_counter(),
        "processes": rows,
        "rss_sum_bytes": sum(row["rss_bytes"] for row in rows),
        "pss_sum_bytes": sum(row["pss_bytes"] for row in rows)
        if rows and all(row["pss_bytes"] is not None for row in rows)
        else None,
        "host_cpu_ticks": sum(cpu),
        "host_idle_ticks": cpu[3] + cpu[4],
        "temperature_c": number("/sys/class/thermal/thermal_zone0/temp", 1000),
        "frequency_mhz": number("/sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq", 1000),
        "memory": memory,
    }


def throttle():
    try:
        result = subprocess.run(
            ["vcgencmd", "get_throttled"], capture_output=True, text=True, timeout=2, check=True
        )
        return int(result.stdout.strip().split("=")[1], 16)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def stop_backend(process):
    if process.poll() is None:
        process.send_signal(signal.SIGINT)
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


def collect_run(args, index, pair, mode):
    folder = args.output / f"{index:02d}-{mode}"
    folder.mkdir()
    environment = {
        **os.environ,
        "HOST_ARCHITECTURE": mode,
        "SERIAL_PORT": args.serial_port,
        "SERIAL_BAUDRATE": "115200",
        "MOVEIT_URL": "http://127.0.0.1:8081",
        "EXPERIMENT_DB": str(folder / "experiment.sqlite"),
    }
    rows = []
    resources = []
    health_rows = []
    manifest = {
        "index": index,
        "pair": pair,
        "architecture": mode,
        "status": "starting",
        "requested_duration_s": args.duration,
        "warmup_s": args.warmup,
        "poll_interval_s": 1,
        "collection_gaps": 0,
    }
    worker_pid = None
    with (folder / "backend.log").open("w") as log:
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(args.port),
                "--workers",
                "1",
            ],
            cwd=args.project / "backend",
            env=environment,
            stdout=log,
            stderr=log,
        )
        manifest["backend_pid"] = process.pid
        try:
            startup_deadline = time.monotonic() + 45
            while True:
                if process.poll() is not None:
                    raise RuntimeError("Backend exited during startup")
                try:
                    health = get(args.port, "/api/health")
                    require_idle(health, mode)
                    break
                except (OSError, ValueError, RuntimeError):
                    if time.monotonic() >= startup_deadline:
                        raise RuntimeError("Backend did not reach passive readiness")
                    time.sleep(0.25)
            warmup_end = time.monotonic() + args.warmup
            while time.monotonic() < warmup_end:
                require_idle(get(args.port, "/api/health"), mode)
                time.sleep(min(1, max(0, warmup_end - time.monotonic())))
            health = get(args.port, "/api/health")
            require_idle(health, mode)
            boot = health["telemetry"]["boot_id"]
            worker_pid = (health["telemetry"].get("transport") or {}).get("worker_pid")
            if mode == "concurrent" and (worker_pid is None or worker_pid == process.pid):
                raise RuntimeError("Concurrent transport must have a distinct process")
            baseline = get(args.port, "/api/diagnostics/timing?limit=1")
            manifest.update(
                {
                    "session_id": baseline["session_id"],
                    "software": baseline["software"],
                    "interval_ms": baseline["interval_ms"],
                    "serial_worker_pid": worker_pid,
                    "firmware_banner": health["telemetry"]["firmware"],
                    "throttled_start": throttle(),
                }
            )
            cursor = baseline["latest_cycle"]
            started = time.perf_counter()
            end = started + args.duration
            manifest.update(
                {"window_start_s": started, "window_end_s": end, "status": "collecting"}
            )
            resources.append(resource_sample(process.pid))
            next_poll = started + 1
            with (folder / "cycles.jsonl").open("w") as stream:
                while True:
                    time.sleep(max(0, min(next_poll, end) - time.perf_counter()))
                    timing = get(args.port, f"/api/diagnostics/timing?after={cursor}&limit=6000")
                    if (
                        timing["session_id"] != baseline["session_id"]
                        or timing["software"] != baseline["software"]
                    ):
                        raise RuntimeError("Backend session or source identity changed during run")
                    for row in timing["samples"]:
                        if row["cycle"] <= cursor:
                            continue
                        manifest["collection_gaps"] += max(0, row["cycle"] - cursor - 1)
                        cursor = row["cycle"]
                        if not started <= row["started_s"] < end:
                            continue
                        if (
                            row["real_running"]
                            or row["simulation_running"]
                            or not row["feedback_valid"]
                            or row["proximity_state"] != "clear"
                        ):
                            raise RuntimeError(
                                "Observed cycle violated passive controlled conditions"
                            )
                        rows.append(row)
                        stream.write(json.dumps(row, allow_nan=False) + "\n")
                    stream.flush()
                    health = get(args.port, "/api/health")
                    require_idle(health, mode)
                    if health["telemetry"]["boot_id"] != boot:
                        raise RuntimeError("ESP32 restarted/reconnected during measurement")
                    transport = health["telemetry"].get("transport")
                    if mode == "concurrent" and (
                        not transport
                        or transport["worker_pid"] != worker_pid
                        or not transport["worker_alive"]
                    ):
                        raise RuntimeError("Serial transport changed during measurement")
                    health_rows.append(
                        {
                            "at_s": time.perf_counter(),
                            "valid": health["telemetry"]["valid"],
                            "pwm": health["telemetry"]["applied_command"],
                            "boot_id": boot,
                            "invalid_frames": health["telemetry"]["invalid_frames"],
                            "transport": transport,
                        }
                    )
                    resources.append(resource_sample(process.pid))
                    if time.perf_counter() >= end:
                        break
                    next_poll += 1
            manifest.update(
                {
                    "status": "completed",
                    "throttled_end": throttle(),
                    "collection_elapsed_s": time.perf_counter() - started,
                }
            )
        except Exception as exc:
            manifest.update({"status": "failed", "error": str(exc)})
            raise
        finally:
            stop_backend(process)
            if worker_pid and Path(f"/proc/{worker_pid}").exists():
                manifest.update(
                    {"status": "failed", "error": "Serial worker survived backend shutdown"}
                )
            manifest["summary"] = summarize_cycles(rows)
            (folder / "manifest.json").write_text(json.dumps(manifest, indent=2))
            for name, value in (("resources.json", resources), ("health.json", health_rows)):
                (folder / name).write_text(json.dumps(value))
            raw = folder / "cycles.jsonl"
            if raw.exists():
                with gzip.open(folder / "cycles.jsonl.gz", "wb") as out:
                    out.write(raw.read_bytes())
    if manifest["status"] != "completed":
        raise RuntimeError(manifest.get("error", "Run incomplete"))
    return manifest


def execute(args):
    if sys.platform != "linux" or not args.exclusive_port_confirmed:
        raise RuntimeError(
            "Run on the Pi only after stopping production and confirming exclusive serial ownership"
        )
    for port in {8000, args.port}:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                pass
        except OSError:
            continue
        raise RuntimeError(f"Port {port} is already active; refusing another backend")
    args.output.mkdir(parents=True, exist_ok=False)
    sources = {
        str(path.relative_to(args.project)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in (args.project / "backend").rglob("*.py")
        if not {"tests", "data", "__pycache__"}.intersection(
            path.relative_to(args.project / "backend").parts
        )
    }
    for path in (
        args.project / "espcontrol.ino",
        args.project / "proximity_guard.h",
        args.project / "backend/robot_profile.yaml",
        args.project / "backend/pid_config.json",
        args.project / "backend/physical_pid_config.json",
    ):
        if path.exists():
            sources[str(path.relative_to(args.project))] = hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
    plan = {
        "schema": "passive-architecture-comparison-v1",
        "scenario": "Idle; RUN/simulation off; clear IR; no browser on test backend",
        "duration_s": args.duration,
        "warmup_s": args.warmup,
        "repetitions": args.repetitions,
        "order": run_order(args.repetitions),
        "serial_port": args.serial_port,
        "clock_ticks_per_second": os.sysconf("SC_CLK_TCK"),
        "cpu_count": os.cpu_count(),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "sources": sources,
        "dependencies": {
            name: importlib.metadata.version(name)
            for name in ("fastapi", "uvicorn", "numpy", "mujoco", "pyserial")
        },
        "load_notes": "Same 1 Hz GET collection and resource sampling; MoveIt idle; uncontrolled OS background work remains",
        "runs": [],
    }
    try:
        for index, (pair, mode) in enumerate(run_order(args.repetitions), 1):
            print(f"START {index}/{2 * args.repetitions}: pair {pair}, {mode}", flush=True)
            manifest = collect_run(args, index, pair, mode)
            if plan["runs"] and manifest["software"] != plan["runs"][0]["software"]:
                raise RuntimeError("Source/platform identity differs between modes")
            plan["runs"].append(manifest)
            (args.output / "comparison.json").write_text(json.dumps(plan, indent=2))
            print(
                f"DONE {mode}: {manifest['summary']['samples']} cycles, {manifest['summary']['deadline_misses']} misses",
                flush=True,
            )
        plan["status"] = "completed"
    except Exception as exc:
        plan.update({"status": "failed", "error": str(exc)})
        raise
    finally:
        (args.output / "comparison.json").write_text(json.dumps(plan, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--serial-port", required=True)
    parser.add_argument("--port", type=int, default=8002)
    parser.add_argument("--duration", type=float, default=60)
    parser.add_argument("--warmup", type=float, default=10)
    parser.add_argument("--repetitions", type=int, default=5)
    parser.add_argument("--exclusive-port-confirmed", action="store_true")
    args = parser.parse_args()
    args.project = args.project.resolve()
    args.output = args.output.resolve()
    if not (
        0 < args.duration <= 600
        and 0 <= args.warmup <= 120
        and 1 <= args.repetitions <= 10
        and 1024 <= args.port <= 65535
    ):
        parser.error("Invalid duration, warmup, repetitions or port")
    execute(args)


if __name__ == "__main__":
    main()
