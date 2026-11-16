"""Reproduce a stale-plan UI race using mocked MoveIt and disconnected hardware.

Run: python backend/tools/audit_stale_plan.py
The probe never executes the plan or opens a real serial port.
"""

import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
URL = "http://127.0.0.1:18767"


def main():
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "18767"],
        cwd=ROOT / "backend",
        env={**os.environ, "SERIAL_PORT": "__audit_disconnected__", "EXPERIMENT_DB": ":memory:"},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(100):
            if server.poll() is not None:
                raise RuntimeError("Audit backend failed to start")
            try:
                with urllib.request.urlopen(URL, timeout=1):
                    break
            except OSError:
                time.sleep(0.1)
        else:
            raise TimeoutError("Audit backend did not become ready")
        with sync_playwright() as playwright:
            options = {"headless": True, "args": ["--enable-unsafe-swiftshader"]}
            chrome = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
            edge = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
            if chrome.exists() or edge.exists():
                options["executable_path"] = str(chrome if chrome.exists() else edge)
            browser = playwright.chromium.launch(**options)
            page = browser.new_page(ignore_https_errors=True)
            pending = []

            def bridge(route):
                if route.request.url.endswith("/plan"):
                    pending.append(route)
                else:
                    route.fulfill(content_type="application/json", body='{"ok":true}')

            page.route("**/api/moveit/**", bridge)
            page.goto(URL + "/urdf")
            page.wait_for_function(
                "document.getElementById('statusText').textContent === 'CONNECTED'"
            )
            page.locator("#slider0").fill("30")
            page.locator("#slider0").dispatch_event("input")
            page.wait_for_function(
                "document.getElementById('mvStatus').textContent.includes('planning')"
            )
            page.locator("#slider0").fill("60")
            page.locator("#slider0").dispatch_event("input")
            route = pending[0]
            original = route.request.post_data_json

            def fulfill(route, body):
                route.fulfill(
                    content_type="application/json",
                    body=json.dumps(
                        {
                            "ok": True,
                            "planning_time": 0.01,
                            "points": [
                                {"t": 0, "q": body["start"]},
                                {"t": 1, "q": body["goal"]["q"]},
                            ],
                        }
                    ),
                )

            with page.expect_request("**/api/moveit/plan") as latest_request:
                fulfill(route, original)
            latest = latest_request.value.post_data_json
            discarded = page.locator("#mvExecute").is_disabled()
            fulfill(pending[-1], latest)
            page.wait_for_function("!document.getElementById('mvExecute').disabled")
            observed = page.evaluate("""() => ({
                displayed_target_degrees: Number(document.getElementById('targetLabel0').textContent),
                execute_enabled: !document.getElementById('mvExecute').disabled,
                status: document.getElementById('mvStatus').textContent,
            })""")
            observed["returned_plan_goal_degrees"] = round(
                latest["goal"]["q"][0] * 180 / 3.141592653589793, 6
            )
            observed["old_plan_discarded"] = discarded
            assert (
                discarded
                and observed["displayed_target_degrees"] == observed["returned_plan_goal_degrees"]
            )
            observed["plan_executed_by_audit"] = False
            print(json.dumps(observed, indent=2))
            browser.close()
    finally:
        server.terminate()
        server.wait(timeout=10)


if __name__ == "__main__":
    main()
