import assert from "node:assert/strict";
import test from "node:test";
import {
  loadVelocityScale,
  saveVelocityScale,
  loadJointLimits,
  saveJointLimits,
} from "../static/js/viewer/joint-settings.js";

const defaults = [
  [-Math.PI / 2, Math.PI / 2],
  [-Math.PI / 2, Math.PI / 2],
];
test("velocity survives reload and invalid saved speeds use the default", () => {
  const saved = storage();
  assert.equal(loadVelocityScale(saved, 0.1, 1, 0.5), 0.5);
  saveVelocityScale(saved, 0.7);
  assert.equal(loadVelocityScale(saved, 0.1, 1, 0.5), 0.7);
  for (const raw of ["invalid", "null", "0", "2", '"0.7"']) {
    saved.setItem("twin.velocityScale", raw);
    assert.equal(loadVelocityScale(saved, 0.1, 1, 0.5), 0.5);
  }
});
function storage() {
  const values = new Map();
  return {
    getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, value),
  };
}
test("joint limits survive reload and are isolated by model", () => {
  const saved = storage();
  const limits = [
    [-1, 1],
    [-0.5, 0.75],
  ];
  saveJointLimits(saved, "model-a", limits);
  assert.deepEqual(
    loadJointLimits(saved, "model-a", defaults, Math.PI),
    limits,
  );
  assert.deepEqual(
    loadJointLimits(saved, "model-b", defaults, Math.PI),
    defaults,
  );
  saveJointLimits(saved, "model-a", defaults);
  assert.deepEqual(
    loadJointLimits(saved, "model-a", defaults, Math.PI),
    defaults,
  );
});
test("invalid or unavailable storage falls back to safe model limits", () => {
  const saved = storage();
  for (const value of [
    "invalid",
    "null",
    "[]",
    JSON.stringify([
      [-5, 5],
      [-1, 1],
    ]),
    JSON.stringify([
      [1, -1],
      [-1, 1],
    ]),
  ]) {
    saved.setItem("model", value);
    assert.deepEqual(
      loadJointLimits(saved, "model", defaults, Math.PI),
      defaults,
    );
  }
  const unavailable = {
    getItem() {
      throw new Error("blocked");
    },
    setItem() {
      throw new Error("blocked");
    },
  };
  assert.deepEqual(
    loadJointLimits(unavailable, "model", defaults, Math.PI),
    defaults,
  );
  assert.doesNotThrow(() => saveJointLimits(unavailable, "model", defaults));
});
