import * as THREE from "three";
import { loadVelocityScale, saveVelocityScale } from "./joint-settings.js";

export function createMotion({
  state,
  robotScene,
  setTrail,
  displayAngle,
  hideGhostTarget,
  ensureGhost,
  tool0At,
  renderJoints,
  syncSlidersFromState,
  syncSlidersFromGoal,
  renderPoses,
  getExecutionEpoch,
  startChartTrajectory,
  dynamicTwin,
  physicalPlayback,
}) {
  const mvStatus = document.getElementById("mvStatus"),
    mvError = document.getElementById("mvError");
  let previewTicker = null,
    nominalTicker = null,
    nominalResolve = null;
  let statePushPending = false;
  const velocity = document.getElementById("mvVelocity");
  try {
    velocity.value = String(
      loadVelocityScale(
        window.localStorage,
        Number(velocity.min),
        Number(velocity.max),
        state.velocityScale,
      ),
    );
  } catch {
    /* Keep the default when browser storage is unavailable. */
  }
  function updateVelocity() {
    state.velocityScale = Number(velocity.value);
    document.getElementById("mvVelocityVal").textContent =
      `${Math.round(state.velocityScale * 100)}%`;
  }
  updateVelocity();
  velocity.addEventListener("input", () => {
    updateVelocity();
    try {
      saveVelocityScale(window.localStorage, state.velocityScale);
    } catch {
      /* Keep the current speed. */
    }
  });
  function setMoveItStatus(kind, text) {
    mvStatus.className = `mv-pill ${kind}`;
    mvStatus.textContent = text;
  }
  async function moveitFetch(path, payload) {
    const response = await fetch(path, {
      method: payload === undefined ? "GET" : "POST",
      headers: { "Content-Type": "application/json" },
      body: payload === undefined ? undefined : JSON.stringify(payload),
    });
    return response.json();
  }
  async function checkMoveIt() {
    if (state.planning || state.playing || state.plan || state.goal) return;
    try {
      const health = await moveitFetch("/api/moveit/health");
      if (state.planning || state.playing || state.plan || state.goal) return;
      setMoveItStatus(
        health.ok ? "ok" : "fail",
        health.ok ? "ready" : "offline",
      );
      mvError.textContent = health.ok
        ? ""
        : health.error || "MoveIt unavailable";
    } catch (error) {
      setMoveItStatus("fail", "offline");
      mvError.textContent = error.message;
    }
  }
  function pushStateToMoveIt() {
    if (statePushPending) return;
    statePushPending = true;
    moveitFetch("/api/moveit/state", {
      q: state.q,
      model_id: state.modelId,
      session_id: state.sessionId,
    })
      .catch(() => {})
      .finally(() => {
        statePushPending = false;
      });
  }
  function renderGhost(q) {
    robotScene.renderPose(robotScene.ghostJointGroups, q);
  }
  function stopPreview() {
    if (previewTicker !== null) window.clearInterval(previewTicker);
    previewTicker = null;
    robotScene.ghostRoot.visible = false;
  }
  function sampleTrajectory(points, elapsed) {
    if (points.length === 1 || elapsed <= points[0].t) return points[0].q;
    if (elapsed >= points.at(-1).t) return points.at(-1).q;
    let index = 0;
    while (index < points.length - 2 && points[index + 1].t < elapsed) index++;
    const a = points[index],
      b = points[index + 1];
    const ratio = (elapsed - a.t) / (b.t - a.t);
    return a.q.map((value, joint) => value + (b.q[joint] - value) * ratio);
  }
  function previewTrajectory(points) {
    stopPreview();
    robotScene.ghostRoot.visible = true;
    let started = performance.now();
    previewTicker = window.setInterval(() => {
      let elapsed = (performance.now() - started) / 1000;
      if (elapsed > points.at(-1).t + 0.8) {
        started = performance.now();
        elapsed = 0;
      }
      renderGhost(sampleTrajectory(points, elapsed));
    }, 16);
    renderGhost(points[0].q);
  }
  function previewPose(q) {
    stopPreview();
    robotScene.ghostRoot.visible = true;
    renderGhost(q);
    ensureGhost();
    robotScene.ghostTarget.position.copy(tool0At(q, new THREE.Vector3()));
    robotScene.ghostTarget.visible = true;
  }
  function setExecuteEnabled(value) {
    document.getElementById("mvExecute").disabled =
      !value || Boolean(state.isObserver);
  }
  async function requestPlan(goal) {
    if (
      state.playing ||
      state.sliderEditing ||
      performance.now() < (state.sliderPlanReadyAt || 0)
    )
      return;
    if (state.planning) {
      state.planRevision = (state.planRevision || 0) + 1;
      state.goal = goal;
      return;
    }
    const revision = state.planRevision || 0;
    state.planning = true;
    state.plan = null;
    renderPoses();
    setExecuteEnabled(false);
    stopPreview();
    state.commandedQ =
      goal.type === "joint" ? goal.q.slice() : state.goalSeed?.slice();
    setMoveItStatus("planning", "planning…");
    mvError.textContent = "";
    try {
      const result = await moveitFetch("/api/moveit/plan", {
        start:
          !state.runActive && dynamicTwin.enabled() && state.simulationValid
            ? state.simulationQ.slice()
            : state.q.slice(),
        goal,
        limits: state.limits,
        seed: goal.type === "pose" ? state.goalSeed : null,
        velocity_scale: state.velocityScale,
        acceleration_scale: state.velocityScale,
        model_id: state.modelId,
      });
      if (
        revision !== (state.planRevision || 0) ||
        state.sliderEditing ||
        performance.now() < (state.sliderPlanReadyAt || 0)
      )
        return;
      if (!result.ok) throw new Error(result.error || "Planning failed");
      if (
        !Array.isArray(result.points) ||
        !result.points.length ||
        result.points.some(
          (point, index, points) =>
            !Number.isFinite(point.t) ||
            point.t < 0 ||
            (index && point.t <= points[index - 1].t) ||
            !Array.isArray(point.q) ||
            point.q.length !== state.q.length ||
            !point.q.every(Number.isFinite),
        )
      )
        throw new Error("Invalid trajectory");
      document.getElementById("mvTime").textContent =
        `${(result.planning_time * 1000).toFixed(1)} ms`;
      document.getElementById("mvPoints").textContent = result.points.length;
      document.getElementById("mvDuration").textContent =
        `${result.points.at(-1).t.toFixed(2)} s`;
      state.plan = result.points;
      setTrail(result.points);
      previewTrajectory(result.points);
      setExecuteEnabled(!state.mirrorActive);
      setMoveItStatus("ok", "plan ready");
    } catch (error) {
      mvError.textContent = error.message;
      setMoveItStatus("fail", "failed");
    } finally {
      state.planning = false;
      renderPoses();
      if (
        revision !== (state.planRevision || 0) &&
        state.goal &&
        !state.playing
      )
        requestPlan(state.goal);
    }
  }
  function cancelNominal() {
    if (nominalTicker !== null) window.clearInterval(nominalTicker);
    nominalTicker = null;
    if (nominalResolve) {
      nominalResolve(false);
      nominalResolve = null;
    }
  }
  function stopTrajectoryReal() {
    cancelNominal();
    physicalPlayback.disconnect("Execution cancelled");
    sendStop();
  }
  function sendStop() {
    if (state.socket?.readyState === WebSocket.OPEN)
      state.socket.send(JSON.stringify({ type: "stop" }));
  }
  function playNominal(points) {
    return new Promise((resolve) => {
      const epoch = getExecutionEpoch(),
        started = performance.now();
      nominalResolve = resolve;
      function step() {
        if (
          epoch !== getExecutionEpoch() ||
          state.mirrorActive ||
          !state.playing
        ) {
          cancelNominal();
          return;
        }
        const elapsed = (performance.now() - started) / 1000;
        state.q = sampleTrajectory(points, elapsed).map((value, i) =>
          displayAngle(i, value),
        );
        renderJoints();
        syncSlidersFromState();
        if (elapsed >= points.at(-1).t) {
          window.clearInterval(nominalTicker);
          nominalTicker = null;
          nominalResolve = null;
          resolve(true);
        }
      }
      nominalTicker = window.setInterval(step, 16);
      step();
    });
  }
  async function executePlan(
    onDone,
    { waitForArrival = false, advanceOnNominal = false } = {},
  ) {
    if (
      !state.plan ||
      state.playing ||
      state.planning ||
      state.mirrorActive ||
      (state.runActive && !state.robot)
    ) {
      if (onDone) onDone(false);
      return;
    }
    const points = state.plan,
      physical = state.runActive,
      revision = state.planRevision || 0;
    state.plan = null;
    state.playing = true;
    setExecuteEnabled(false);
    stopPreview();
    renderPoses();
    startChartTrajectory(points);
    setMoveItStatus("planning", physical ? "running…" : "simulating…");
    let success = false;
    let replanAfterRelease = false;
    state.lastMotionArrivalConfirmed = true;
    try {
      if (physical) {
        robotScene.ghostRoot.visible = true;
        const outcome = await physicalPlayback.start(
          points,
          dynamicTwin.enabled(),
          { waitForArrival },
        );
        state.lastPhysicalArrivalConfirmed = outcome.arrived;
        state.lastMotionArrivalConfirmed = outcome.arrived;
        replanAfterRelease =
          !advanceOnNominal && (!waitForArrival || !outcome.arrived);
        if (!outcome.arrived) {
          // Advancing a timed sequence is distinct from confirming physical arrival.
          success = advanceOnNominal;
          setMoveItStatus("ok", advanceOnNominal ? "next step" : "ready");
          return;
        }
      } else if (dynamicTwin.enabled()) {
        const outcome = await dynamicTwin.play(points);
        state.lastMotionArrivalConfirmed = outcome.arrived;
        replanAfterRelease = !advanceOnNominal;
        if (!outcome.arrived) {
          success = advanceOnNominal;
          setMoveItStatus("ok", "ready");
          return;
        }
      } else if (!(await playNominal(points)))
        throw new Error("Animation interrupted");
      if (!physical)
        state.q = points.at(-1).q.map((value, i) => displayAngle(i, value));
      if (revision === (state.planRevision || 0)) {
        state.goalQ = state.q.slice();
        state.goal = null;
        state.commandedQ = null;
        syncSlidersFromState();
      }
      pushStateToMoveIt();
      hideGhostTarget();
      setMoveItStatus("ok", "ready");
      success = true;
    } catch (error) {
      renderJoints();
      syncSlidersFromState();
      const cancelled = [
        "Simulation paused",
        "Animation interrupted",
        "MIRROR active",
        "Execution cancelled",
      ].includes(error.message);
      mvError.textContent = cancelled ? "" : error.message;
      setMoveItStatus(
        cancelled ? "idle" : "fail",
        cancelled ? "paused" : "execution failed",
      );
    } finally {
      state.playing = false;
      stopPreview();
      renderPoses();
      dynamicTwin.renderControls();
      if (onDone) onDone(success);
      if (
        replanAfterRelease ||
        (!advanceOnNominal &&
          revision !== (state.planRevision || 0) &&
          state.goal)
      )
        window.setTimeout(() => {
          if (
            state.playing ||
            state.planning ||
            state.isObserver ||
            state.mirrorActive ||
            !state.connected
          )
            return;
          if (revision === (state.planRevision || 0)) {
            state.goal = { type: "joint", q: points.at(-1).q.slice() };
            state.goalQ = state.goal.q.slice();
            syncSlidersFromGoal();
          }
          if (!state.goal) return;
          requestPlan(state.goal);
        }, 0);
    }
  }
  async function runGoal(goal, options = {}) {
    const epoch = getExecutionEpoch();
    if (
      state.sliderEditing ||
      state.mirrorActive ||
      (state.runActive && !state.robot)
    )
      return false;
    // An explicit saved-position command supersedes a pending slider preview.
    state.sliderPlanReadyAt = 0;
    state.goal = goal;
    await requestPlan(goal);
    if (!state.plan || epoch !== getExecutionEpoch()) {
      stopPreview();
      return false;
    }
    const success = await new Promise((resolve) =>
      executePlan(resolve, options),
    );
    return success && epoch === getExecutionEpoch() && !state.mirrorActive;
  }
  return {
    setMoveItStatus,
    checkMoveIt,
    pushStateToMoveIt,
    renderGhost,
    stopPreview,
    previewPose,
    sampleTrajectory,
    setExecuteEnabled,
    requestPlan,
    executePlan,
    runGoal,
    stopTrajectoryReal,
    mvError,
  };
}
