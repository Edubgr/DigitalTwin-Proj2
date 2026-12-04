// Shared physical gripper protocol for the dashboard, viewer and saved paths.
window.createGripperControl = function ({
  button,
  status,
  send,
  getContext,
  onState = () => {},
  onPending = () => {},
  onError = () => {},
}) {
  let closed = null;
  let sequence = 0;
  let pending = null;
  let error = "";
  let proximityPaused = false;

  function submitPending() {
    if (!pending || pending.sent || proximityPaused) return;
    const task = pending;
    task.sent = true;
    task.timer = window.setTimeout(() => {
      if (pending !== task) return;
      closed = null;
      finish({ error: "Timeout waiting for gripper confirmation" });
    }, 2500);
    try {
      send({ type: "set_gripper", request_id: task.request_id, closed: task.closed, mode: "run" });
    } catch (err) { finish({ error: err.message }); }
  }

  function unavailable() {
    const context = getContext();
    if (!context.connected) return "Connect to the backend to control the gripper";
    if (context.observer) return "Another session controls the robot";
    if (context.mirror)
      return "Disable MIRROR and enable RUN to control the gripper";
    if (!context.runActive) return "Enable physical RUN to control the gripper";
    if (!context.robot) return "ESP32 is unavailable";
    return "";
  }

  function render() {
    const reason = unavailable();
    const busy = getContext().busy;
    button.disabled = Boolean(pending || reason || busy);
    button.textContent = pending
      ? pending.closed
        ? "Closing gripper…"
        : "Opening gripper…"
      : closed === true
        ? "Open gripper"
        : "Close gripper";
    button.setAttribute("aria-busy", String(Boolean(pending)));
    button.title =
      reason ||
      (busy
        ? "Wait for the current action to finish"
        : closed === true
          ? "Open gripper to 140°"
          : "Close gripper to 65°");
    status.textContent =
      error ||
      (pending
        ? "Waiting for ESP32 confirmation…"
        : closed === null
          ? "Gripper state unknown"
          : closed
            ? "Gripper closed · 65° commanded"
            : "Gripper open · 140° commanded");
  }

  function finish(message) {
    const task = pending;
    pending = null;
    window.clearTimeout(task.timer);
    onPending(false);
    if (message.ok === true && message.closed === task.closed) {
      closed = message.closed;
      error = "";
      onState(closed);
      task.resolve(message);
    } else {
      error = message.error || "Gripper confirmation mismatch";
      task.reject(new Error(error));
    }
    render();
  }

  function request(target) {
    if (typeof target !== "boolean")
      return Promise.reject(new Error("closed must be a boolean"));
    const reason = unavailable();
    if (reason || pending)
      return Promise.reject(
        new Error(reason || "Gripper command already in progress"),
      );
    return new Promise((resolve, reject) => {
      const request_id = `gripper-${++sequence}`;
      pending = { request_id, closed: target, resolve, reject, timer: null, sent: false };
      onPending(true);
      error = "";
      render();
      submitPending();
    });
  }

  function cancel(reason = "Execution interrupted") {
    if (pending) finish({ error: reason });
    render();
  }

  function handleMessage(message) {
    if (
      pending &&
      message.request_id === pending.request_id &&
      (message.type === "gripper_ack" ||
        (message.type === "error" && message.command === "set_gripper"))
    ) {
      if (message.deferred === true) {
        window.clearTimeout(pending.timer);
        pending.timer = null;
        pending.sent = false;
        proximityPaused = true;
        return true;
      }
      finish(message);
      return true;
    }
    if (message.type === "feedback") {
      proximityPaused = Boolean(message.execution?.proximity_paused);
      closed =
        typeof message.gripper_closed === "boolean"
          ? message.gripper_closed
          : null;
      if (closed !== null) onState(closed);
      if (pending && unavailable()) cancel("RUN interrupted or ESP32 unavailable");
      if (pending && !pending.sent) submitPending();
      render();
    }
    return false;
  }

  button.addEventListener("click", async () => {
    if (button.disabled) return;
    try {
      await request(closed !== true);
    } catch (err) {
      onError(err.message);
    }
  });
  render();
  return { request, cancel, handleMessage, render };
};
