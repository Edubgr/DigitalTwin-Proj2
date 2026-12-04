import assert from "node:assert/strict";
import test from "node:test";
import { createPhysicalPlayback } from "../static/js/viewer/physical-playback.js";

globalThis.window = { setTimeout, clearTimeout };

function fixture() {
  const sent = [];
  const playback = createPhysicalPlayback({
    state: { connected: true, runActive: true, modelId: "model" },
    send: (message) => sent.push(message),
    jointNames: ["joint"],
    onReference: () => {},
  });
  function feedback(run_id, phase, request_id, proximity_paused = false) {
    playback.handleMessage({
      type: request_id ? "physical_ack" : "feedback",
      request_id,
      execution: {
        real_running: true,
        proximity_paused,
        trajectory: { run_id, phase, joint_reference: [0] },
      },
    });
  }
  return { sent, playback, feedback };
}

test("settling releases a manual command without claiming arrival", async () => {
  const { sent, playback, feedback } = fixture();
  const first = playback.start([{ t: 0, q: [0] }], false);
  feedback("first", "playing", sent.at(-1).request_id);
  feedback("first", "settling");
  assert.deepEqual(await first, { arrived: false, run_id: "first" });

  const next = playback.start([{ t: 0, q: [0] }], false);
  feedback("next", "playing", sent.at(-1).request_id);
  feedback("first", "complete"); // A delayed old frame must not cancel the new command.
  feedback("next", "complete");
  assert.deepEqual(await next, { arrived: true, run_id: "next" });
  assert.equal(sent.length, 2);
  assert.ok(sent.every((message) => message.type === "start_real_trajectory"));
});

test("settling is not mistaken for confirmed physical arrival", async () => {
  const { sent, playback, feedback } = fixture();
  let resolved = false;
  const promise = playback.start([{ t: 0, q: [0] }], false, {
    waitForArrival: true,
  });
  promise.then(() => {
    resolved = true;
  });
  feedback("sequence", "playing", sent.at(-1).request_id);
  feedback("sequence", "settling");
  await Promise.resolve();
  assert.equal(resolved, false);
  feedback("sequence", "complete");
  assert.equal((await promise).arrived, true);
});

test("nominal deadline releases the UI even without settling feedback", async () => {
  const previousWindow = globalThis.window;
  const timers = new Map();
  let sequence = 0;
  globalThis.window = {
    setTimeout(fn, delay) {
      const id = ++sequence;
      timers.set(id, { fn, delay });
      return id;
    },
    clearTimeout(id) {
      timers.delete(id);
    },
  };
  try {
    const { sent, playback, feedback } = fixture();
    const promise = playback.start(
      [
        { t: 0, q: [0] },
        { t: 1, q: [1] },
      ],
      false,
      { waitForArrival: true },
    );
    feedback("waiting", "playing", sent.at(-1).request_id);
    assert.equal(timers.size, 1);
    const timer = [...timers.values()][0];
    assert.equal(timer.delay, 1000);
    timer.fn();
    assert.equal((await promise).arrived, false);
    assert.equal(sent.length, 1);
  } finally {
    globalThis.window = previousWindow;
  }
});

test("presence pause freezes nominal Path timer until resume", async () => {
  const previousWindow = globalThis.window;
  const timers = new Map();
  let sequence = 0;
  globalThis.window = {
    setTimeout(fn, delay) { const id = ++sequence; timers.set(id, {fn, delay}); return id; },
    clearTimeout(id) { timers.delete(id); },
  };
  try {
    const { sent, playback, feedback } = fixture();
    const promise = playback.start([{t: 0, q: [0]}, {t: 10, q: [1]}], false);
    feedback("paused-run", "playing", sent.at(-1).request_id);
    feedback("paused-run", "paused", undefined, true);
    assert.equal(timers.size, 0);
    feedback("paused-run", "paused", undefined, true);
    assert.equal(timers.size, 0);
    feedback("paused-run", "playing");
    assert.equal(timers.size, 1);
    feedback("paused-run", "complete");
    assert.equal((await promise).arrived, true);
  } finally { globalThis.window = previousWindow; }
});

test("a Path step finishing planning during presence waits and repeating cycles continue", async () => {
  const { sent, playback, feedback } = fixture();
  for (let cycle = 0; cycle < 3; cycle++) {
    const promise = playback.start([{t: 0, q: [0]}, {t: 10, q: [1]}], true);
    const request = sent.at(-1);
    playback.handleMessage({type: "physical_deferred", request_id: request.request_id,
      execution: {real_running: true, proximity_paused: true}});
    let settled = false;
    promise.finally(() => { settled = true; });
    const before = sent.length;
    feedback("previous-step", "paused", undefined, true);
    await Promise.resolve();
    assert.equal(settled, false);
    assert.equal(sent.length, before);
    feedback("previous-step", "holding");
    assert.equal(sent.length, before + 1);
    assert.deepEqual(sent.at(-1), request); // Retry the same saved step, not a new cycle.
    feedback(`cycle-${cycle}`, "playing", request.request_id);
    feedback(`cycle-${cycle}`, "complete");
    assert.equal((await promise).arrived, true);
  }
});

test("STOP discards a deferred Path step and later clearance cannot submit it", async () => {
  const { sent, playback } = fixture();
  const promise = playback.start([{t: 0, q: [0]}], false);
  const rejected = assert.rejects(promise, /interrupted/);
  playback.handleMessage({type: "physical_deferred", request_id: sent.at(-1).request_id,
    execution: {real_running: true, proximity_paused: true}});
  playback.handleMessage({execution: {real_running: false, proximity_paused: false}});
  await rejected;
  playback.handleMessage({execution: {real_running: true, proximity_paused: false}});
  assert.equal(sent.length, 1);
});
