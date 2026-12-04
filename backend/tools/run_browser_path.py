"""Run the approved screenshot Path through the REAL browser UI, once at 50%.

Requires explicit --execute and a supervising operator. No mocked planning,
custom trajectory dispatch, PID changes, or replacement of Path timing rules.
Uses a fresh browser context: never overwrites the operator's saved browser data.
"""

import argparse
import gzip
import hashlib
import json
import math
import time
from pathlib import Path

from playwright.sync_api import sync_playwright


GOALS = [[0.5, 0, -122.2], [0.5, 0, 0.8], [0.5, 0, 125.3]]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument(
        "--architecture",
        choices=("current_asyncio_backend", "sequential", "concurrent"),
        default="current_asyncio_backend",
    )
    parser.add_argument(
        "--prepare-position-one",
        action="store_true",
        help="Use the native Position 1 button as unmeasured preparation and qualify the measured start",
    )
    parser.add_argument(
        "--reference",
        type=Path,
        help="Previous result.json: require same gains/model and initial pose within 2 degrees per joint",
    )
    args = parser.parse_args()
    if not args.execute:
        parser.error("Physical execution requires explicit --execute authorization")
    folder = args.output.resolve()
    folder.mkdir(parents=True, exist_ok=False)
    result = {
        "status": "preflight",
        "goals_viewer_degrees": GOALS,
        "velocity_scale": 0.5,
        "acceleration_scale": 0.5,
        "path_delay_s": 1,
        "repeat": False,
        "method": "Actual urdf.html RUN and Path buttons; unmodified production Path implementation",
        "source_note": "Positions transcribed from screenshot rounded to 0.1 degrees, not exported raw browser pose values",
        "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "stop_confirmed": False,
        "native_plans": [],
        "page_errors": [],
        "expected_architecture": args.architecture,
    }
    reference = json.loads(args.reference.read_text(encoding="utf-8")) if args.reference else None
    if reference and not args.prepare_position_one:
        raise ValueError("A paired reference requires initial-pose preparation")
    with sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path=r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            headless=True,
            args=["--enable-unsafe-swiftshader"],
        )
        context = browser.new_context(viewport={"width": 1500, "height": 1000})
        page = context.new_page()
        attempted_run = False
        try:
            response = context.request.get(args.url.rstrip("/") + "/api/health", timeout=10000)
            health = response.json()
            assert health["hardware_ready"] and health["telemetry"]["valid"], "Hardware not ready"
            assert not health["execution"]["running"] and health["execution"]["owner_id"] is None, (
                "Another execution/operator is active"
            )
            assert health["telemetry"]["applied_command"] == [0, 0, 0], "PWM not zero"
            assert (
                health["telemetry"]["proximity"]["valid"]
                and health["telemetry"]["proximity"]["state"] == "clear"
            ), "IR not clear"
            result["initial_health"] = health
            assert health["execution"]["architecture"] == args.architecture, (
                "Wrong backend architecture"
            )
            model = context.request.get(args.url.rstrip("/") + "/api/model", timeout=10000).json()
            result["model"] = model
            if reference:
                assert model["fingerprint"] == reference["model"]["fingerprint"], (
                    "Robot model changed between runs"
                )
            poses = [
                {
                    "type": "pose",
                    "name": f"Position {i + 1}",
                    "q": list(map(math.radians, goal)),
                    "kinematic_hash": model["kinematic_hash"],
                }
                for i, goal in enumerate(GOALS)
            ]
            seed = json.dumps(poses)
            page.add_init_script(
                """
                localStorage.setItem('twin.velocityScale', '0.5');
                localStorage.setItem('twin.pathDelaySeconds', '1');
                localStorage.setItem('twin.poses', JSON.stringify(POSES));
                window.pathTrace = {sent: [], received: [], latest: null, session: null};
                const Original = window.WebSocket;
                window.pathSockets = [];
                window.WebSocket = class extends Original {
                    constructor(...args) {
                        super(...args); window.pathSockets.push(this);
                        this.addEventListener('message', event => {
                            let message; try {message=JSON.parse(event.data);} catch {return;}
                            window.pathTrace.received.push({browser_ms:performance.now(),message});
                            if (message.type==='welcome') window.pathTrace.session=message.session_id;
                            if (message.type==='feedback') window.pathTrace.latest=message;
                        });
                    }
                    send(raw) {
                        try {window.pathTrace.sent.push({browser_ms:performance.now(),message:JSON.parse(raw)});} catch {}
                        super.send(raw);
                    }
                };
            """.replace("POSES", seed)
            )
            page.on("pageerror", lambda error: result["page_errors"].append(str(error)))

            def capture_response(response):
                if response.url.endswith("/api/moveit/plan") and response.request.method == "POST":
                    result["native_plans"].append(
                        {
                            "received_local_monotonic_s": time.perf_counter(),
                            "request": response.request.post_data_json,
                            "response": response.json(),
                        }
                    )

            page.on("response", capture_response)
            page.goto(args.url.rstrip("/") + "/urdf", wait_until="load", timeout=30000)
            page.wait_for_function(
                "window.pathTrace?.latest?.hardware_ready && window.pathTrace.session",
                timeout=20000,
            )
            page.wait_for_function(
                "document.querySelector('#poseCount')?.textContent==='3 saved'", timeout=10000
            )
            assert not result["page_errors"], result["page_errors"]
            feedback = page.evaluate("window.pathTrace.latest")
            expected_pid = feedback["physical_pid"]
            if reference:
                assert expected_pid == reference["expected_physical_pid"], (
                    "Physical PID changed between architectures"
                )
            result["preflight_feedback"] = feedback
            result["expected_physical_pid"] = expected_pid
            assert (
                not feedback["execution"]["running"] and feedback["execution"]["owner_id"] is None
            )
            assert float(page.locator("#mvVelocity").input_value()) == 0.5
            assert float(page.locator("#poseDelay").input_value()) == 1
            assert not page.locator("#poseRepeat").is_checked()
            result["simulation_checkbox"] = page.locator("#simExecute").is_checked()
            result["browser_storage_poses"] = page.evaluate(
                "JSON.parse(localStorage.getItem('twin.poses'))"
            )
            if args.prepare_position_one:
                page.wait_for_function(
                    "start => window.pathTrace.latest.telemetry.received_at >= start+10",
                    arg=health["telemetry"]["received_at"],
                    timeout=15000,
                )
                result["idle_warmup_s"] = 10
            # Same full operational limits as the fresh UI. Only preflight,
            # not a substituted plan: the native Path replans each step itself.
            limits = [
                sorted(
                    math.radians((joint[edge] - joint["zero_degrees"]) * joint["direction"])
                    for edge in ("min", "max")
                )
                for joint in model["joints"]
            ]
            result["planning_prechecks"] = []
            start = feedback["joint_position"]
            for goal in GOALS:
                request = {
                    "start": start,
                    "goal": {"type": "joint", "q": list(map(math.radians, goal))},
                    "limits": limits,
                    "seed": None,
                    "velocity_scale": 0.5,
                    "acceleration_scale": 0.5,
                    "model_id": model["fingerprint"],
                }
                plan = context.request.post(
                    args.url.rstrip("/") + "/api/moveit/plan", data=request, timeout=45000
                ).json()
                result["planning_prechecks"].append({"request": request, "response": plan})
                if not plan.get("ok") or not plan.get("points"):
                    raise RuntimeError("Preflight planning rejected: " + str(plan.get("error")))
                start = list(map(math.radians, goal))
            assert not result["page_errors"], result["page_errors"]
            page.locator("#posesToggle").click()
            page.locator("#poseRepeat").uncheck()
            page.screenshot(path=str(folder / "before-run.png"), full_page=True)
            page.evaluate("""() => {
                window.nativePathFinished=false; window.nativePathStopped=false;
                new MutationObserver(() => {
                    const text=document.querySelector('#mvStatus').textContent;
                    if (text==='sequence finished') window.nativePathFinished=true;
                    if (text.startsWith('stopped at ')) window.nativePathStopped=true;
                }).observe(document.querySelector('#mvStatus'),{childList:true,subtree:true,characterData:true});
            }""")
            result["run_clicked_local_monotonic_s"] = time.perf_counter()
            print(
                "PREFLIGHT PASSED: actual browser RUN + Path, 50%, 1 second delay, one cycle",
                flush=True,
            )
            attempted_run = True
            page.locator("#btnRun").click()
            page.wait_for_function(
                "window.pathTrace.latest?.execution?.real_running && document.querySelector('#btnRun').classList.contains('active')",
                timeout=7000,
            )
            assert page.evaluate("window.pathTrace.latest.physical_pid") == expected_pid, (
                "Physical PID mismatch"
            )
            page.wait_for_function("!document.querySelector('#poseRunAll').disabled", timeout=5000)
            if args.prepare_position_one:
                result["preparation"] = {
                    "method": "Native Position 1 button, excluded from measured Path",
                    "target_viewer_degrees": GOALS[0],
                    "matching_tolerance_degrees": 2,
                    "stable_frames": 10,
                    "minimum_window_s": 0.4,
                    "maximum_window_range_degrees": 2,
                    "target_neighborhood_degrees": 8,
                    "accepted": False,
                }
                print("PREPARATION: native Position 1 button", flush=True)
                page.locator("#poseList .pose-row").nth(0).locator("button").first.click()
                page.wait_for_function(
                    "!document.querySelector('#poseRunAll').disabled", timeout=45000
                )
                release_ms = page.evaluate("performance.now()")
                required = reference["measurement_initial_viewer_degrees"] if reference else None
                page.wait_for_function(
                    """config => {
                    const trace=window.pathTrace, f=trace.latest;
                    if (!f.execution.real_running || JSON.stringify(f.physical_pid)!==JSON.stringify(config.pid)) {
                        window.poseGateFailure='RUN lost or physical PID changed';return true;
                    }
                    const unique=new Map();
                    for (let i=trace.received.length-1;i>=0&&unique.size<10;i--) {
                        const e=trace.received[i],m=e.message;
                        if (e.browser_ms<=config.after) break;
                        if (m.type==='feedback' && m.telemetry.valid && !m.execution.proximity_paused && !m.execution.proximity_resuming)
                            if(!unique.has(m.telemetry.sequence)) unique.set(m.telemetry.sequence,e);
                    }
                    const w=Array.from(unique.values()).reverse();
                    if(w.length<10||w.at(-1).browser_ms-w[0].browser_ms<400)return false;
                    for(let i=0;i<3;i++) {
                        const v=w.map(e=>e.message.joint_position[i]*180/Math.PI);
                        if(Math.max(...v)-Math.min(...v)>2)return false;
                        if(v.some(x=>Math.abs(x-config.goal[i])>8 || (config.reference && Math.abs(x-config.reference[i])>2)))return false;
                    }
                    window.poseGateWindow=w.map(e=>({browser_ms:e.browser_ms,sequence:e.message.telemetry.sequence,viewer_degrees:e.message.joint_position.map(x=>x*180/Math.PI)}));
                    return true;
                }""",
                    arg={
                        "after": release_ms,
                        "goal": GOALS[0],
                        "reference": required,
                        "pid": expected_pid,
                    },
                    timeout=10000,
                )
                assert not page.evaluate("window.poseGateFailure || null"), (
                    "Initial pose qualification interrupted"
                )
                result["preparation"]["window"] = page.evaluate("window.poseGateWindow")
                actual = page.evaluate(
                    "window.pathTrace.latest.joint_position.map(x=>x*180/Math.PI)"
                )
                if reference:
                    delta = [a - b for a, b in zip(actual, required, strict=True)]
                    assert max(map(abs, delta)) <= 2, (
                        "Pose drifted beyond paired tolerance before Path"
                    )
                    result["paired_initial_delta_degrees"] = delta
                result["measurement_initial_viewer_degrees"] = actual
                result["preparation"]["accepted"] = True
                result["preparation"]["finished_browser_ms"] = page.evaluate("performance.now()")
                print("PREPARATION QUALIFIED:", actual, flush=True)
            result["measurement_start_browser_ms"] = page.evaluate("performance.now()")
            result["path_clicked_local_monotonic_s"] = time.perf_counter()
            page.locator("#poseRunAll").click()
            print("NATIVE PATH STARTED", flush=True)
            page.wait_for_function(
                """(expected) => window.nativePathFinished || window.nativePathStopped ||
                !window.pathTrace.latest?.execution?.real_running ||
                JSON.stringify(window.pathTrace.latest?.physical_pid)!==JSON.stringify(expected)
            """,
                arg=expected_pid,
                timeout=120000,
            )
            final = page.evaluate(
                "({finished:window.nativePathFinished, stopped:window.nativePathStopped, feedback:window.pathTrace.latest, status:document.querySelector('#mvStatus').textContent,error:document.querySelector('#mvError').textContent})"
            )
            result["path_outcome"] = final
            if final["feedback"]["physical_pid"] != expected_pid:
                raise RuntimeError("Physical PID changed during native Path")
            if not final["finished"]:
                raise RuntimeError(
                    "Native Path interrupted: " + str(final["error"] or final["status"])
                )
            result["status"] = "native_path_sequence_finished_not_proof_of_exact_arrival"
            result["path_finished_local_monotonic_s"] = time.perf_counter()
        except Exception as exc:
            result["status"] = "failed_or_interrupted"
            result["error"] = str(exc)
            print("PATH STOPPED:", exc, flush=True)
        finally:
            try:
                if attempted_run:
                    latest = page.evaluate("window.pathTrace.latest")
                    session = page.evaluate("window.pathTrace.session")
                    if (
                        latest
                        and latest["execution"].get("owner_id") == session
                        and latest["execution"].get("real_running")
                    ):
                        if page.locator("#btnRun").evaluate("el=>el.classList.contains('active')"):
                            page.locator("#btnRun").click()
                        else:
                            page.evaluate(
                                "window.pathSockets.at(-1).send(JSON.stringify({type:'stop'}))"
                            )
                    sequence = page.evaluate("window.pathTrace.latest?.telemetry?.sequence || 0")
                    page.wait_for_function(
                        """seq => window.pathTrace.latest &&
                        !window.pathTrace.latest.execution.running &&
                        window.pathTrace.latest.telemetry.sequence > seq+1 &&
                        window.pathTrace.latest.pwm.every(v=>v===0)
                    """,
                        arg=sequence,
                        timeout=5000,
                    )
                    result["stop_confirmed"] = True
                result["final_browser_feedback"] = page.evaluate("window.pathTrace?.latest")
                trace = page.evaluate("window.pathTrace")
                with gzip.open(folder / "browser-trace.json.gz", "wt", encoding="utf-8") as f:
                    json.dump(trace, f)
                page.screenshot(path=str(folder / "after-stop.png"), full_page=True)
            except Exception as exc:
                result["cleanup_error"] = str(exc)
            try:
                result["final_health"] = context.request.get(
                    args.url.rstrip("/") + "/api/health", timeout=10000
                ).json()
                timing = context.request.get(
                    args.url.rstrip("/") + "/api/diagnostics/timing?limit=6000", timeout=10000
                ).json()
                with gzip.open(folder / "timing.json.gz", "wt", encoding="utf-8") as f:
                    json.dump(timing, f)
            except Exception as exc:
                result["final_health_error"] = str(exc)
            (folder / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
            browser.close()
    print(
        json.dumps(
            {key: result.get(key) for key in ("status", "error", "stop_confirmed")}, indent=2
        )
    )
    if (
        result["status"] != "native_path_sequence_finished_not_proof_of_exact_arrival"
        or not result["stop_confirmed"]
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
