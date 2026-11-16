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
  const finishedRuns = new Set();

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
      const timer = window.setTimeout(() => {
        pending = null;
        reject(new Error("Physical execution acknowledgement timed out"));
      }, 5000);
      pending = {
        request_id,
        resolve,
        reject,
        timer,
        waitForArrival,
        duration: points.at(-1).t,
      };
      send({
        type: "start_real_trajectory",
        request_id,
        joint_names: jointNames,
        points,
        simulate,
        model_id: state.modelId,
      });
    });
  }

  function handleMessage(message) {
    if (pending && message.request_id === pending.request_id) {
      window.clearTimeout(pending.timer);
      const task = pending;
      pending = null;
      if (message.type === "error") {
        task.reject(new Error(message.error));
        return;
      }
      if (message.type === "physical_ack") {
        active = { ...task, run_id: message.execution.trajectory.run_id };
        const current = active;
        // Bound the UI wait even if settling feedback is delayed or a sequence
        // cannot confirm arrival. This releases controls, never reports arrival.
        current.releaseTimer = window.setTimeout(
          () => {
            if (active !== current) return;
            if (state.connected && state.runActive) finish(false);
            else disconnect();
          },
          Math.max(0, current.duration) * 1000,
        );
      }
    }
    const execution = message.execution;
    if (!active || !execution) return;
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
