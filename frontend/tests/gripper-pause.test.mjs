import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {runInNewContext} from "node:vm";
import test from "node:test";

function fixture() {
  const context = {window: {setTimeout, clearTimeout}};
  runInNewContext(readFileSync(new URL("../static/js/gripper.js", import.meta.url), "utf8"), context);
  const sent = [];
  const control = context.window.createGripperControl({
    button: {addEventListener() {}, setAttribute() {}}, status: {},
    send: message => sent.push(message),
    getContext: () => ({connected: true, runActive: true, robot: true}),
  });
  return {control, sent};
}

test("unsent gripper step deferred by presence resumes, without replaying uncertain commands", async () => {
  const {control, sent} = fixture();
  const promise = control.request(true);
  control.handleMessage({type: "gripper_ack", request_id: sent[0].request_id, ok: false, deferred: true});
  control.handleMessage({type: "feedback", execution: {proximity_paused: true}});
  assert.equal(sent.length, 1);
  control.handleMessage({type: "feedback", execution: {proximity_paused: false}});
  assert.equal(sent.length, 2);
  assert.equal(sent[1].request_id, sent[0].request_id);
  control.handleMessage({type: "gripper_ack", request_id: sent[1].request_id, ok: true, closed: true});
  assert.equal((await promise).closed, true);
});

test("gripper failure after submission is not retried automatically", async () => {
  const {control, sent} = fixture();
  const promise = control.request(true);
  const rejected = assert.rejects(promise, /acknowledgement lost/);
  control.handleMessage({type: "gripper_ack", request_id: sent[0].request_id, ok: false, error: "acknowledgement lost"});
  await rejected;
  control.handleMessage({type: "feedback", execution: {proximity_paused: false}});
  assert.equal(sent.length, 1);
});
