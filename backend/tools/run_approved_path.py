"""Explicitly authorized, single-cycle physical Path runner with mandatory STOP.

Input is a previously collision-checked plan bundle, not generated test targets.
Never use without a supervising operator and a clear physical workspace.
"""

import argparse
import asyncio
import gzip
import json
import math
import time
import urllib.request
from pathlib import Path

import websockets

# Matches JointConstraint tolerance in moveit_bridge/bridge_node.py.
MOVEIT_GOAL_TOLERANCE_RAD = 0.01


def validate_plan(plan, degrees, model):
    if not plan.get("ok") or not plan.get("points"):
        raise ValueError(
            "Plan was not accepted by MoveIt: "
            + str(plan.get("error", "No valid trajectory returned"))
        )
    end = plan["points"][-1]["q"]
    if any(
        abs(q - math.radians(v)) > MOVEIT_GOAL_TOLERANCE_RAD + 1e-6
        for q, v in zip(end, degrees, strict=True)
    ):
        raise ValueError("Plan target differs from the operator's approved position")
    for q, joint in zip(end, model["joints"], strict=True):
        position = joint["zero_degrees"] + joint["direction"] * math.degrees(q)
        if not joint["min"] <= position <= joint["max"]:
            raise ValueError("Approved target outside configured joint limits")


def plan_from_feedback(url, current, degrees, model, scale):
    base = url.replace("ws://", "http://").replace("wss://", "https://").removesuffix("/ws")
    limits = [
        sorted(
            math.radians((j[edge] - j["zero_degrees"]) * j["direction"]) for edge in ("min", "max")
        )
        for j in model["joints"]
    ]
    payload = {
        "start": current,
        "goal": {"type": "joint", "q": [math.radians(v) for v in degrees]},
        "limits": limits,
        "velocity_scale": scale,
        "acceleration_scale": scale,
        "model_id": model["fingerprint"],
    }
    request = urllib.request.Request(
        base + "/api/moveit/plan",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=40) as response:
        plan = json.load(response)
    validate_plan(plan, degrees, model)
    return plan


def approximate_finish_allowed(elapsed, duration, target, measured, tolerance):
    return (
        elapsed >= duration + 1
        and max(abs(a - b) for a, b in zip(target, measured, strict=True)) <= tolerance
    )


def matched_start_window(samples, target, reference, tolerance=2.0):
    """Ten fresh frames over >=0.4 s, <=1 degree range, <=2 degree offsets."""
    if len(samples) < 10:
        return False
    window = samples[-10:]
    if window[-1]["host_s"] - window[0]["host_s"] < 0.4:
        return False
    for i in range(len(target)):
        values = [s["viewer_degrees"][i] for s in window]
        if not all(math.isfinite(v) for v in values):
            return False
        if max(values) - min(values) > 1.0:
            return False
        if any(abs(v - target[i]) > tolerance or abs(v - reference[i]) > tolerance for v in values):
            return False
    return True


def validate_sweep_bundle(bundle):
    guard = bundle.get("sweep_guard")
    if not guard:
        return
    initial = guard["initial_viewer_degrees"]
    if len(initial) != 3 or bundle["model"]["joints"][-1]["name"] != "relink2":
        raise ValueError("Last-joint sweep requires the approved three-joint robot")
    if not bundle.get("expected_physical_pid"):
        raise ValueError("Last-joint sweep requires explicit physical PID verification")
    for goal, endpoint, plan in zip(
        bundle["viewer_degrees"], (5, 265), bundle["plans"], strict=True
    ):
        if any(abs(goal[i] - initial[i]) > 1e-6 for i in (0, 1)):
            raise ValueError("Sweep goals must keep base and shoulder references fixed")
        joint = bundle["model"]["joints"][2]
        if abs(joint["zero_degrees"] + joint["direction"] * goal[2] - endpoint) > 1e-6:
            raise ValueError("Only the approved 5 and 265 degree endpoints are allowed")
        for point in plan["points"]:
            if any(abs(math.degrees(point["q"][i]) - initial[i]) > 0.5001 for i in (0, 1)):
                raise ValueError("Sweep plan moves base or shoulder beyond the approved corridor")
            theta = joint["zero_degrees"] + joint["direction"] * math.degrees(point["q"][2])
            if not 5 - 0.01 <= theta <= 265 + 0.01:
                raise ValueError("Sweep plan exceeds the approved last-joint range")


