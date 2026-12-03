// Violet ghost = measured MuJoCo response, never a copy of the nominal animation.
export function createDynamicTwin({
  state,
  robotScene,
  send,
  onReference,
  onInterrupted,
}) {
  const ids = {
    enabled: document.getElementById("simExecute"),
    ghost: document.getElementById("simGhost"),
    curves: document.getElementById("simCurves"),
    gravity: document.getElementById("simGravity"),
    compensation: document.getElementById("simCompensation"),
    stop: document.getElementById("simPause"),
    reset: document.getElementById("simReset"),
    status: document.getElementById("simStatus"),
  };
  const pending = new Map();
  let sequence = 0;
  let snapshot = null;
  let indices = null;
  let owned = false;
  let streaming = false;
  let playback = null;
  let hasSample = false;
  let settingsPending = null;
  let visual = null;
  let visualReference = null;
  let transition = null;
  let lastSampleTime = null;

  function request(type, payload = {}) {
    if (!state.connected)
      return Promise.reject(new Error("WebSocket disconnected"));
    const request_id = `viewer-sim-${++sequence}`;
    return new Promise((resolve, reject) => {
      const timer = window.setTimeout(() => {
        pending.delete(request_id);
        reject(new Error("Simulator acknowledgement timed out"));
      }, 5000);
      pending.set(request_id, { resolve, reject, timer });
      send({ type, request_id, ...payload });
    });
  }

  function compatible(raw) {
    const joints = raw?.model?.joints;
    if (
      !raw?.available ||
      !Array.isArray(joints) ||
      joints.length !== robotScene.jointNames.length
    )
      return null;
    const found = robotScene.jointNames.map((name) =>
      joints.findIndex((joint) => joint.name === name),
    );
    return found.some((index) => index < 0) ? null : found;
  }

  function vector(values) {
    if (!indices || !Array.isArray(values)) return null;
    const q = indices.map((index) => values[index]);
    return q.every(Number.isFinite) ? q : null;
  }

  function renderControls() {
    const available = state.connected && indices !== null;
    state.dynamicAvailable = available;
    ids.enabled.disabled = !available || state.playing || state.isObserver;
    ids.gravity.disabled =
      !available || settingsPending !== null || state.isObserver;
    ids.compensation.disabled =
      !available ||
      settingsPending !== null ||
      snapshot?.controller_mode === "hardware_replica";
    ids.stop.disabled = !available || !snapshot?.running || state.isObserver;
    if (state.isObserver) ids.compensation.disabled = true;
    ids.reset.disabled = !available || state.playing || state.isObserver;
    document.getElementById("jointPlanToggle").disabled =
      state.playing ||
      state.sequenceRunning ||
      state.mirrorActive ||
      state.isObserver;
    for (const input of document.querySelectorAll(".control-list input"))
      input.disabled =
        state.mirrorActive ||
        state.isObserver ||
        state.sequenceRunning ||
        (state.playing && !input.id.startsWith("slider"));
    ids.gravity.checked =
      settingsPending?.gravity_enabled ?? snapshot?.gravity_enabled ?? true;
    ids.compensation.checked =
      settingsPending?.compensation_enabled ??
      snapshot?.compensation_enabled ??
      false;
    if (snapshot?.available && !indices)
      ids.status.textContent = "Incompatible robot model.";
  }

  function failPlayback(message) {
    if (!playback) return;
    const current = playback;
    playback = null;
    owned = false;
    onInterrupted();
    current.reject(new Error(message));
  }

  function update(raw) {
    snapshot = raw;
    indices = compatible(raw);
    const q = vector(raw?.joint_position);
    const reference = vector(raw?.joint_target);
    hasSample ||= Boolean(raw?.running || raw?.time > 0);
    state.simulationQ = q;
    state.dynamicReferenceQ = reference;
    state.simulationValid = Boolean(
      q && hasSample && !raw.error_message && state.connected,
    );
    state.simulationRunning = Boolean(raw?.running);
    state.simulationPhase = raw?.trajectory?.phase || "idle";
    state.simulationOwnsReference = owned;
    if (q && (raw.time !== lastSampleTime || !visual)) {
      const duration =
        raw.running && lastSampleTime !== null && raw.time > lastSampleTime
          ? Math.min(100, Math.max(10, (raw.time - lastSampleTime) * 1000))
          : 0;
      transition = {
        from: visual?.slice() || q.slice(),
        to: q.slice(),
        referenceFrom: visualReference?.slice() || reference?.slice(),
        referenceTo: reference?.slice(),
        start: performance.now(),
        duration,
      };
      if (!visual || !duration) visual = q.slice();
      lastSampleTime = raw.time;
    }
    if (owned && raw?.reference_mode === "external") {
      failPlayback("The simulation reference was changed in the dashboard");
      owned = false;
    }
    if (
      owned &&
      !streaming &&
      !state.mirrorActive &&
      reference &&
      raw?.reference_mode === "trajectory"
    )
      onReference(reference);
    if (playback) {
      const trajectory = raw?.trajectory;
      if (raw?.error_message) failPlayback(raw.error_message);
      else if (!raw?.running || trajectory?.phase === "stopped")
        failPlayback("Simulation interrupted");
      else if (trajectory?.generation !== playback.generation)
        failPlayback("Trajectory replaced by another execution");
      else if (trajectory.phase === "failed") failPlayback(trajectory.error);
      else if (trajectory.phase === "complete") {
        const completed = playback;
        playback = null;
        completed.resolve({ arrived: true });
      } else if (
        trajectory.phase === "settling" ||
        trajectory.elapsed >= playback.duration
      ) {
        const completed = playback;
        playback = null;
        completed.resolve({ arrived: false });
      }
    }
    ids.status.textContent = "";
    robotScene.simulatedRoot.userData.sample = q?.slice();
    renderControls();
  }

  function handleMessage(message) {
    const task = pending.get(message.request_id);
    if (
      task &&
      ["simulation_ack", "simulation_state", "error"].includes(message.type)
    ) {
      window.clearTimeout(task.timer);
      pending.delete(message.request_id);
      if (message.type === "error") task.reject(new Error(message.error));
      else task.resolve(message.simulation);
    }
    if (
      message.type === "simulation_ack" ||
      message.type === "simulation_state"
    )
      update(message.simulation);
    if (
      message.type === "error" &&
      message.command === "simulation_reference"
    ) {
      streaming = false;
      ids.status.textContent = message.error;
    }
  }

  function payload(points) {
    return {
      joint_names: robotScene.jointNames,
      points,
      reset_start: !owned,
      model_id: state.modelId,
    };
  }

  async function play(points) {
    const raw = await request("start_simulation_trajectory", payload(points));
    owned = true;
    streaming = false;
    return new Promise((resolve, reject) => {
      playback = {
        generation: raw.trajectory.generation,
        duration: points.at(-1).t,
        resolve,
        reject,
      };
      update(raw);
    });
  }

  async function beginStream(points) {
    if (!enabled()) return;
    const raw = await request("start_simulation_stream", payload(points));
    owned = true;
    streaming = true;
    update(raw);
  }

  function streamReference(q) {
    if (streaming && enabled())
      send({
        type: "simulation_reference",
        joint_names: robotScene.jointNames,
        q,
      });
  }

  function enabled() {
    return state.dynamicEnabled && state.dynamicAvailable;
  }

  function cancel(message = "Simulation paused", notify = true) {
    if (
      notify &&
      state.connected &&
      !state.isObserver &&
      (owned || snapshot?.running)
    )
      send({ type: "stop_simulation" });
    streaming = false;
    owned = false;
    failPlayback(message);
  }

  function disconnected() {
    cancel("Simulator connection lost", false);
    for (const task of pending.values()) {
      window.clearTimeout(task.timer);
      task.reject(new Error("WebSocket disconnected"));
    }
    pending.clear();
    state.simulationValid = false;
    state.dynamicAvailable = false;
    robotScene.renderSimulated(null, false);
    renderControls();
    ids.status.textContent = "Disconnected";
  }

  function animate(now) {
    if (transition) {
      const alpha = transition.duration
        ? Math.min(1, (now - transition.start) / transition.duration)
        : 1;
      visual = transition.from.map(
        (value, i) => value + (transition.to[i] - value) * alpha,
      );
      if (transition.referenceFrom && transition.referenceTo)
        visualReference = transition.referenceFrom.map(
          (value, i) => value + (transition.referenceTo[i] - value) * alpha,
        );
    }
    robotScene.renderSimulated(
      visual,
      state.showDynamicGhost && state.simulationValid,
    );
    if (
      owned &&
      !streaming &&
      !state.runActive &&
      !state.mirrorActive &&
      visualReference
    )
      robotScene.renderJoints(visualReference);
  }

  ids.enabled.addEventListener("change", () => {
    state.dynamicEnabled = ids.enabled.checked;
    if (!state.dynamicEnabled) cancel();
  });
  ids.ghost.addEventListener("change", () => {
    state.showDynamicGhost = ids.ghost.checked;
  });
  ids.curves.addEventListener("change", () => {
    state.showDynamicChart = ids.curves.checked;
  });
  ids.stop.addEventListener("click", () => cancel());
  ids.reset.addEventListener("click", async () => {
    try {
      cancel();
      const raw = await request("reset_simulation_pose", {
        joint_names: robotScene.jointNames,
        points: [{ t: 0, q: state.q.slice() }],
      });
      hasSample = true;
      update(raw);
    } catch (error) {
      ids.status.textContent = error.message;
    }
  });
  for (const input of [ids.gravity, ids.compensation])
    input.addEventListener("change", async () => {
      settingsPending = {
        gravity_enabled: ids.gravity.checked,
        compensation_enabled: ids.compensation.checked,
      };
      renderControls();
      try {
        update(await request("configure_simulation", settingsPending));
      } catch (error) {
        ids.status.textContent = error.message;
      } finally {
        settingsPending = null;
        renderControls();
      }
    });
  renderControls();
  return {
    update,
    handleMessage,
    play,
    beginStream,
    streamReference,
    enabled,
    cancel,
    disconnected,
    animate,
    renderControls,
  };
}
