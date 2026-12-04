export function createPoseLibrary({
  state,
  gripper,
  round,
  radToDeg,
  previewPose,
  syncSlidersFromGoal,
  hideGhostTarget,
  runGoal,
  setMoveItStatus,
  mvError,
  stopMotion,
}) {
  const POSES_KEY = "twin.poses";

  const poseList = document.getElementById("poseList");
  const poseCount = document.getElementById("poseCount");
  const poseSave = document.getElementById("poseSave");
  const gripperAction = document.getElementById("gripperAction");
  const poseRunAll = document.getElementById("poseRunAll");
  const poseClear = document.getElementById("poseClear");
  const poseRepeat = document.getElementById("poseRepeat");
  const poseStop = document.getElementById("poseStop");
  const poseDelay = document.getElementById("poseDelay");
  let delaySeconds = 1;
  let delayTimer = null;
  let delayResolve = null;
  try {
    const saved = JSON.parse(
      window.localStorage.getItem("twin.pathDelaySeconds"),
    );
    if (
      typeof saved === "number" &&
      Number.isFinite(saved) &&
      saved >= 0 &&
      saved <= 60
    )
      delaySeconds = saved;
  } catch {
    /* Keep the default delay. */
  }
  poseDelay.value = String(delaySeconds);
  poseDelay.addEventListener("change", () => {
    const value = Number.parseFloat(poseDelay.value);
    if (Number.isFinite(value) && value >= 0 && value <= 60) {
      delaySeconds = value;
      try {
        window.localStorage.setItem(
          "twin.pathDelaySeconds",
          JSON.stringify(value),
        );
      } catch {
        /* Keep the current delay. */
      }
    }
    poseDelay.value = String(delaySeconds);
  });

  let poses = [];
  let sequenceRunning = false;
  let clearArmed = false;
  let actionRunning = false;
  let draggedPose = null;
  let executionEpoch = 0;

  function nextGripperClosed() {
    const last = poses
      .slice()
      .reverse()
      .find((pose) => pose.type === "gripper");
    return !(last ? last.closed : state.gripperClosed);
  }

  function updateGripperAction() {
    gripperAction.textContent = nextGripperClosed()
      ? "Add gripper close"
      : "Add gripper open";
  }

  function cancelPoseExecution() {
    executionEpoch += 1;
    if (delayTimer !== null) window.clearTimeout(delayTimer);
    delayTimer = null;
    if (delayResolve) {
      const resolve = delayResolve;
      delayResolve = null;
      resolve(false);
    }
    gripper.cancel();
  }

  function waitBetweenSteps(epoch) {
    if (epoch !== executionEpoch) return Promise.resolve(false);
    setMoveItStatus("idle", `waiting ${delaySeconds}s`);
    return new Promise((resolve) => {
      delayResolve = resolve;
      let remaining = delaySeconds * 1000;
      let previous = Date.now();
      function tick() {
        const now = Date.now();
        if (!state.proximityPaused) remaining -= now - previous;
        previous = now;
        if (remaining <= 0 || epoch !== executionEpoch) {
          delayTimer = delayResolve = null;
          resolve(epoch === executionEpoch);
        } else delayTimer = window.setTimeout(tick, 50);
      }
      delayTimer = window.setTimeout(tick, 50);
    });
  }

  function loadPoses() {
    try {
      const raw = window.localStorage.getItem(POSES_KEY);
      const parsed = raw ? JSON.parse(raw) : [];
      poses = Array.isArray(parsed)
        ? parsed
            .filter(
              (item) =>
                item &&
                typeof item === "object" &&
                ((item.type === "gripper" &&
                  typeof item.closed === "boolean") ||
                  ((item.type === undefined || item.type === "pose") &&
                    Array.isArray(item.q) &&
                    item.q.length === state.q.length &&
                    item.q.every(Number.isFinite))),
            )
            .map((item) =>
              item.type === "gripper" ? item : { ...item, type: "pose" },
            )
        : [];
    } catch {
      poses = [];
    }
  }

  function savePoses() {
    try {
      window.localStorage.setItem(POSES_KEY, JSON.stringify(poses));
    } catch {
      // Sem armazenamento: as poses valem só para esta sessão.
    }
  }

  // Uma pose salva sob outros limites pode cair fora da janela
  // atual. Em vez de falhar na hora de executar, ela é marcada.
  function poseOutside(pose) {
    if (pose.type === "gripper") {
      return false;
    }
    if (pose.kinematic_hash && pose.kinematic_hash !== state.kinematicHash)
      return true;

    return pose.q.some((value, index) => {
      const [low, high] = state.limits[index];
      return value < low - 1e-6 || value > high + 1e-6;
    });
  }

  function renderPoses() {
    poseList.innerHTML = "";

    poseCount.textContent = poses.length ? `${poses.length} saved` : "none";

    const busy =
      sequenceRunning ||
      actionRunning ||
      state.playing ||
      state.planning ||
      state.gripperPending;
    poseRunAll.disabled =
      state.mirrorActive || state.isObserver || poses.length < 1 || busy;
    poseClear.disabled = poses.length < 1 || busy;
    poseSave.disabled = busy;
    gripperAction.disabled = busy;
    poseRepeat.disabled = Boolean(state.mirrorActive || state.isObserver);
    poseDelay.disabled = busy || Boolean(state.isObserver);
    poseStop.disabled =
      !(sequenceRunning || actionRunning) || Boolean(state.isObserver);
    updateGripperAction();
    gripper.render();

    if (!poses.length) {
      const empty = document.createElement("div");
      empty.className = "pose-empty";
      empty.textContent = "No saved positions.";
      poseList.appendChild(empty);
      return;
    }

    poses.forEach((pose, index) => {
      const outside = poseOutside(pose);

      const row = document.createElement("div");
      row.className = `pose-row${outside ? " outside" : ""}`;
      row.title =
        pose.type === "gripper"
          ? "drag to reorder"
          : "click to preview final position";
      row.draggable = !busy;
      row.addEventListener("click", (event) => {
        if (
          event.target.closest("button, input") ||
          busy ||
          pose.type !== "pose"
        ) {
          return;
        }
        previewPose(pose.q);
      });
      row.addEventListener("dragstart", (event) => {
        draggedPose = pose;
        event.dataTransfer.effectAllowed = "move";
        event.dataTransfer.setData("text/plain", String(index));
        row.classList.add("dragging");
      });
      row.addEventListener("dragend", () => {
        draggedPose = null;
        row.classList.remove("dragging");
      });
      row.addEventListener("dragover", (event) => {
        event.preventDefault();
        event.dataTransfer.dropEffect = "move";
        row.classList.add("drag-over");
      });
      row.addEventListener("dragleave", () =>
        row.classList.remove("drag-over"),
      );
      row.addEventListener("drop", (event) => {
        event.preventDefault();
        row.classList.remove("drag-over");
        const raw = event.dataTransfer.getData("text/plain");
        const from = Number(raw);
        if (
          !draggedPose ||
          !/^\d+$/.test(raw) ||
          !Number.isInteger(from) ||
          from < 0 ||
          from >= poses.length ||
          poses[from] !== draggedPose ||
          from === index ||
          sequenceRunning ||
          actionRunning ||
          state.playing ||
          state.planning ||
          state.gripperPending
        )
          return;
        draggedPose = null;
        const [pose] = poses.splice(from, 1);
        poses.splice(index, 0, pose);
        savePoses();
        renderPoses();
      });

      const drag = document.createElement("span");
      drag.className = "pose-drag";
      drag.title = "drag to reorder";
      drag.textContent = "⠿";

      const name = document.createElement("span");
      name.className = "pose-name";
      name.textContent =
        pose.type === "gripper"
          ? pose.closed
            ? "Close gripper"
            : "Open gripper"
          : pose.name || `Pose ${index + 1}`;

      if (pose.type !== "gripper") {
        name.addEventListener("dblclick", () => {
          if (busy) return;
          const input = document.createElement("input");
          input.type = "text";
          input.className = "pose-name-input";
          input.value = pose.name || `Pose ${index + 1}`;
          input.maxLength = 40;
          name.replaceWith(input);
          input.focus();
          input.select();
          const commit = () => {
            const val = input.value.trim();
            pose.name = val || `Pose ${index + 1}`;
            savePoses();
            renderPoses();
          };
          input.addEventListener("blur", commit);
          input.addEventListener("keydown", (e) => {
            if (e.key === "Enter") input.blur();
            if (e.key === "Escape") {
              input.value = pose.name || `Pose ${index + 1}`;
              input.blur();
            }
          });
        });
      }

      const angles = document.createElement("span");
      angles.className = outside ? "pose-warn" : "pose-q";
      angles.textContent =
        pose.type === "gripper"
          ? `gripper ${pose.closed ? "closed" : "open"}`
          : outside
            ? "out of limits"
            : pose.q.map((value) => `${round(radToDeg(value))}°`).join(" / ");

      const actions = document.createElement("div");
      actions.className = "pose-acts";

      const go = document.createElement("button");
      go.className = "pose-act";
      go.type = "button";
      go.textContent = "▶";
      go.title =
        pose.type === "gripper"
          ? "execute this gripper action"
          : "plan and execute this position";
      go.disabled = outside || busy || state.mirrorActive || state.isObserver;
      go.addEventListener("click", async () => {
        if (
          sequenceRunning ||
          actionRunning ||
          state.gripperPending ||
          state.isObserver
        )
          return;
        actionRunning = true;
        state.poseActionRunning = true;
        renderPoses();
        try {
          mvError.textContent = "";
          await runPose(index);
        } finally {
          actionRunning = false;
          state.poseActionRunning = false;
          renderPoses();
        }
      });

      const remove = document.createElement("button");
      const copy = document.createElement("button");
      copy.className = "pose-act";
      copy.type = "button";
      copy.textContent = "Copy";
      copy.title = "duplicate this step";
      copy.disabled = busy || state.isObserver;
      copy.addEventListener("click", () => {
        if (
          sequenceRunning ||
          actionRunning ||
          state.playing ||
          state.planning ||
          state.gripperPending ||
          state.isObserver
        )
          return;
        const duplicate =
          pose.type === "gripper"
            ? { ...pose }
            : {
                ...pose,
                q: pose.q.slice(),
                name: `${pose.name || `Pose ${index + 1}`} (copy)`,
              };
        poses.splice(index + 1, 0, duplicate);
        savePoses();
        renderPoses();
      });
      remove.className = "pose-act del";
      remove.type = "button";
      remove.textContent = "×";
      remove.title = "delete";
      remove.disabled = busy;
      remove.addEventListener("click", () => {
        poses.splice(index, 1);
        savePoses();
        renderPoses();
      });

      actions.appendChild(go);
      actions.appendChild(copy);
      actions.appendChild(remove);

      row.appendChild(drag);
      row.appendChild(name);
      row.appendChild(angles);
      row.appendChild(actions);
      poseList.appendChild(row);
    });
  }

  async function runPose(index) {
    const waitEpoch = executionEpoch;
    while (state.proximityPaused && waitEpoch === executionEpoch && state.connected && state.runActive)
      await new Promise((resolve) => window.setTimeout(resolve, 50));
    if (waitEpoch !== executionEpoch) return false;
    const pose = poses[index];

    if (
      !pose ||
      poseOutside(pose) ||
      state.playing ||
      state.planning ||
      state.mirrorActive ||
      state.isObserver
    ) {
      return false;
    }

    if (pose.type === "gripper") {
      const epoch = executionEpoch;
      const physical = state.runActive;
      try {
        if (physical) {
          const ack = await gripper.request(pose.closed);
          if (ack.closed !== pose.closed)
            throw new Error("SERVO confirmation mismatch");
        }
        if (epoch !== executionEpoch || state.mirrorActive) return false;
        state.gripperClosed = pose.closed;
        updateGripperAction();
        setMoveItStatus(
          "ok",
          physical
            ? "gripper ready"
            : `simulation: gripper ${pose.closed ? "closed" : "open"}`,
        );
        await new Promise((resolve) => window.setTimeout(resolve, 350));
        return (
          epoch === executionEpoch &&
          !state.mirrorActive &&
          (!physical || (state.runActive && state.robot && state.connected))
        );
      } catch (err) {
        mvError.textContent = String(err);
        setMoveItStatus("fail", "gripper not confirmed");
        return false;
      }
    }

    state.goalQ = pose.q.slice();
    syncSlidersFromGoal();
    hideGhostTarget();

    return runGoal(
      { type: "joint", q: pose.q.slice() },
      { waitForArrival: sequenceRunning, advanceOnNominal: sequenceRunning },
    );
  }

  poseSave.addEventListener("click", () => {
    const q = state.mirrorActive ? state.realJointPosition : state.goalQ;
    if (
      (state.mirrorActive && (!state.connected || !state.robot)) ||
      !Array.isArray(q) ||
      q.length !== state.q.length ||
      !q.every(Number.isFinite)
    ) {
      mvError.textContent = state.mirrorActive
        ? "Cannot save MIRROR position: live robot feedback is unavailable"
        : "Cannot save position: invalid target joint values";
      return;
    }
    poses.push({
      type: "pose",
      kinematic_hash: state.kinematicHash,
      name: `Position ${poses.filter((item) => item.type !== "gripper").length + 1}`,
      q: q.slice(),
    });
    savePoses();
    renderPoses();
  });

  gripperAction.addEventListener("click", () => {
    if (
      sequenceRunning ||
      actionRunning ||
      state.playing ||
      state.planning ||
      state.gripperPending
    )
      return;
    poses.push({ type: "gripper", closed: nextGripperClosed() });
    savePoses();
    renderPoses();
  });

  poseRunAll.addEventListener("click", async () => {
    if (
      sequenceRunning ||
      actionRunning ||
      state.playing ||
      state.planning ||
      state.mirrorActive ||
      state.isObserver ||
      state.gripperPending
    ) {
      return;
    }

    const invalid = poses.findIndex(poseOutside);
    if (invalid !== -1) {
      mvError.textContent = `Step ${invalid + 1} is outside current limits or belongs to a different robot model`;
      setMoveItStatus("fail", "sequence blocked");
      return;
    }
    const fila = poses.map((pose, index) => ({ pose, index }));
    if (!fila.length) return;

    sequenceRunning = true;
    state.sequenceRunning = true;
    mvError.textContent = "";
    renderPoses();

    let parouEm = -1;
    const epoch = executionEpoch;
    let currentStep = 0;
    let cycle = 0;

    try {
      do {
        cycle += 1;
        for (let i = 0; i < fila.length; i += 1) {
          currentStep = i + 1;
          if (epoch !== executionEpoch) {
            parouEm = i + 1;
            break;
          }
          setMoveItStatus(
            "planning",
            `sequence ${i + 1}/${fila.length}${poseRepeat.checked ? ` · cycle ${cycle}` : ""}`,
          );

          const ok = await runPose(fila[i].index);

          if (!ok || epoch !== executionEpoch) {
            parouEm = i + 1;
            break;
          }
          if (
            (i + 1 < fila.length || poseRepeat.checked) &&
            !(await waitBetweenSteps(epoch))
          ) {
            parouEm = i + 1;
            break;
          }
        }
        if (parouEm > 0 || !poseRepeat.checked || epoch !== executionEpoch)
          break;
      } while (poseRepeat.checked && epoch === executionEpoch);
      if (epoch !== executionEpoch && parouEm < 0) parouEm = currentStep || 1;
    } catch (error) {
      mvError.textContent = `Sequence: ${error.message}`;
      parouEm = currentStep || 1;
    } finally {
      sequenceRunning = false;
      state.sequenceRunning = false;
      renderPoses();
    }

    if (parouEm > 0) {
      setMoveItStatus("fail", `stopped at ${parouEm}`);
    } else {
      setMoveItStatus("ok", "sequence finished");
    }
  });

  poseStop.addEventListener("click", () => {
    if (!(sequenceRunning || actionRunning) || state.isObserver) return;
    poseRepeat.checked = false;
    cancelPoseExecution();
    stopMotion();
  });

  poseClear.addEventListener("click", () => {
    // Apagar tudo é destrutivo, então pede o segundo clique.
    if (!clearArmed) {
      clearArmed = true;
      poseClear.textContent = "Confirm?";
      window.setTimeout(() => {
        clearArmed = false;
        poseClear.textContent = "Clear";
      }, 3000);
      return;
    }

    clearArmed = false;
    poseClear.textContent = "Clear";
    poses = [];
    savePoses();
    renderPoses();
  });

  return {
    renderPoses,
    loadPoses,
    nextGripperClosed,
    updateGripperAction,
    cancelPoseExecution,
    get poses() {
      return poses;
    },
    get sequenceRunning() {
      return sequenceRunning;
    },
    get actionRunning() {
      return actionRunning;
    },
    get executionEpoch() {
      return executionEpoch;
    },
    get gripperAction() {
      return gripperAction;
    },
    get poseRunAll() {
      return poseRunAll;
    },
  };
}
