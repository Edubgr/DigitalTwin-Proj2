import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";
import test from "node:test";

test("sensor panel distinguishes unavailable, no echo, clear, blocked and stale", () => {
  const elements = Object.fromEntries(
    ["proximityStatus", "proximityDistance", "proximityInterlock"].map((id) => [
      id,
      { textContent: "" },
    ]),
  );
  const context = {
    window: {},
    document: { getElementById: (id) => elements[id] },
  };
  runInNewContext(
    readFileSync(new URL("../static/js/proximity.js", import.meta.url), "utf8"),
    context,
  );
  const render = context.window.renderProximity;
  render(null);
  assert.match(elements.proximityStatus.textContent, /Not available/);
  render({ available: true, valid: false, state: "unknown", latched: true });
  assert.equal(elements.proximityStatus.textContent, "No valid echo");
  assert.equal(elements.proximityDistance.textContent, "--");
  render({ available: true, valid: true, kind: "infrared", state: "blocked",
    latched: true, clear_remaining_ms: 1400 }, {proximity_paused: true});
  assert.match(elements.proximityInterlock.textContent, /resume in 1.4 s if clear/);
  assert.equal(elements.proximityDistance.textContent, "Not measured (digital sensor)");
  render({ available: true, valid: true, kind: "infrared", state: "clear",
    latched: true, clear_remaining_ms: 0 }, {proximity_paused: true, proximity_resuming: true});
  assert.equal(elements.proximityInterlock.textContent, "Resuming motion");
  render({
    available: true,
    valid: true,
    state: "blocked",
    distance_mm: 150,
    latched: true,
  });
  assert.equal(elements.proximityDistance.textContent, "15.0 cm");
  assert.equal(elements.proximityInterlock.textContent, "Motion inhibited");
  render({
    available: true,
    valid: true,
    state: "clear",
    distance_mm: 300,
    latched: true,
  });
  assert.equal(elements.proximityInterlock.textContent, "Motion inhibited");
  render({
    available: true,
    valid: false,
    state: "stale",
    distance_mm: null,
    latched: true,
  });
  assert.equal(elements.proximityStatus.textContent, "Sensor data expired");
  assert.equal(elements.proximityDistance.textContent, "--");
});
