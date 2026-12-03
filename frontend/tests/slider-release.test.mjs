import assert from "node:assert/strict";
import test from "node:test";
import { createJointControls } from "../static/js/viewer/joint-controls.js";

test("slider planning waits five seconds from release and resets on a new drag", () => {
  const original = {
    document: globalThis.document,
    window: globalThis.window,
    performance: globalThis.performance,
    setTimeout,
    clearTimeout,
  };
  let now = 0,
    timerId = 0;
  const timers = new Map(),
    elements = new Map(),
    plans = [],
    direct = [];
  function element() {
    const listeners = new Map();
    return {
      value: "0",
      classList: { toggle() {} },
      setAttribute() {},
      addEventListener(type, callback) {
        listeners.set(type, callback);
      },
      emit(type, data = {}) {
        listeners.get(type)?.({ target: this, ...data });
      },
    };
  }
  const window = element();
  const slider = element();
  const state = { q: [0], goalQ: [0], limits: [[-Math.PI, Math.PI]] };
  function advance(milliseconds) {
    now += milliseconds;
    for (const [id, timer] of [...timers])
      if (timer.at <= now) {
        timers.delete(id);
        timer.callback();
      }
  }
  try {
    globalThis.performance = { now: () => now };
    globalThis.window = window;
    globalThis.document = {
      querySelector: element,
      querySelectorAll: () => [],
      getElementById(id) {
        if (!elements.has(id)) elements.set(id, element());
        return elements.get(id);
      },
    };
    globalThis.setTimeout = (callback, delay) => {
      const id = ++timerId;
      timers.set(id, { callback, at: now + delay });
      return id;
    };
    globalThis.clearTimeout = (id) => timers.delete(id);
    createJointControls({
      state,
      robotScene: { ghostRoot: {} },
      poseLibrary: {},
      motion: {
        stopPreview() {},
        setExecuteEnabled() {},
        renderGhost() {},
        setMoveItStatus() {},
        requestPlan(goal) {
          plans.push(goal);
        },
      },
      workspace: {},
      sliders: [slider],
      targetLabelIds: ["targetLabel0"],
      clampJoint: (_, value) => value,
      round: String,
      radToDeg: (v) => (v * 180) / Math.PI,
      hideGhostTarget() {},
      onDirectJoint(index, radians) {
        direct.push([index, radians]);
      },
    });
    slider.emit("pointerdown");
    slider.value = "10";
    slider.emit("input");
    advance(6000);
    assert.equal(plans.length, 0);
    window.emit("pointerup");
    advance(4999);
    assert.equal(plans.length, 0);
    slider.emit("pointerdown");
    slider.value = "20";
    slider.emit("input");
    advance(6000);
    assert.equal(plans.length, 0);
    window.emit("pointerup");
    advance(4999);
    assert.equal(plans.length, 0);
    advance(1);
    assert.equal(plans.length, 1);
    assert.ok(Math.abs(plans[0].q[0] - (20 * Math.PI) / 180) < 1e-9);
    elements.get("jointPlanToggle").emit("click");
    assert.equal(state.planJointMotion, false);
    assert.equal(direct.length, 0, "switching modes must not move the robot");
    slider.emit("pointerdown");
    slider.value = "30";
    slider.emit("input");
    assert.equal(direct.length, 1, "direct input is sent before release");
    assert.ok(Math.abs(direct[0][1] - Math.PI / 6) < 1e-9);
    window.emit("pointerup");
    advance(6000);
    assert.equal(plans.length, 1, "direct mode must never schedule planning");
  } finally {
    Object.assign(globalThis, original);
  }
});
