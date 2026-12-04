// The browser requests a run; the backend owns timing, settling and failure detection.
export function createPhysicalPlayback({
  state,
  send,
  jointNames,
  onReference,
}) {
  let requestSequence = 0;
  let pending = null;
  let active = null;
  let proximityPaused = Boolean(state.proximityPaused);
  const finishedRuns = new Set();

  function sendPending() {
    if (!pending || pending.sent || proximityPaused) return;
    const task = pending;
    task.sent = true;
    task.timer = window.setTimeout(() => {
      if (pending !== task) return;
      pending = null;
      task.reject(new Error("Physical execution acknowledgement timed out"));
    }, 5000);
    send(task.payload);
  }

  function scheduleRelease(task) {
    task.timerStartedAt = Date.now();
    task.releaseTimer = window.setTimeout(() => {
      if (active !== task) return;
      if (state.connected && state.runActive) finish(false);
      else disconnect();
    }, task.remainingMs);
  }

  function finish(arrived) {
    const task = active;
    active = null;
    window.clearTimeout(task.releaseTimer);
    finishedRuns.add(task.run_id);
    if (finishedRuns.size > 32)
      finishedRuns.delete(finishedRuns.values().next().value);
    task.resolve({ arrived, run_id: task.run_id });
  }

  function start(points, simulate, { waitForArrival = false } = {}) {
    if (!state.connected || !state.runActive)
      return Promise.reject(new Error("RUN is not active"));
    const request_id = `physical-${++requestSequence}`;
    return new Promise((resolve, reject) => {
      pending = {
        request_id,
        resolve,
        reject,
        timer: null,
        sent: false,
        waitForArrival,
        duration: points.at(-1).t,
      };
      pending.payload = {
        type: "start_real_trajectory",
        request_id,
        joint_names: jointNames,
        points,
        simulate,
        model_id: state.modelId,
      };
      proximityPaused = Boolean(state.proximityPaused) || proximityPaused;
      sendPending();
    });
  }

  function handleMessage(message) {
    const execution = message.execution;
    if (execution) {
      proximityPaused = Boolean(execution.proximity_paused);
      if (pending && !execution.real_running) {
        disconnect("Physical execution interrupted");
        return;
      }
      if (pending && proximityPaused) {
        window.clearTimeout(pending.timer);
        pending.timer = null;
      }
    }
    if (pending && message.request_id === pending.request_id) {
      window.clearTimeout(pending.timer);
      if (message.type === "physical_deferred") {
        // No trajectory was accepted: keep this step and retry only after resume.
        pending.sent = false;
        pending.timer = null;
        proximityPaused = true;
        return;
      }
      const task = pending;
      pending = null;
      if (message.type === "error") {
        task.reject(new Error(message.error));
        return;
      }
      if (message.type === "physical_ack") {
        active = { ...task, run_id: message.execution.trajectory.run_id,
          remainingMs: Math.max(0, task.duration) * 1000, paused: false };
        const current = active;
        // Bound the UI wait even if settling feedback is delayed or a sequence
        // cannot confirm arrival. This releases controls, never reports arrival.
        scheduleRelease(current);
      }
    }
    if (pending && !proximityPaused) {
      if (pending.sent && pending.timer === null) {
        // The request was already sent before the pause; wait for its ACK,
        // without submitting a duplicate trajectory.
        const task = pending;
        task.timer = window.setTimeout(() => {
          if (pending !== task) return;
          pending = null;
          task.reject(new Error("Physical execution acknowledgement timed out"));
        }, 5000);
      } else sendPending();
    }
    if (!active || !execution) return;
    if (execution.proximity_paused && !active.paused) {
      active.remainingMs = Math.max(0, active.remainingMs - (Date.now() - active.timerStartedAt));
      window.clearTimeout(active.releaseTimer);
      active.paused = true;
    } else if (!execution.proximity_paused && active.paused) {
      active.paused = false;
      scheduleRelease(active);
    }
    const path = execution.trajectory;
    if (path?.run_id !== active.run_id && finishedRuns.has(path?.run_id))
      return;
    if (path?.joint_reference?.every(Number.isFinite))
      onReference(path.joint_reference);
    if (
      path?.run_id !== active.run_id ||
      !execution.real_running ||
      path?.phase === "cancelled"
    ) {
      const failed = active;
      active = null;
      window.clearTimeout(failed.releaseTimer);
      failed.reject(new Error(path?.error || "Physical execution interrupted"));
    } else if (path.phase === "complete") {
      finish(true);
    } else if (path.phase === "settling" && !active.waitForArrival)
      finish(false);
  }

  function disconnect(reason = "Execution connection lost") {
    for (const task of [pending, active])
      if (task) {
        window.clearTimeout(task.timer);
        window.clearTimeout(task.releaseTimer);
        task.reject(new Error(reason));
      }
    pending = active = null;
  }
  return { start, handleMessage, disconnect };
}
