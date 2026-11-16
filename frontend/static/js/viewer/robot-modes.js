export function createRobotModes({
  state,
  robotScene,
  poseLibrary,
  motion,
  motorChart,
  sliders,
  send,
  realMotorToJointDeg,
  degreesToRadians,
  renderJoints,
  syncSlidersFromState,
  pushToRealRobot,
  dynamicTwin,
}) {
  const btnRun = document.getElementById("btnRun");

  function updateRunButton() {
    if (!btnRun) return;
    if (state.runActive) {
      btnRun.classList.add("active");
      btnRun.textContent = "■ RUN: ON";
      btnRun.title = "Stop robot";
    } else {
      btnRun.classList.remove("active");
      btnRun.textContent = "▶ RUN";
      btnRun.title = "Enable robot control";
    }
    poseLibrary.renderPoses();
  }

  function toggleRun() {
    if (
      !state.runActive &&
      (poseLibrary.actionRunning ||
        poseLibrary.sequenceRunning ||
        state.playing ||
        state.planning)
    )
      return;
    poseLibrary.cancelPoseExecution();
    state.runActive = !state.runActive;
    state.sendReal = state.runActive;

    // Mutual exclusion: desativa Mirror se Run ativar
    if (state.runActive && state.mirrorActive) {
      state.mirrorActive = false;
      updateMirrorButton();
    }

    updateRunButton();

    if (state.runActive) {
      send({ type: "enable_pid" });
      if (
        state.robot &&
        Array.isArray(state.measured) &&
        state.measured.length === state.q.length
      ) {
        for (let i = 0; i < state.q.length; i += 1) {
          const jointDeg = realMotorToJointDeg(i, state.measured[i]);
          state.q[i] = degreesToRadians(jointDeg);
        }
        renderJoints();
        motion.pushStateToMoveIt();
      } else {
        pushToRealRobot();
      }
      motion.setMoveItStatus("ok", "RUN active");
    } else {
      if (state.playing) {
        state.playing = false;
        motion.stopTrajectoryReal();
        robotScene.ghostRoot.visible = false;
      }
      send({ type: "stop" });
      motion.setMoveItStatus("idle", "RUN disabled");
    }
  }

  if (btnRun) {
    btnRun.addEventListener("click", toggleRun);
  }

  // ------------------------------------------------------------
  // Modo Espelho (Mirror): leitura do robô real sem comandos
  // ------------------------------------------------------------

  const btnMirror = document.getElementById("btnMirror");

  function updateMirrorButton() {
    if (!btnMirror) return;
    if (state.mirrorActive) {
      btnMirror.classList.add("active");
      btnMirror.textContent = "■ MIRROR: ON";
      btnMirror.title = "Disable MIRROR";
    } else {
      btnMirror.classList.remove("active");
      btnMirror.textContent = "◫ MIRROR";
      btnMirror.title = "Read robot position";
    }
  }

  function toggleMirror() {
    poseLibrary.cancelPoseExecution();
    state.mirrorActive = !state.mirrorActive;
    if (state.mirrorActive) dynamicTwin.cancel("MIRROR active");

    // Mutual exclusion: desativa Run se Mirror ativar
    if (state.mirrorActive && state.runActive) {
      state.runActive = false;
      state.sendReal = false;
      updateRunButton();
      send({ type: "stop" });
    }

    // Para hold ticker e qualquer trajetória em andamento
    if (state.mirrorActive) {
      if (state.playing) {
        state.playing = false;
        motion.stopTrajectoryReal();
        robotScene.ghostRoot.visible = false;
      }
      motorChart.setMirror();
    }

    // Desabilita Executar, Executar sequência e sliders das juntas
    motion.setExecuteEnabled(!state.mirrorActive && Boolean(state.plan));
    if (poseLibrary.poseRunAll) {
      poseLibrary.poseRunAll.disabled =
        state.mirrorActive ||
        poseLibrary.poses.length < 1 ||
        poseLibrary.sequenceRunning;
    }
    sliders.forEach((s) => {
      s.disabled = state.mirrorActive;
    });
    poseLibrary.renderPoses();

    // Esconde linhas tracejadas do planejado no gráfico
    motorChart.setMirror();

    updateMirrorButton();

    if (state.mirrorActive) {
      // Entra no modo espelho: lê posição atual do robô
      if (
        state.robot &&
        Array.isArray(state.measured) &&
        state.measured.length === state.q.length
      ) {
        for (let i = 0; i < state.q.length; i += 1) {
          const jointDeg = realMotorToJointDeg(i, state.measured[i]);
          state.q[i] = degreesToRadians(jointDeg);
          state.goalQ[i] = state.q[i];
        }
        renderJoints();
        syncSlidersFromState();
        motion.pushStateToMoveIt();
      }
      motion.setMoveItStatus("ok", "MIRROR active");
    } else {
      motion.setMoveItStatus("idle", "MIRROR disabled");
    }
  }

  if (btnMirror) {
    btnMirror.addEventListener("click", toggleMirror);
  }

  return { updateRunButton };
}
