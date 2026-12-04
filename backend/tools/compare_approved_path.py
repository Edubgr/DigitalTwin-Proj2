"""Supervised powered functional test: one approved two-pose cycle per mode.

Requires explicit authorization and exclusive USB ownership. Never adjusts PID,
PWM minimum, firmware or limits. A transient systemd control-group must enclose
this runner and restore the production service after all test processes exit.
"""

import argparse
import asyncio
import gzip
import hashlib
import json
import math
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import websockets

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from timing import summarize_cycles
from tools.compare_architectures import get, require_idle, stop_backend
from tools.run_approved_path import execute, plan_from_feedback


def validate_goals(approval, model):
    original, goals = approval["original_viewer_degrees"], approval["viewer_degrees"]
    if len(original) != 2 or len(goals) != 2 or approval["velocity_scale"] != 0.1:
        raise ValueError("Only the approved two-position test at 10% speed is allowed")
    for before, after in zip(original, goals, strict=True):
        if len(after) != len(model["joints"]) or len(before) != len(after):
            raise ValueError("Wrong joint count")
        for start, value, joint in zip(before, after, model["joints"], strict=True):
            if not math.isfinite(value) or abs(value - start) > 5:
                raise ValueError("Modified pose must stay within 5 degrees of the supplied pose")
            physical = joint["zero_degrees"] + joint["direction"] * value
            if not joint["min"] + 5 <= physical <= joint["max"] - 5:
                raise ValueError(
                    "Modified targets need at least 5 degrees of configured limit margin"
                )


async def measured_pose(port):
    async with websockets.connect(f"ws://127.0.0.1:{port}/ws") as ws:
        while True:
            message = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))
            if message.get("type") == "feedback":
                return message["joint_position"]


