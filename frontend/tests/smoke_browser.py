"""Browser regression checks. Requires: pip install playwright.

Run from the repository root: python frontend/tests/smoke_browser.py
Uses installed Chrome/Edge (or Playwright Chromium), a disconnected serial
port and mocked MoveIt responses; no hardware or ROS is required.
"""

import csv
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
URL = "http://127.0.0.1:18765"


def main():
    environment = {
        **os.environ,
        "SERIAL_PORT": "__browser_test_disconnected__",
        "EXPERIMENT_DB": ":memory:",
    }
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "18765"],
        cwd=ROOT / "backend",
        env=environment,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(100):
            if server.poll() is not None:
                raise RuntimeError("Backend failed to start")
            try:
                with urllib.request.urlopen(URL, timeout=1):
                    break
            except OSError:
                time.sleep(0.1)
        else:
            raise TimeoutError("Backend did not become ready")

        with sync_playwright() as playwright:
            options = {"headless": True, "args": ["--enable-unsafe-swiftshader"]}
            chrome = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
            edge = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
            if chrome.exists() or edge.exists():
                options["executable_path"] = str(chrome if chrome.exists() else edge)
            browser = playwright.chromium.launch(**options)
            page = browser.new_page(ignore_https_errors=True)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.add_init_script("""
                window.testSockets = [];
                window.feedbackCount = 0;
                window.sentMessages = [];
                window.simulationHistory = [];
                const OriginalWebSocket = window.WebSocket;
                window.WebSocket = class extends OriginalWebSocket {
                    constructor(...args) {
                        super(...args); window.testSockets.push(this);
                        this.addEventListener('message', (event) => {
                            const message = JSON.parse(event.data);
                            if (message.type === 'welcome') window.testSessionId = message.session_id;
                             if (message.type === 'feedback') { window.feedbackCount++; window.latestJointEnabled = message.joint_enabled; }
                            if (message.simulation) {
                                window.latestSimulation = message.simulation;
                                window.simulationHistory.push(message.simulation);
                                if (window.simulationHistory.length > 300) window.simulationHistory.shift();
                            }
                        });
                    }
                    send(payload) { window.sentMessages.push(JSON.parse(payload)); super.send(payload); }
                };
            """)

            plan_duration = 0.15

            def moveit(route):
                if route.request.url.endswith("/plan"):
                    body = route.request.post_data_json
                    goal = body["goal"].get("q", [0, 0, 0])
                    payload = {
                        "ok": True,
                        "planning_time": 0.01,
                        "points": [{"t": 0, "q": body["start"]}, {"t": plan_duration, "q": goal}],
                    }
                else:
                    payload = {"ok": True}
                route.fulfill(content_type="application/json", body=json.dumps(payload))

            page.route("**/api/moveit/**", moveit)
            page.goto(URL)
            page.wait_for_function(
                "document.getElementById('statusText').textContent === 'CONNECTED'"
            )
            page.wait_for_function("lastSimulation?.available === true")
            page.wait_for_function("pidStateReady && !document.getElementById('kp').disabled")
            saved_gains = json.loads((ROOT / "backend/pid_config.json").read_text())["motor_0"]
            assert page.locator("#pidMotor").input_value() == "all"
            page.locator("#pidMotor").select_option("0")
            for key, value in saved_gains.items():
                assert float(page.locator(f"#{key}").input_value()) == value
            packets = page.evaluate("window.feedbackCount")
            page.locator("#kp").fill("17")
            page.wait_for_function("(count) => window.feedbackCount >= count + 2", arg=packets)
            assert page.locator("#kp").input_value() == "17"
            page.reload()
            page.wait_for_function("pidStateReady && lastSimulation?.available")
            page.locator("#pidMotor").select_option("0")
            for key, value in saved_gains.items():
                assert float(page.locator(f"#{key}").input_value()) == value
            print("PASS: PID toolbar reflects saved backend gains and preserves unsaved edits")
            assert page.locator(".motor-chart-toggle").count() == 3
            page.locator(".motor-chart-toggle").first.uncheck()
            page.wait_for_function("window.latestJointEnabled?.[0] === false")
            page.locator(".motor-chart-toggle").first.check()
            page.wait_for_function("window.latestJointEnabled?.[0] === true")
            assert not errors, errors
            print("PASS: dashboard loads, receives feedback and toggles charts")
            assert page.locator("#gripperToggle").is_disabled()
            page.evaluate("""() => {
                const socket = window.testSockets.at(-1);
                const handler = socket.onmessage;
                const originalSend = socket.send.bind(socket);
                const mock = window.dashboardGripperMock = { enabled: false, closed: false, actions: [], reject: false };
                const execution = () => ({ mode: 'real', running: mock.enabled, real_running: mock.enabled, owner_id: mock.enabled ? window.testSessionId : null, warnings: [] });
                const deliver = (message) => handler.call(socket, { data: JSON.stringify(message) });
                socket.onmessage = (event) => {
                    const message = JSON.parse(event.data);
                    if (message.type === 'feedback') {
                        message.robot = message.hardware_ready = true;
                        message.gripper_closed = mock.closed;
                        message.execution = execution();
                    }
                    deliver(message);
                };
                socket.send = (payload) => {
                    const message = JSON.parse(payload);
                    if (message.type === 'start_execution') {
                        mock.enabled = true;
                        deliver({ type: 'execution_ack', execution: execution() });
                    } else if (message.type === 'set_gripper') {
                        mock.actions.push(message.closed);
                        setTimeout(() => {
                            if (mock.reject) {
                                mock.reject = false;
                                deliver({ type: 'error', command: 'set_gripper', request_id: message.request_id, error: 'Another session controls execution' });
                            } else {
                                mock.closed = message.closed;
                                deliver({ type: 'gripper_ack', request_id: message.request_id, ok: true, closed: mock.closed });
                            }
                        }, 150);
                    } else if (message.type === 'stop') mock.enabled = false;
                    else originalSend(payload);
                };
            }""")
            page.wait_for_function(
                "document.getElementById('gripperStatus').textContent.includes('Gripper open')"
            )
            assert page.locator("#gripperToggle").is_disabled()
            page.locator("#executionMode").select_option("real")
            page.locator("#simulationButton").click()
            page.wait_for_function("!document.getElementById('gripperToggle').disabled")
            page.locator("#gripperToggle").click()
            assert page.locator("#gripperToggle").is_disabled()
            page.wait_for_function(
                "document.getElementById('gripperToggle').textContent === 'Open gripper'"
            )
            assert "65° commanded" in page.locator("#gripperStatus").inner_text()
            page.locator("#gripperToggle").click()
            page.wait_for_function(
                "document.getElementById('gripperToggle').textContent === 'Close gripper'"
            )
            assert "140° commanded" in page.locator("#gripperStatus").inner_text()
            assert page.evaluate("window.dashboardGripperMock.actions") == [True, False]
            page.evaluate("window.dashboardGripperMock.reject = true")
            page.locator("#gripperToggle").click()
            page.wait_for_function(
                "document.getElementById('gripperStatus').textContent.includes('Another session')"
            )
            assert page.locator("#gripperToggle").inner_text() == "Close gripper"
            assert page.locator("#gripperToggle").is_enabled()
            page.locator("#simulationButton").click()
            assert page.locator("#gripperToggle").is_disabled()
            assert not errors, errors
            page.reload()
            page.wait_for_function(
                "pidStateReady && lastSimulation?.available && window.testSessionId"
            )
            print(
                "PASS: dashboard gripper toggles, waits for acknowledgement, reports rejection and respects STOP"
            )
            warning = page.evaluate("""() => {
                const element = document.getElementById('executionWarnings');
                window.renderExecutionWarnings(element, [{component: 'Motor revbase', message: 'No movement detected'}]);
                // Read in the same browser task, before live feedback clears this injected warning.
                return { visible: !element.hidden, text: element.textContent };
            }""")
            assert warning["visible"]
            assert "revbase: no movement." in warning["text"]
            page.wait_for_function("document.getElementById('executionWarnings').hidden")

            for index, value in enumerate([120, 60, 90], 1):
                page.locator(f"#target{index}").fill(str(value))
                page.locator(f"#target{index}").dispatch_event("change")
            page.locator("#simulationButton").click()
            page.wait_for_function("lastSimulation?.running && lastSimulation.time > 0.15")
            for index in range(1, 4):
                assert abs(float(page.locator(f"#target{index}").input_value()) - 135) < 0.1
                assert abs(float(page.locator(f"#slider{index}").input_value()) - 135) < 0.1
            print(
                "PASS: dashboard RUN replaces old targets with the current pose and updates sliders"
            )
            page.wait_for_function("simulatedPositionData[0].filter(Number.isFinite).length >= 2")
            assert page.evaluate("positionData.every((values) => values.every((v) => v === null))")
            assert page.locator("#executionMode").is_disabled()
            before_observer = page.evaluate("lastSimulation.time")
            observer = browser.new_page()
            observer.goto(URL)
            observer.wait_for_function(
                "lastSimulation?.running && document.getElementById('simulationButton').disabled"
            )
            assert observer.locator(".motor-chart-toggle").first.is_disabled()
            observer.close()
            page.wait_for_function(
                "(time) => lastSimulation.running && lastSimulation.time > time + 0.05",
                arg=before_observer,
            )
            print("PASS: an observer can connect/disconnect without interrupting the operator")
            page.locator("#simulationController").select_option("hardware_replica")
            page.wait_for_function("lastSimulation.controller_mode === 'hardware_replica'")
            assert page.locator("#pidDomain").input_value() == "physical"
            assert page.locator("#gravityCompensation").is_disabled()
            page.locator("#simulationController").select_option("ideal")
            page.wait_for_function("lastSimulation.controller_mode === 'ideal'")
            assert page.locator("#pidDomain").input_value() == "simulation"
            elapsed = page.evaluate("lastSimulation.time")
            page.locator("#showSimulation").uncheck()
            page.wait_for_function("(start) => lastSimulation.time > start", arg=elapsed + 0.1)
            assert page.evaluate("showSimulated === false && graphRunning")
            page.locator("#showSimulation").check()
            page.locator("#gravityEnabled").uncheck()
            page.wait_for_function("lastSimulation.gravity_enabled === false")
            page.locator("#gravityCompensation").check()
            page.wait_for_function(
                "lastSimulation.compensation_enabled && !lastSimulation.compensation_active"
            )
            page.locator("#gravityEnabled").check()
            page.wait_for_function("lastSimulation.compensation_active === true")
            for index, value in enumerate([120, 60, 90], 1):
                page.locator(f"#target{index}").fill(str(value))
                page.locator(f"#target{index}").dispatch_event("change")
            page.locator("#simulationResetSource").select_option("target")
            page.locator("#resetSimulation").click()
            page.wait_for_function("!lastSimulation.running && lastSimulation.time === 0")
            assert page.evaluate(
                "lastSimulation.position.every((v, i) => Math.abs(v - [120, 60, 90][i]) < 1e-6)"
            )
            print("PASS: physical simulation, visibility, both gravity switches and reset")

            page.locator("#simulationButton").click()
            page.wait_for_function("lastSimulation.running")
            page.locator("#testPresetSelect").select_option("step_90")
            page.locator("#testActionButton").click()
            page.wait_for_function("testRecording === true")
            page.wait_for_function("document.getElementById('testStatus').textContent === 'READY'")
            page.wait_for_function("testData.length > 50")
            with page.expect_download() as downloaded:
                page.get_by_role("button", name="EXPORT", exact=True).click()
            with open(downloaded.value.path(), encoding="utf-8") as stream:
                rows = list(csv.DictReader(stream))
            assert rows and rows[0]["mode"] == "simulation"
            assert rows[0]["real_connected"] == "false"
            assert rows[0]["sim_pos1"] != ""
            assert rows[0]["gravity_enabled"] == "true"
            assert rows[0]["compensation_enabled"] == "true"
            with page.expect_download() as session_download:
                page.locator("#exportSession").click()
            session = json.loads(Path(session_download.value.path()).read_text(encoding="utf-8"))
            assert session["manifest"]["urdf"] and session["manifest"]["visual_tree"]
            assert session["manifest"]["pid"] and session["manifest"]["physical_pid"]
            assert session["artifacts_base64"] and session["recording_complete"]
            assert session["metrics"]["samples"] > 50
            assert not errors, errors
            page.locator("#simulationButton").click()
            page.wait_for_function("!lastSimulation.running")
            print("PASS: backend-clock test profile and real/simulated CSV export")

            page.goto(URL + "/urdf")
            page.wait_for_function(
                "document.getElementById('statusText').textContent === 'CONNECTED'", timeout=60000
            )
            page.locator("#chartToggle").click()
            page.wait_for_selector("#chartWrap.visible")
            page.locator("#chartToggle").click()
            page.wait_for_function(
                "!document.getElementById('chartWrap').classList.contains('visible')"
            )

            page.evaluate("window.testSockets[0].close()")
            page.wait_for_function(
                "window.testSockets.length >= 2 && window.testSockets.at(-1).readyState === 1"
            )
            page.locator("#chartToggle").click()
            page.wait_for_selector("#chartWrap.visible")
            page.locator("#chartToggle").click()
            print("PASS: viewer and chart toggle survive WebSocket reconnection")

            page.locator("#mvVelocity").fill("0.7")
            page.locator("#mvVelocity").dispatch_event("input")
            page.reload()
            page.wait_for_function(
                "document.getElementById('statusText').textContent === 'CONNECTED'"
            )
            assert page.locator("#mvVelocity").input_value() == "0.7"
            assert page.locator("#mvVelocityVal").inner_text() == "70%"
            page.locator("#mvVelocity").fill("0.5")
            page.locator("#mvVelocity").dispatch_event("input")
            print("PASS: velocity value and percentage survive page reload")
            page.locator("#posesToggle").click()
            page.locator("#poseDelay").fill("0.3")
            page.locator("#poseDelay").dispatch_event("change")
            page.reload()
            page.wait_for_function(
                "document.getElementById('statusText').textContent === 'CONNECTED'"
            )
            assert page.locator("#poseDelay").input_value() == "0.3"
            page.locator("#posesToggle").click()
            page.locator("#poseDelay").fill("1")
            page.locator("#poseDelay").dispatch_event("change")
            page.locator("#posesToggle").click()
            print("PASS: Path step delay persists after page reload")

            page.locator("#modeToggle [data-mode='limits']").click()
            page.locator("#limMin0").fill("-45")
            page.locator("#limMin0").dispatch_event("input")
            page.locator("#limMax0").fill("60")
            page.locator("#limMax0").dispatch_event("input")
            page.reload()
            page.wait_for_function(
                "document.getElementById('statusText').textContent === 'CONNECTED'"
            )
            assert float(page.locator("#slider0").get_attribute("min")) == -45
            assert float(page.locator("#slider0").get_attribute("max")) == 60
            page.locator("#modeToggle [data-mode='limits']").click()
            page.locator("#limReset").click()
            page.reload()
            page.wait_for_function(
                "document.getElementById('statusText').textContent === 'CONNECTED'"
            )
            assert float(page.locator("#slider0").get_attribute("min")) == -135
            assert float(page.locator("#slider0").get_attribute("max")) == 135
            print("PASS: joint limits and reset persist across page reloads")

            page.wait_for_function("!document.getElementById('simExecute').disabled")
            page.locator("#jointPlanToggle").click()
            page.locator("#slider0").fill("15")
            page.locator("#slider0").dispatch_event("input")
            page.wait_for_function(
                "window.latestSimulation?.running && Math.abs(window.latestSimulation.target[0] - 150) < 0.01"
            )
            assert page.locator("#mvExecute").is_disabled()
            assert page.evaluate(
                "window.sentMessages.some(m => m.type === 'start_execution' && m.mode === 'simulation')"
            )
            page.locator("#simPause").click()
            page.wait_for_function("!window.latestSimulation.running")
            page.locator("#jointPlanToggle").click()
            assert page.locator("#jointPlanToggle").get_attribute("aria-pressed") == "true"
            print("PASS: direct joint mode sends simulation targets immediately without Execute")

            page.wait_for_function("!document.getElementById('simExecute').disabled")
            starts = page.evaluate(
                "window.sentMessages.filter(m => m.type === 'start_simulation_trajectory').length"
            )

            page.locator("#slider0").fill("30")
            page.locator("#slider0").dispatch_event("input")
            page.locator("#posesToggle").click()
            page.locator("#poseSave").click()
            saved = page.evaluate("JSON.parse(localStorage.getItem('twin.poses'))")
            assert abs(saved[0]["q"][0] - 3.141592653589793 / 6) < 1e-6
            page.wait_for_function("!document.getElementById('mvExecute').disabled")
            assert (
                page.evaluate(
                    "window.sentMessages.filter(m => m.type === 'start_simulation_trajectory').length"
                )
                == starts
            )
            page.locator("#chartToggle").click()
            page.wait_for_selector("#chartWrap.visible")
            page.locator("#mvExecute").click()
            page.wait_for_function(
                "!document.getElementById('mvExecute').disabled && window.latestSimulation?.trajectory?.phase === 'settling'"
            )
            print("PASS: simulation controls unlock before strict arrival/velocity settling")
            page.wait_for_function("window.latestSimulation?.trajectory?.phase === 'complete'")
            data = page.evaluate("""() => Chart.getChart(document.getElementById('motorChart')).data.datasets.map(d => ({
                kind: d.kind, data: d.data, hidden: d.hidden
            }))""")
            simulated = [item for item in data if item["kind"] == "simulated"]
            actual = [item for item in data if item["kind"] == "actual"]
            assert len(simulated) == 3 and all(
                any(point["y"] is not None for point in item["data"]) for item in simulated
            )
            assert all(all(point["y"] is None for point in item["data"]) for item in actual)
            assert abs(simulated[0]["data"][-1]["y"] - 30) < 1
            assert page.evaluate(
                "window.simulationHistory.some(s => s.reference_mode === 'trajectory' && s.joint_position.some((q, i) => Math.abs(q - s.joint_target[i]) > 0.001))"
            )
            assert not page.evaluate("window.sentMessages.some(m => m.type === 'enable_pid')")
            page.locator("#simPause").click()
            page.wait_for_function("!window.latestSimulation.running")
            packets = page.evaluate("window.feedbackCount")
            page.wait_for_function("(count) => window.feedbackCount > count + 3", arg=packets)
            violet = page.locator("#canvas3d").screenshot()
            page.locator("#simGhost").uncheck()
            page.evaluate(
                "() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))"
            )
            without_violet = page.locator("#canvas3d").screenshot()
            assert violet != without_violet
            page.locator("#simGhost").check()
            page.locator("#simCurves").uncheck()
            page.wait_for_function(
                "Chart.getChart(document.getElementById('motorChart')).data.datasets.filter(d => d.kind === 'simulated').every(d => d.hidden)"
            )
            page.locator("#simCurves").check()
            if os.getenv("BROWSER_SCREENSHOTS"):
                page.evaluate("() => { window.scrollTo(0, 0); document.body.scrollTop = 0; }")
                page.screenshot(
                    path=str(Path(os.environ["BROWSER_SCREENSHOTS"]) / "viewer-dynamic-twin.png"),
                    full_page=True,
                )
            print(
                "PASS: native dynamic trajectory, violet ghost rendering, URDF-unit chart and visibility"
            )
            for width, height in [(1366, 768), (768, 1024), (390, 844), (320, 568)]:
                page.set_viewport_size({"width": width, "height": height})
                page.evaluate(
                    "() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))"
                )
                geometry = page.evaluate("""() => ({
                    width: innerWidth, page: document.documentElement.scrollWidth,
                    chart: document.getElementById('motorChart').getBoundingClientRect().height,
                    stage: document.getElementById('canvas3d').getBoundingClientRect().height,
                    overflow: [...document.querySelectorAll('.controls .panel-head, .joint-meta, .simulation-box')]
                        .filter(el => el.scrollWidth > el.clientWidth + 2).map(el => el.className)
                })""")
                assert geometry["page"] <= width, geometry
                assert geometry["chart"] >= 200 and geometry["stage"] >= 220, geometry
                assert not geometry["overflow"], geometry
            page.set_viewport_size({"width": 1280, "height": 720})
            print(
                "PASS: dynamic viewer, graph and controls remain accessible at desktop/tablet/mobile sizes"
            )
            plan_duration = 2.0
            page.locator("#slider0").fill("45")
            page.locator("#slider0").dispatch_event("input")
            page.wait_for_function("!document.getElementById('mvExecute').disabled")
            page.locator("#mvExecute").click()
            page.wait_for_function(
                "window.latestSimulation.running && window.latestSimulation.trajectory.phase === 'playing'"
            )
            page.locator("#simPause").click()
            page.wait_for_function(
                "!window.latestSimulation.running && !document.getElementById('simExecute').disabled"
            )
            assert page.locator("#mvError").inner_text() == ""
            assert page.locator("#mvStatus").inner_text() == "paused"
            assert page.locator("#poseSave").is_enabled()
            assert not errors, errors
            print(
                "PASS: pausing an active trajectory cancels playback and releases sequence controls"
            )
            page.locator("#gripperAction").click()
            assert page.locator(".pose-row").count() == 2
            page.locator(".pose-row").last.locator(".pose-act").first.click()
            page.wait_for_function(
                "document.getElementById('mvStatus').textContent.includes('simulation: gripper')"
            )
            assert not errors, errors
            print("PASS: target pose saving, trajectory simulation and gripper simulation")

            # Exercise the real viewer state machine with a non-arriving board.
            # Serial remains disconnected; hardware commands are intercepted in this page.
            plan_duration = 0.4
            page.goto(URL + "/urdf")
            page.wait_for_function("window.latestSimulation?.available && window.testSessionId")
            page.evaluate("""async () => {
                const socket = window.testSockets.at(-1);
                const model = await fetch('/api/model').then(response => response.json());
                const handler = socket.onmessage;
                const originalSend = socket.send.bind(socket);
                const mock = window.physicalMock = { enabled: false, online: true, closed: false, starts: 0, actions: [], phase: 'idle', run_id: null, q: [0, Math.PI / 2, 0], measuredQ: [0, Math.PI / 2, 0] };
                const execution = () => ({ mode: 'real', running: mock.enabled, real_running: mock.enabled, owner_id: mock.enabled ? window.testSessionId : null, warnings: [], trajectory: { run_id: mock.run_id, phase: mock.phase, joint_reference: mock.q } });
                const deliver = (message) => handler.call(socket, { data: JSON.stringify(message) });
                socket.onmessage = (event) => {
                    const message = JSON.parse(event.data);
                    if (message.type === 'feedback') {
                        message.robot = message.hardware_ready = mock.online;
                        message.gripper_closed = mock.closed;
                        message.position = mock.measuredQ.map((value, index) => model.joints[index].zero_degrees + model.joints[index].direction * value * 180 / Math.PI);
                        message.joint_position = mock.measuredQ.slice();
                        message.telemetry = { valid: true, measurement_at: message.timestamp };
                        message.execution = execution();
                    }
                    deliver(message);
                };
                socket.send = (payload) => {
                    const message = JSON.parse(payload);
                    if (message.type === 'enable_pid') {
                        mock.enabled = true;
                        deliver({ type: 'execution_ack', execution: execution() });
                    } else if (message.type === 'start_real_trajectory') {
                        mock.starts++;
                        mock.actions.push({type: 'pose', q: message.points.at(-1).q});
                        mock.run_id = 'browser-physical-' + mock.starts;
                        mock.phase = 'playing';
                        mock.q = message.points.at(-1).q;
                        deliver({ type: 'physical_ack', request_id: message.request_id, execution: execution() });
                        const run = mock.run_id;
                        setTimeout(() => { if (mock.run_id === run) mock.phase = 'settling'; }, message.points.at(-1).t * 1000);
                    } else if (message.type === 'set_gripper') {
                        mock.actions.push({type: 'gripper', closed: message.closed});
                        if (mock.rejectGripper) {
                            mock.rejectGripper = false;
                            deliver({type: 'error', command: 'set_gripper', request_id: message.request_id, error: 'ESP32 SERVO acknowledgement timed out'});
                            return;
                        }
                        mock.closed = message.closed;
                        deliver({type: 'gripper_ack', request_id: message.request_id, ok: true, closed: mock.closed, motion_complete: false});
                    } else if (message.type === 'stop') {
                        mock.enabled = false;
                        mock.phase = 'cancelled';
                    } else originalSend(payload);
                };
            }""")
            page.wait_for_function("!document.getElementById('btnRun').disabled")
            page.wait_for_function(
                "document.getElementById('gripperStatus').textContent.includes('Gripper open')"
            )
            assert page.locator("#gripperToggle").is_disabled()
            page.locator("#btnRun").click()
            page.wait_for_function("!document.getElementById('gripperToggle').disabled")
            page.locator("#gripperToggle").click()
            page.wait_for_function(
                "document.getElementById('gripperToggle').textContent === 'Open gripper'"
            )
            page.locator("#gripperToggle").click()
            page.wait_for_function(
                "document.getElementById('gripperToggle').textContent === 'Close gripper'"
            )
            page.evaluate("window.physicalMock.actions = []")
            print("PASS: URDF gripper button alternates physical close/open with RUN")
            page.locator("#jointPlanToggle").click()
            page.locator("#slider0").fill("5")
            page.locator("#slider0").dispatch_event("input")
            page.wait_for_function(
                "window.sentMessages.some(m => m.type === 'set_target' && m.scope === 'real' && m.motor === 0 && Math.abs(m.target - 140) < 0.01)"
            )
            assert page.evaluate("window.physicalMock.starts") == 0
            assert page.locator("#mvExecute").is_disabled()
            page.locator("#jointPlanToggle").click()
            print("PASS: direct RUN control sends only the changed joint without a trajectory")
            page.locator("#slider0").fill("10")
            page.locator("#slider0").dispatch_event("input")
            page.wait_for_function("!document.getElementById('mvExecute').disabled")
            page.locator("#mvExecute").click()
            page.wait_for_function("window.physicalMock.starts === 1")
            page.locator("#slider0").fill("20")
            page.locator("#slider0").dispatch_event("input")
            page.wait_for_function(
                "window.physicalMock.starts === 1 && window.physicalMock.phase === 'settling'"
            )
            page.wait_for_function(
                "!document.getElementById('mvExecute').disabled && !document.getElementById('slider0').disabled"
            )
            assert "RUN: ON" in page.locator("#btnRun").inner_text()
            assert page.evaluate("window.physicalMock.enabled")
            page.locator("#mvExecute").click()
            page.wait_for_function("window.physicalMock.starts === 2")
            assert (
                abs(
                    page.evaluate("window.physicalMock.actions[1].q[0]")
                    - 20 * 3.141592653589793 / 180
                )
                < 1e-9
            )
            assert not errors, errors
            print(
                "PASS: a non-arriving physical run releases controls, replans, and accepts Execute again"
            )
            page.locator("#btnRun").click()
            page.locator("#btnMirror").click()
            assert page.locator("#gripperToggle").is_disabled()
            page.locator("#posesToggle").click()
            count = page.evaluate("window.feedbackCount")
            mirrored = [0.3, 1.2, 0.2]
            page.evaluate("(q) => { window.physicalMock.measuredQ = q; }", mirrored)
            page.wait_for_function("(count) => window.feedbackCount >= count + 2", arg=count)
            page.locator("#poseSave").click()
            saved = page.evaluate("JSON.parse(localStorage.getItem('twin.poses')).at(-1)")
            assert all(abs(a - b) < 1e-9 for a, b in zip(saved["q"], mirrored, strict=True))
            assert not errors, errors
            print(
                "PASS: saving in MIRROR captures the latest measured joints, not the simulated target"
            )
            page.locator("#poseClear").click()
            page.locator("#poseClear").click()
            sequence_targets = [[0.1, 1.1, 0.1], [0.2, 1.2, 0.2], [0.3, 1.3, 0.3]]
            for index, target in enumerate(sequence_targets):
                count = page.evaluate("window.feedbackCount")
                page.evaluate("(q) => { window.physicalMock.measuredQ = q; }", target)
                page.wait_for_function("(count) => window.feedbackCount >= count + 2", arg=count)
                page.locator("#poseSave").click()
                if index == 0:
                    page.locator("#gripperAction").click()
            page.locator("#btnMirror").click()
            page.locator("#btnRun").click()
            page.evaluate("window.physicalMock.actions = []")
            page.locator("#poseRunAll").click()
            assert page.locator("#gripperToggle").is_disabled()
            page.wait_for_function(
                "window.physicalMock.actions.length === 1 && document.getElementById('mvStatus').textContent === 'waiting 1s'"
            )
            assert page.locator("#poseDelay").is_disabled()
            page.wait_for_timeout(250)
            assert page.evaluate("window.physicalMock.actions.length") == 1
            page.wait_for_function("window.physicalMock.actions.length === 4")
            page.wait_for_function(
                "document.getElementById('mvStatus').textContent.includes('sequence finished') && !document.getElementById('poseRunAll').disabled"
            )
            actions = page.evaluate("window.physicalMock.actions")
            assert [action["type"] for action in actions] == ["pose", "gripper", "pose", "pose"]
            poses_sent = [action["q"] for action in actions if action["type"] == "pose"]
            for actual, expected in zip(poses_sent, sequence_targets, strict=True):
                assert all(abs(a - b) < 1e-9 for a, b in zip(actual, expected, strict=True))
            assert page.locator("#mvStatus").inner_text() == "sequence finished"
            assert page.locator("#executionWarnings").is_hidden()
            assert page.evaluate("window.physicalMock.enabled")
            assert not errors, errors
            print(
                "PASS: RUN sequence executes three saved paths and a gripper action automatically in order"
            )
            page.evaluate("window.physicalMock.actions = []")
            page.locator("#poseDelay").fill("0.1")
            page.locator("#poseDelay").dispatch_event("change")
            page.locator("#poseRepeat").check()
            page.locator("#poseRunAll").click()
            page.wait_for_function("window.physicalMock.actions.length >= 8")
            page.locator("#poseRepeat").uncheck()
            page.wait_for_function(
                "document.getElementById('mvStatus').textContent === 'sequence finished' && !document.getElementById('poseRunAll').disabled"
            )
            repeated = page.evaluate("window.physicalMock.actions")
            assert len(repeated) >= 8 and len(repeated) % 4 == 0
            assert [action["type"] for action in repeated[:8]] == [
                "pose",
                "gripper",
                "pose",
                "pose",
            ] * 2
            for cycle in range(len(repeated) // 4):
                assert repeated[cycle * 4 : cycle * 4 + 4] == repeated[:4]
            print(
                "PASS: Repeat path loops every pose and gripper action; unchecking finishes the cycle"
            )

            page.locator("#poseDelay").fill("5")
            page.locator("#poseDelay").dispatch_event("change")
            page.locator("#poseRepeat").check()
            page.locator("#poseRunAll").click()
            page.wait_for_function(
                "!document.getElementById('poseStop').disabled && document.getElementById('mvStatus').textContent === 'waiting 5s'"
            )
            page.locator("#poseStop").click()
            page.wait_for_function(
                "document.getElementById('poseStop').disabled && !window.physicalMock.enabled"
            )
            assert not page.locator("#poseRepeat").is_checked()
            stopped_count = page.evaluate("window.physicalMock.actions.length")
            page.wait_for_timeout(700)
            assert page.evaluate("window.physicalMock.actions.length") == stopped_count
            page.wait_for_function(
                "!document.getElementById('btnRun').textContent.includes('RUN: ON')"
            )
            page.locator("#btnRun").click()
            page.wait_for_function("window.physicalMock.enabled")
            page.locator("#poseDelay").fill("0.1")
            page.locator("#poseDelay").dispatch_event("change")
            print("PASS: Stop path cancels repetition and prevents another command or cycle")
            page.evaluate(
                "window.physicalMock.actions = []; window.physicalMock.rejectGripper = true"
            )
            page.locator("#poseRepeat").check()
            page.locator("#poseRunAll").click()
            page.wait_for_function(
                "document.getElementById('mvStatus').textContent === 'stopped at 2' && !document.getElementById('poseRunAll').disabled"
            )
            assert [action["type"] for action in page.evaluate("window.physicalMock.actions")] == [
                "pose",
                "gripper",
            ]
            assert "SERVO acknowledgement timed out" in page.locator("#mvError").inner_text()
            page.wait_for_timeout(400)
            assert len(page.evaluate("window.physicalMock.actions")) == 2
            page.locator("#poseRepeat").uncheck()
            print("PASS: rejected gripper confirmation stops the Path and releases its controls")
            # Invalid steps must block the entire Path, never silently change its order.
            page.evaluate("""() => {
                const poses = JSON.parse(localStorage.getItem('twin.poses'));
                poses[0].q[0] = 100;
                localStorage.setItem('twin.poses', JSON.stringify(poses));
            }""")
            page.locator("#btnRun").click()
            page.locator("#btnMirror").click()
            saved_count = page.evaluate("JSON.parse(localStorage.getItem('twin.poses')).length")
            count = page.evaluate("window.feedbackCount")
            page.evaluate("window.physicalMock.online = false")
            page.wait_for_function("(count) => window.feedbackCount >= count + 2", arg=count)
            page.locator("#poseSave").click()
            assert (
                page.evaluate("JSON.parse(localStorage.getItem('twin.poses')).length")
                == saved_count
            )
            assert "live robot feedback is unavailable" in page.locator("#mvError").inner_text()
            page.reload()
            page.wait_for_function("document.querySelector('.pose-row.outside')")
            page.locator("#posesToggle").click()
            page.locator("#poseRunAll").click()
            assert page.locator("#mvStatus").inner_text() == "sequence blocked"
            assert "Step 1" in page.locator("#mvError").inner_text()
            assert not errors, errors
            print("PASS: Path blocks invalid steps instead of silently skipping them")
            original_poses = page.evaluate("JSON.parse(localStorage.getItem('twin.poses'))")
            page.locator(".pose-row").first.get_by_role("button", name="Copy", exact=True).click()
            copied_poses = page.evaluate("JSON.parse(localStorage.getItem('twin.poses'))")
            assert len(copied_poses) == len(original_poses) + 1
            assert copied_poses[0] == original_poses[0]
            assert copied_poses[1]["q"] == original_poses[0]["q"]
            assert copied_poses[1]["name"].endswith("(copy)")
            assert copied_poses[2:] == original_poses[1:]
            page.reload()
            page.wait_for_function("document.querySelectorAll('.pose-row').length > 0")
            assert page.locator(".pose-row").count() == len(copied_poses)
            assert not errors, errors
            print(
                "PASS: Copy duplicates a saved position directly below it and persists after reload"
            )
            browser.close()
    finally:
        server.terminate()
        server.wait(timeout=10)


if __name__ == "__main__":
    main()