async def execute(args):
    if not args.execute:
        raise ValueError("Physical movement requires explicit --execute authorization")
    bundle = json.loads(args.plan.read_text())
    validate_sweep_bundle(bundle)
    model = bundle["model"]
    plans = bundle["plans"]
    approximate = getattr(args, "advance_on_nominal", False)
    tolerance = getattr(args, "approximate_arrival_degrees", 8.0)
    if not 0 < tolerance <= 8:
        raise ValueError("Approximate arrival tolerance must be in (0, 8] degrees")
    if len(plans) != 2 or bundle["velocity_scale"] > 0.1:
        raise ValueError(
            "This approved test requires exactly two plans at no more than 10% velocity"
        )
    state = {"feedback": None, "session": None, "error": None}
    event = asyncio.Event()
    pending = {}
    result = {
        "status": "preflight",
        "architecture": args.architecture,
        "approved_viewer_degrees": bundle["viewer_degrees"],
        "velocity_scale": bundle["velocity_scale"],
        "cycles_requested": 1,
        "gripper_requested": False,
        "steps": [],
        "samples": [],
        "stop_confirmed": False,
        "advance_on_nominal": approximate,
        "approximate_arrival_degrees": tolerance if approximate else None,
    }
    started = time.perf_counter()
    attempted_run = False
    async with websockets.connect(args.url) as ws:

        async def reader():
            try:
                async for raw in ws:
                    message = json.loads(raw)
                    kind = message.get("type")
                    if kind == "welcome":
                        state["session"] = message["session_id"]
                    if kind == "feedback":
                        state["feedback"] = message
                        result["samples"].append(
                            {
                                "host_s": time.perf_counter(),
                                "timestamp": message["timestamp"],
                                "position": message["position"],
                                "joint_position": message["joint_position"],
                                "pwm": message["pwm"],
                                "telemetry": message["telemetry"],
                                "trajectory": message["execution"]["trajectory"],
                                "real_running": message["execution"]["real_running"],
                                "proximity_paused": message["execution"].get(
                                    "proximity_paused", False
                                ),
                                "physical_pid": message.get("physical_pid"),
                            }
                        )
                        if (
                            attempted_run
                            and bundle.get("expected_physical_pid") is not None
                            and message.get("physical_pid") != bundle["expected_physical_pid"]
                        ):
                            state["error"] = "Physical PID gains changed or are missing during test"
                    key = message.get("request_id") or (
                        "arming" if kind == "execution_ack" else None
                    )
                    if kind == "error":
                        state["error"] = str(message.get("error"))
                        for future in pending.values():
                            if not future.done():
                                future.set_exception(RuntimeError(state["error"]))
                    elif key in pending and not pending[key].done():
                        pending[key].set_result(message)
                    event.set()
            except Exception as exc:
                state["error"] = str(exc)
                event.set()

        async def heartbeat():
            while True:
                await ws.send(json.dumps({"type": "heartbeat"}))
                await asyncio.sleep(0.5)

        async def wait_frame():
            if state["error"]:
                raise RuntimeError(state["error"])
            if time.perf_counter() - started > 120:
                raise TimeoutError("Single-cycle test exceeded 120 seconds")
            event.clear()
            try:
                await asyncio.wait_for(event.wait(), timeout=0.2)
            except asyncio.TimeoutError:
                pass
            if state["error"]:
                raise RuntimeError(state["error"])
            return state["feedback"]

        async def request(payload, key, timeout):
            future = asyncio.get_running_loop().create_future()
            pending[key] = future
            await ws.send(json.dumps(payload))
            try:
                return await asyncio.wait_for(future, timeout=timeout)
            finally:
                pending.pop(key, None)

        receiver = asyncio.create_task(reader())
        beat = asyncio.create_task(heartbeat())
        try:
            while state["feedback"] is None:
                await wait_frame()
            feedback = state["feedback"]
            execution = feedback["execution"]
            if (
                not feedback["hardware_ready"]
                or execution["running"]
                or execution["owner_id"] is not None
            ):
                raise RuntimeError("Hardware must be ready and idle with no other operator")
            if execution["architecture"] != args.architecture:
                raise RuntimeError("Unexpected host architecture")
            if bundle.get("expected_physical_pid") is not None:
                result["expected_physical_pid"] = bundle["expected_physical_pid"]
                result["initial_physical_pid"] = feedback.get("physical_pid")
                if feedback.get("physical_pid") != bundle["expected_physical_pid"]:
                    raise RuntimeError(
                        "Physical PID gains do not match the approved test configuration"
                    )
            if max(
                abs(a - b)
                for a, b in zip(feedback["joint_position"], bundle["start_q"], strict=True)
            ) > math.radians(3):
                raise RuntimeError(
                    "Physical pose changed more than 3 degrees since planning; replan before RUN"
                )
            for plan, degrees in zip(plans, bundle["viewer_degrees"], strict=True):
                validate_plan(plan, degrees, model)
            preparation = bundle.get("matched_start")
            if preparation:
                validate_plan(preparation["plan"], preparation["target_viewer_degrees"], model)
            attempted_run = True
            await request(
                {"type": "start_execution", "mode": "real", "hold_current": True}, "arming", 4
            )
            result["status"] = "executing"
            if preparation:
                key = "matched-start-preparation"
                prep = {
                    "started_s": time.perf_counter(),
                    "plan": preparation["plan"],
                    "target_viewer_degrees": preparation["target_viewer_degrees"],
                    "reference_viewer_degrees": preparation["reference_viewer_degrees"],
                    "accepted": False,
                    "window": [],
                }
                result["preparation"] = prep
                ack = await request(
                    {
                        "type": "start_real_trajectory",
                        "request_id": key,
                        "joint_names": [j["name"] for j in model["joints"]],
                        "points": preparation["plan"]["points"],
                        "simulate": False,
                        "model_id": model["fingerprint"],
                    },
                    key,
                    5,
                )
                if ack["type"] != "physical_ack":
                    raise RuntimeError("Matched-start preparation was not acknowledged")
                prep_run_id = ack["execution"]["trajectory"]["run_id"]
                duration = preparation["plan"]["points"][-1]["t"]
                window = []
                last_sequence = None
                tracking_bad_at = None
                while True:
                    frame = await wait_frame()
                    now = time.perf_counter()
                    ex = frame["execution"]
                    if not frame["telemetry"]["valid"] or not ex["real_running"]:
                        raise RuntimeError("Valid physical feedback or RUN lost during preparation")
                    if ex.get("proximity_paused") or ex.get("proximity_resuming"):
                        raise RuntimeError("Presence interrupted matched-start preparation")
                    if now - prep["started_s"] > duration + 10:
                        raise TimeoutError(
                            "Stable matched initial pose was not reached; no comparison collected"
                        )
                    trajectory = ex["trajectory"]
                    if trajectory.get("run_id") != prep_run_id:
                        continue
                    if trajectory.get("phase") == "cancelled" or any(
                        w.get("code") in ("motor_not_moving", "arrival_timeout")
                        for w in ex["warnings"]
                    ):
                        raise RuntimeError("Preparation movement warning or cancellation")
                    reference = trajectory.get("reference", [])
                    if (
                        len(reference) == len(frame["position"])
                        and max(
                            abs(a - b) for a, b in zip(reference, frame["position"], strict=True)
                        )
                        > 10
                    ):
                        if tracking_bad_at is None:
                            tracking_bad_at = now
                        elif now - tracking_bad_at > 0.5:
                            raise RuntimeError(
                                "Preparation tracking error exceeded 10 degrees for 0.5 seconds"
                            )
                    else:
                        tracking_bad_at = None
                    seq = frame["telemetry"]["sequence"]
                    if seq == last_sequence:
                        continue
                    last_sequence = seq
                    window.append(
                        {
                            "host_s": now,
                            "sequence": seq,
                            "viewer_degrees": list(map(math.degrees, frame["joint_position"])),
                        }
                    )
                    window = window[-10:]
                    prep["window"] = window
                    if now - prep["started_s"] >= duration and matched_start_window(
                        window, prep["target_viewer_degrees"], prep["reference_viewer_degrees"]
                    ):
                        prep.update(
                            {
                                "accepted": True,
                                "finished_s": now,
                                "measured_viewer_degrees": window[-1]["viewer_degrees"],
                            }
                        )
                        print(
                            "PREPARATION: stable matched initial pose accepted; measurement starts next",
                            flush=True,
                        )
                        break
            for index, plan in enumerate(plans, 1):
                while state["feedback"]["execution"].get("proximity_paused"):
                    await wait_frame()
                if getattr(args, "replan_from_feedback", False) and not (
                    preparation and index == 1
                ):
                    plan = await asyncio.to_thread(
                        plan_from_feedback,
                        args.url,
                        state["feedback"]["joint_position"],
                        bundle["viewer_degrees"][index - 1],
                        model,
                        bundle["velocity_scale"],
                    )
                key = f"approved-step-{index}"
                if preparation and index == 1:
                    actual = list(map(math.degrees, state["feedback"]["joint_position"]))
                    if any(
                        abs(a - b) > 2 or abs(a - c) > 2
                        for a, b, c in zip(
                            actual,
                            preparation["target_viewer_degrees"],
                            preparation["reference_viewer_degrees"],
                            strict=True,
                        )
                    ):
                        raise RuntimeError(
                            "Initial pose drifted before measured trajectory dispatch"
                        )
                    result["measurement_initial_viewer_degrees"] = actual
                payload = {
                    "type": "start_real_trajectory",
                    "request_id": key,
                    "joint_names": [j["name"] for j in model["joints"]],
                    "points": plan["points"],
                    "simulate": False,
                    "model_id": model["fingerprint"],
                }
                ack = await request(payload, key, 5)
                if ack["type"] == "physical_deferred":
                    while state["feedback"]["execution"].get("proximity_paused"):
                        await wait_frame()
                    ack = await request(payload, key, 5)
                if ack["type"] != "physical_ack":
                    raise RuntimeError("Trajectory was not acknowledged")
                run_id = ack["execution"]["trajectory"]["run_id"]
                step = {
                    "index": index,
                    "run_id": run_id,
                    "planned_duration_s": plan["points"][-1]["t"],
                    "started_s": time.perf_counter(),
                    "arrived": False,
                    "plan": plan,
                    "start_measured_position": state["feedback"]["position"],
                }
                result["steps"].append(step)
                print(f"STEP {index}: physical trajectory accepted", flush=True)
                active_elapsed = 0
                previous = time.perf_counter()
                tracking_bad_at = None
                fixed_joint_bad_at = None
                while True:
                    feedback = await wait_frame()
                    now = time.perf_counter()
                    execution = feedback["execution"]
                    if not execution.get("proximity_paused"):
                        active_elapsed += now - previous
                    previous = now
                    if not feedback["telemetry"]["valid"] or not execution["real_running"]:
                        raise RuntimeError("Physical RUN or valid feedback was lost")
                    if bundle.get("sweep_guard"):
                        initial = bundle["sweep_guard"]["initial_viewer_degrees"]
                        actual = list(map(math.degrees, feedback["joint_position"]))
                        if not 2 <= feedback["position"][2] <= 268:
                            raise RuntimeError(
                                "Last-joint measured position approached the physical range boundary"
                            )
                        if any(abs(actual[i] - initial[i]) > 2 for i in (0, 1)):
                            if fixed_joint_bad_at is None:
                                fixed_joint_bad_at = now
                            elif now - fixed_joint_bad_at > 0.5:
                                raise RuntimeError(
                                    "Base or shoulder drift exceeded 2 degrees for 0.5 seconds"
                                )
                        else:
                            fixed_joint_bad_at = None
                    if active_elapsed > step["planned_duration_s"] + (3 if approximate else 10):
                        raise TimeoutError(
                            "Physical arrival not confirmed; STOP instead of advancing"
                        )
                    trajectory = execution["trajectory"]
                    if trajectory["run_id"] != run_id:
                        continue
                    if trajectory["phase"] == "cancelled":
                        raise RuntimeError(trajectory.get("error"))
                    if any(
                        w.get("code") in ("motor_not_moving", "arrival_timeout")
                        for w in execution["warnings"]
                    ):
                        raise RuntimeError("Movement/arrival warning; stopping supervised test")
                    reference = trajectory.get("reference", [])
                    if (
                        len(reference) == len(feedback["position"])
                        and max(
                            abs(a - b) for a, b in zip(reference, feedback["position"], strict=True)
                        )
                        > 10
                    ):
                        if tracking_bad_at is None:
                            tracking_bad_at = now
                        elif now - tracking_bad_at > 0.5:
                            raise RuntimeError("Tracking error exceeded 10 degrees for 0.5 seconds")
                    else:
                        tracking_bad_at = None
                    if trajectory["phase"] == "complete":
                        step.update(
                            {
                                "arrived": True,
                                "finished_s": now,
                                "measured_position": feedback["position"],
                            }
                        )
                        print(f"STEP {index}: measured arrival confirmed", flush=True)
                        break
                    target = [
                        j["zero_degrees"] + j["direction"] * math.degrees(q)
                        for j, q in zip(model["joints"], plan["points"][-1]["q"], strict=True)
                    ]
                    if (
                        approximate
                        and not execution.get("proximity_paused")
                        and approximate_finish_allowed(
                            active_elapsed,
                            step["planned_duration_s"],
                            target,
                            feedback["position"],
                            tolerance,
                        )
                    ):
                        step.update(
                            {
                                "arrived": False,
                                "termination": "bounded_approximation_not_exact_arrival",
                                "finished_s": now,
                                "measured_position": feedback["position"],
                                "planned_target_position": target,
                                "terminal_error_degrees": [
                                    a - b for a, b in zip(target, feedback["position"], strict=True)
                                ],
                            }
                        )
                        print(
                            f"STEP {index}: approximate endpoint accepted; exact arrival NOT confirmed",
                            flush=True,
                        )
                        break
                if index < len(plans):
                    await asyncio.sleep(1)
            result["status"] = "completed"
        except Exception as exc:
            result.update({"status": "stopped_early", "error": str(exc)})
            print("STOPPING: " + str(exc), flush=True)
        finally:
            if attempted_run:
                try:
                    stop_at = time.perf_counter()
                    await ws.send(json.dumps({"type": "stop"}))
                    deadline = time.perf_counter() + 3
                    zero_sequences = set()
                    while time.perf_counter() < deadline:
                        frame = state["feedback"]
                        if (
                            frame
                            and frame["telemetry"].get("received_at", 0) > stop_at
                            and not frame["execution"]["real_running"]
                            and frame["pwm"] == [0, 0, 0]
                        ):
                            zero_sequences.add(frame["telemetry"]["sequence"])
                            if len(zero_sequences) >= 2:
                                result["stop_confirmed"] = True
                                break
                        await asyncio.sleep(0.05)
                except Exception as exc:
                    result["stop_error"] = str(exc)
            for task in (receiver, beat):
                task.cancel()
            await asyncio.gather(receiver, beat, return_exceptions=True)
            result["elapsed_s"] = time.perf_counter() - started
            with gzip.open(args.output, "wt", encoding="utf-8") as out:
                json.dump(result, out)
    printable = {key: value for key, value in result.items() if key != "samples"}
    printable["steps"] = [
        {key: value for key, value in step.items() if key != "plan"} for step in result["steps"]
    ]
    print(json.dumps(printable, indent=2), flush=True)
    if result["status"] != "completed" or not result["stop_confirmed"]:
        raise RuntimeError("Path was not completed with confirmed STOP; inspect result")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--url", default="ws://127.0.0.1:8000/ws")
    parser.add_argument("--architecture", default="current_asyncio_backend")
    parser.add_argument("--execute", action="store_true")
    parser.add_argument(
        "--advance-on-nominal",
        action="store_true",
        help="Accept a bounded approximate endpoint, never mark it as exact arrival",
    )
    parser.add_argument("--approximate-arrival-degrees", type=float, default=8)
    parser.add_argument("--replan-from-feedback", action="store_true")
    asyncio.run(execute(parser.parse_args()))
