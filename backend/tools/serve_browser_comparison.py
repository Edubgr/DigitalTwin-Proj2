"""Exclusive Linux backend host for an explicitly authorized native-browser A/B.

Run inside a transient systemd control-group. Its outer supervisor MUST restore
the production service on exit. Prints BROWSER_MODE_READY, then accepts one JSON
result line on stdin per mode. It does not send robot motion commands itself.
"""

import argparse
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.compare_architectures import get, require_idle, stop_backend


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--serial-port", required=True)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--exclusive-port-confirmed", action="store_true")
    args = parser.parse_args()
    if not args.execute or not args.exclusive_port_confirmed or sys.platform != "linux":
        parser.error("Requires Linux, explicit authorization and exclusive USB ownership")
    try:
        with socket.create_connection(("127.0.0.1", 8000), timeout=0.5):
            pass
    except OSError:
        pass
    else:
        raise RuntimeError("A backend already owns the test port")
    args.output.mkdir(parents=True, exist_ok=False)
    result = {
        "scenario": "Native browser Path at 50%, 1 s delay, one matched-start pair",
        "runs": [],
        "status": "starting",
    }
    try:
        for mode in ("sequential", "concurrent"):
            folder = args.output / mode
            folder.mkdir()
            env = {
                **os.environ,
                "HOST_ARCHITECTURE": mode,
                "SERIAL_PORT": args.serial_port,
                "SERIAL_BAUDRATE": "115200",
                "MOVEIT_URL": "http://127.0.0.1:8081",
                "EXPERIMENT_DB": str(folder / "experiment.sqlite"),
            }
            run = {"architecture": mode, "status": "starting"}
            result["runs"].append(run)
            with (folder / "backend.log").open("w") as log:
                process = subprocess.Popen(
                    [
                        sys.executable,
                        "-m",
                        "uvicorn",
                        "main:app",
                        "--host",
                        "0.0.0.0",
                        "--port",
                        "8000",
                        "--workers",
                        "1",
                    ],
                    cwd=args.project / "backend",
                    env=env,
                    stdout=log,
                    stderr=log,
                )
                worker = None
                try:
                    deadline = time.monotonic() + 45
                    while True:
                        if process.poll() is not None:
                            raise RuntimeError("Test backend exited")
                        try:
                            health = get(8000, "/api/health")
                            require_idle(health, mode)
                            break
                        except (OSError, ValueError, RuntimeError):
                            if time.monotonic() > deadline:
                                raise RuntimeError("Backend was not ready")
                            time.sleep(0.25)
                    worker = (health["telemetry"].get("transport") or {}).get("worker_pid")
                    run.update(
                        {"backend_pid": process.pid, "worker_pid": worker, "initial_health": health}
                    )
                    print("BROWSER_MODE_READY " + mode, flush=True)
                    line = sys.stdin.readline()
                    if not line:
                        raise RuntimeError("Browser supervisor disconnected")
                    browser = json.loads(line)
                    run["browser_result"] = browser
                    final = get(8000, "/api/health")
                    run["final_health"] = final
                    if final["execution"]["running"] or final["telemetry"]["applied_command"] != [
                        0,
                        0,
                        0,
                    ]:
                        raise RuntimeError("STOP not confirmed at architecture handoff")
                    if not browser.get("ok") or not browser.get("stop_confirmed"):
                        raise RuntimeError(
                            "Browser run failed or matched initial pose was not qualified"
                        )
                    timing = get(8000, "/api/diagnostics/timing?limit=6000")
                    run["software"] = timing["software"]
                    run["status"] = "completed_native_timed_sequence"
                finally:
                    stop_backend(process)
                    if worker and Path(f"/proc/{worker}").exists():
                        raise RuntimeError("Serial transport survived backend shutdown")
                    (folder / "manifest.json").write_text(json.dumps(run, indent=2))
        result["status"] = "completed"
    except Exception as exc:
        result.update({"status": "failed", "error": str(exc)})
        raise
    finally:
        (args.output / "comparison.json").write_text(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
