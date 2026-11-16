"""Inspect dashboard geometry, or check responsive layout with --check."""

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
URL = "http://127.0.0.1:18766"
VIEWPORTS = [
    (1920, 1080),
    (1440, 600),
    (1366, 768),
    (1280, 720),
    (1101, 768),
    (1024, 768),
    (768, 1024),
    (640, 360),
    (390, 844),
    (320, 568),
]

GEOMETRY = """() => {
  const bounds = (element) => {
    const rect = element.getBoundingClientRect();
    return {x: Math.round(rect.x), y: Math.round(rect.y),
      width: Math.round(rect.width), height: Math.round(rect.height)};
  };
  const clipped = [...document.querySelectorAll('.panel, .target-box, .motor-card')]
    .filter((el) => getComputedStyle(el).overflowY === 'hidden' && el.scrollHeight > el.clientHeight + 2)
    .map((el) => ({name: el.className, ...bounds(el), contentHeight: el.scrollHeight}));
  const overlaps = [];
  for (const row of document.querySelectorAll('.target-header, .pid-row, .value-row, .reset-row, .test-controls')) {
    const children = [...row.children];
    for (let i = 0; i < children.length; i++) {
      const a = children[i].getBoundingClientRect();
      for (let j = i + 1; j < children.length; j++) {
        const b = children[j].getBoundingClientRect();
        if (Math.min(a.right, b.right) > Math.max(a.left, b.left) + 1 &&
            Math.min(a.bottom, b.bottom) > Math.max(a.top, b.top) + 1) overlaps.push(row.className);
      }
    }
  }
  const horizontalOverflow = [...document.querySelectorAll('header, .panel, .target-box, .motor-card, .pid-item')]
    .filter((el) => el.scrollWidth > el.clientWidth + 2)
    .map((el) => ({name: el.className || el.tagName, ...bounds(el), contentWidth: el.scrollWidth}));
  return {viewport: [innerWidth, innerHeight], pageWidth: document.documentElement.scrollWidth,
    header: bounds(document.querySelector('header')),
    left: bounds(document.querySelector('.left-column')),
    right: bounds(document.querySelector('.right-column')),
    panels: [...document.querySelectorAll('.left-column > .panel')].map(bounds),
    charts: [...document.querySelectorAll('.chart-panel canvas')].map(bounds),
    clipped, overlaps, horizontalOverflow};
}"""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args()
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "18766"],
        cwd=ROOT / "backend",
        env={
            **os.environ,
            "SERIAL_PORT": "__layout_test_disconnected__",
            "EXPERIMENT_DB": ":memory:",
        },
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
            chrome = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
            edge = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
            options = {"headless": True}
            if chrome.exists() or edge.exists():
                options["executable_path"] = str(chrome if chrome.exists() else edge)
            browser = playwright.chromium.launch(**options)
            page = browser.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(URL)
            page.wait_for_function(
                "lastSimulation?.available && document.querySelectorAll('.motor-card').length === 3"
            )
            for width, height in VIEWPORTS:
                page.set_viewport_size({"width": width, "height": height})
                page.evaluate("""() => {
                    window.scrollTo(0, 0);
                    document.querySelector('.left-column').scrollTop = 0;
                    document.querySelector('.right-column').scrollTop = 0;
                }""")
                page.evaluate(
                    "() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))"
                )
                geometry = page.evaluate(GEOMETRY)
                print(json.dumps(geometry))
                if args.screenshots:
                    page.screenshot(
                        path=str(args.screenshots / f"dashboard-{width}.png"), full_page=True
                    )
                if args.check:
                    assert geometry["pageWidth"] <= width, geometry
                    assert not geometry["clipped"], geometry
                    assert not geometry["overlaps"], geometry
                    assert not geometry["horizontalOverflow"], geometry
                    assert all(chart["height"] >= 120 for chart in geometry["charts"]), geometry
                    page.locator("#testActionButton").scroll_into_view_if_needed()
                    page.locator("#testPresetSelect").select_option("step_90")
                    page.locator("#gravityEnabled").scroll_into_view_if_needed()
            assert not errors, errors
            browser.close()
    finally:
        server.terminate()
        server.wait(timeout=10)


if __name__ == "__main__":
    main()