def run_mode(args, mode, approval):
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
    manifest = {"architecture": mode, "status": "starting", "approval": approval}
    worker = None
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
                str(args.port),
                "--workers",
                "1",
            ],
            cwd=args.project / "backend",
            env=env,
            stdout=log,
            stderr=log,
        )
        try:
            deadline = time.monotonic() + 45
            while True:
                if process.poll() is not None:
                    raise RuntimeError("Test backend exited")
                try:
                    health = get(args.port, "/api/health")
                    require_idle(health, mode)
                    break
                except (OSError, ValueError, RuntimeError):
                    if time.monotonic() >= deadline:
                        raise RuntimeError("Test backend not ready")
                    time.sleep(0.25)
            worker = (health["telemetry"].get("transport") or {}).get("worker_pid")
            if args.matched_start is not None:
                time.sleep(10)
                require_idle(get(args.port, "/api/health"), mode)
                manifest["idle_warmup_s"] = 10
            model = get(args.port, "/api/model")
            validate_goals(approval, model)
            current = asyncio.run(measured_pose(args.port))
            plans = []
            start = current
            preparation = None
            if args.matched_start is not None:
                for value, joint in zip(args.matched_start, model["joints"], strict=True):
                    physical = joint["zero_degrees"] + joint["direction"] * value
                    if (
                        not math.isfinite(value)
                        or not joint["min"] + 5 <= physical <= joint["max"] - 5
                    ):
                        raise ValueError(
                            "Matched initial pose needs finite values and 5 degree limit margins"
                        )
                prep_plan = plan_from_feedback(
                    f"ws://127.0.0.1:{args.port}/ws", current, args.matched_start, model, 0.1
                )
                preparation = {
                    "plan": prep_plan,
                    "target_viewer_degrees": args.matched_start,
                    "reference_viewer_degrees": args.reference_start or args.matched_start,
                }
                current = list(map(math.radians, args.matched_start))
            if args.shared_plans is not None:
                if args.shared_model != model["fingerprint"]:
                    raise RuntimeError("Robot model changed between matched-start runs")
                plans = args.shared_plans
            else:
                for goal in approval["viewer_degrees"]:
                    plan = plan_from_feedback(
                        f"ws://127.0.0.1:{args.port}/ws", current, goal, model, 0.1
                    )
                    plans.append(plan)
                    current = list(map(math.radians, goal))
                if preparation:
                    args.shared_plans = plans
                    args.shared_model = model["fingerprint"]
            bundle = {
                "source": "User-authorized nearby enlargement, bounded by approval envelope",
                "viewer_degrees": approval["viewer_degrees"],
                "velocity_scale": 0.1,
                "start_q": start,
                "model": model,
                "plans": plans,
            }
            if preparation:
                bundle["matched_start"] = preparation
                manifest["initial_pose_policy"] = {
                    "target_viewer_degrees": args.matched_start,
                    "pair_reference_viewer_degrees": preparation["reference_viewer_degrees"],
                    "tolerance_degrees": 2,
                    "stable_frames": 10,
                    "minimum_window_s": 0.4,
                    "maximum_window_range_degrees": 1,
                    "measurement_excludes_preparation": True,
                    "shared_first_plan_sha256": hashlib.sha256(
                        json.dumps(plans[0], sort_keys=True).encode()
                    ).hexdigest(),
                    "later_steps_replanned_from_feedback": True,
                }
            plan_path = folder / "approved-plan.json"
            plan_path.write_text(json.dumps(bundle, indent=2))
            manifest.update(
                {
                    "backend_pid": process.pid,
                    "worker_pid": worker,
                    "initial_viewer_degrees": list(map(math.degrees, start)),
                    "firmware": health["telemetry"]["firmware"],
                }
            )
            runner = SimpleNamespace(
                plan=plan_path,
                output=folder / "motion.json.gz",
                execute=True,
                url=f"ws://127.0.0.1:{args.port}/ws",
                architecture=mode,
                advance_on_nominal=True,
                approximate_arrival_degrees=8,
                replan_from_feedback=True,
            )
            print(f"MOTION START: {mode}; one cycle, no gripper", flush=True)
            asyncio.run(execute(runner))
            with gzip.open(runner.output, "rt") as stream:
                motion = json.load(stream)
            if motion["status"] != "completed" or not motion["stop_confirmed"]:
                raise RuntimeError("Cycle incomplete or STOP unconfirmed")
            if preparation:
                actual = motion["measurement_initial_viewer_degrees"]
                manifest["measurement_initial_viewer_degrees"] = actual
                manifest["preparation"] = motion["preparation"]
                if args.reference_start is None:
                    args.reference_start = actual
                else:
                    delta = [a - b for a, b in zip(actual, args.reference_start, strict=True)]
                    manifest["paired_initial_delta_degrees"] = delta
                    if max(map(abs, delta)) > 2:
                        raise RuntimeError("Measured initial poses differ by more than 2 degrees")
            final = get(args.port, "/api/health")
            if final["execution"]["running"] or final["telemetry"]["applied_command"] != [0, 0, 0]:
                raise RuntimeError("STOP not confirmed before architecture switch")
            timing = get(args.port, "/api/diagnostics/timing?limit=6000")
            first, last = motion["steps"][0]["started_s"], motion["steps"][-1]["finished_s"]
            rows = [row for row in timing["samples"] if first <= row["started_s"] <= last]
            manifest.update(
                {
                    "status": "completed_approximate_endpoints",
                    "stop_confirmed": True,
                    "software": timing["software"],
                    "timing": summarize_cycles(rows),
                    "steps": [
                        {k: v for k, v in step.items() if k != "plan"} for step in motion["steps"]
                    ],
                    "timing_window_complete": bool(
                        timing["samples"] and timing["samples"][0]["started_s"] <= first
                    ),
                    "final_telemetry": final["telemetry"],
                }
            )
            with gzip.open(folder / "timing.json.gz", "wt") as out:
                json.dump({**timing, "samples": rows, "summary": summarize_cycles(rows)}, out)
            print(f"MOTION DONE: {mode}; STOP confirmed", flush=True)
        except Exception as exc:
            manifest.update({"status": "failed", "error": str(exc)})
            raise
        finally:
            stop_backend(process)
            if worker and Path(f"/proc/{worker}").exists():
                manifest.update({"status": "failed", "error": "Transport survived shutdown"})
            (folder / "manifest.json").write_text(json.dumps(manifest, indent=2))
    if manifest["status"] == "failed":
        raise RuntimeError(manifest["error"])
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--approval", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--serial-port", required=True)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--exclusive-port-confirmed", action="store_true")
    parser.add_argument(
        "--matched-start",
        type=float,
        nargs=3,
        metavar=("BASE", "SHOULDER", "THIRD"),
        help="Explicitly authorized automatic preparation to common viewer angles, in degrees",
    )
    args = parser.parse_args()
    if not args.execute or not args.exclusive_port_confirmed or sys.platform != "linux":
        parser.error("Requires Linux, explicit physical execution and exclusive-port confirmation")
    try:
        with socket.create_connection(("127.0.0.1", args.port), timeout=0.5):
            pass
    except OSError:
        pass
    else:
        raise RuntimeError("A backend is already active; refusing a second port owner")
    args.project = args.project.resolve()
    args.output = args.output.resolve()
    approval = json.loads(args.approval.read_text())
    args.reference_start = None
    args.shared_plans = None
    args.shared_model = None
    args.output.mkdir(parents=True, exist_ok=False)
    result = {
        "scenario": "Powered functional test, one cycle per mode; approximate endpoints explicitly accepted",
        "initial_conditions_note": "Each mode starts from its measured pose, not an identical reset pose; not a controlled performance comparison",
        "runs": [],
    }
    if args.matched_start is not None:
        result["scenario"] = (
            "Powered two-goal functional comparison with automatic matched-start preparation"
        )
        result["initial_conditions_note"] = (
            "Initial poses gated within 2 degrees per joint; 10 fresh frames over >=0.4 s and <=1 degree range. Preparation excluded. Shared first plan; subsequent steps replan from actual feedback. One pair, not a statistical ranking."
        )
        result["matched_start_viewer_degrees"] = args.matched_start
    try:
        for mode in ("sequential", "concurrent"):
            result["runs"].append(run_mode(args, mode, approval))
        result["status"] = "completed"
    except Exception as exc:
        result.update({"status": "failed", "error": str(exc)})
        raise
    finally:
        (args.output / "comparison.json").write_text(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
