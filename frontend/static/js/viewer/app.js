import { bindTcpDrag } from "./tcp-drag.js?v=fast-release-2";
import { createRobotModes } from "./robot-modes.js?v=gripper-state-2";
import { createJointControls } from "./joint-controls.js?v=slider-release-1";
import { createRobotScene } from "./robot-scene.js?v=final-belt-1";
import { createMotion } from "./motion.js?v=slider-release-1";
import { createWorkspace } from "./workspace.js";
import { createPoseLibrary } from "./poses.js?v=gripper-state-2";
import { createMotorChart } from "./chart.js";
import { createDynamicTwin } from "./dynamic-twin.js?v=clean-ui-1";
import { loadViewerModel, toMotorDegrees, toJointDegrees } from "./model.js";
import { createPhysicalPlayback } from "./physical-playback.js?v=clean-ui-1";
import * as THREE from "three";

// ------------------------------------------------------------
// UI state uses independent drive radians. The renderer maps them to serial
// URDF rotations through the model's coordinate matrix (including the belt).
//
// Esta é a fonte da verdade: o MoveIt planeja nestes valores e
// o three.js desenha a partir deles. Os graus 0..180 que o
// ESP32 espera são outra coisa e dependem de calibração — ver
// jointToRealMotorDeg().
// ------------------------------------------------------------

// Limites do URDF: o que o hardware permite. São o teto — os
// limites operacionais editáveis na interface são sempre um
// subconjunto destes.
const viewerModel = await loadViewerModel();
const JOINT_LIMITS = viewerModel.joints.map((joint) =>
  [
    (joint.direction * (joint.min - joint.zero_degrees) * Math.PI) / 180,
    (joint.direction * (joint.max - joint.zero_degrees) * Math.PI) / 180,
  ].sort((a, b) => a - b),
);

// A janela operacional pode ficar em qualquer lugar do círculo,
// mas não pode ser mais larga que isto.
const MAX_SPAN = (270 * Math.PI) / 180;

// Default operating limits follow the calibrated servo ranges in the model.
const DEFAULT_LIMITS = JOINT_LIMITS.map((pair) => pair.slice());
const initialQ = viewerModel.joints.map(
  (joint) =>
    (joint.direction * (joint.initial - joint.zero_degrees) * Math.PI) / 180,
);

const state = {
  socket: null,
  connected: false,
  q: initialQ.slice(),
  robot: false,
  measured: [0, 0, 0],
  errors: [0, 0, 0],
  pwm: [0, 0, 0],
  gripperClosed: false,
  planning: false,
  playing: false,
  sendReal: false,
  runActive: false,
  mirrorActive: false,
  plan: null,
  goal: null,
  goalQ: initialQ.slice(),
  goalSeed: null,
  commandedQ: null,
  showWorkspace: false,
  showTrail: false,
  velocityScale: 0.5,

  // 'posicao' = sliders comandam o alvo
  // 'limites' = sliders editam a faixa de cada junta
  mode: "position",

  // Limites operacionais, sempre dentro dos do URDF.
  limits: DEFAULT_LIMITS.map((pair) => pair.slice()),

  // Gráfico de posições
  showChart: false,
  dynamicEnabled: true,
  dynamicAvailable: false,
  showDynamicGhost: true,
  showDynamicChart: true,
  simulationValid: false,
  simulationQ: null,
  dynamicReferenceQ: null,
  measuredQ: null,
  feedbackTimestamp: null,
  modelId: viewerModel.fingerprint,
  kinematicHash: viewerModel.kinematic_hash,
  sessionId: null,
};
let directStartPending = false;

const sliders = viewerModel.joints.map((joint, index) =>
  document.getElementById(`slider${index}`),
);

const statusDot = document.getElementById("statusDot");
const statusText = document.getElementById("statusText");
const pwmMetric = document.getElementById("pwmMetric");
const canvas = document.getElementById("canvas3d");

const targetLabelIds = viewerModel.joints.map((joint, i) => `targetLabel${i}`);
const measuredValueIds = viewerModel.joints.map(
  (joint, i) => `measuredValue${i}`,
);
const errorValueIds = viewerModel.joints.map((joint, i) => `errorValue${i}`);

const chartWrap = document.getElementById("chartWrap");
const chartCanvas = document.getElementById("motorChart");
const chartToggle = document.getElementById("chartToggle");

const robotScene = createRobotScene({
  state,
  canvas,
  sliders,
  targetLabelIds,
  model: viewerModel,
});
const {
  degreesToRadians,
  clamp,
  round,
  buildArm,
  buildFkProbe,
  tool0At,
  renderJoints,
  clampJoint,
  radToDeg,
  displayAngle,
  syncSlidersFromGoal,
  syncSlidersFromState,
  ensureGhost,
  armRoot,
} = robotScene;
const workspace = createWorkspace({
  state,
  tool0At,
  radToDeg,
  clamp,
  armRoot,
  camera: robotScene.camera,
  controls: robotScene.controls,
});
const dynamicTwin = createDynamicTwin({
  state,
  robotScene,
  send,
  onReference: (q) => {
    if (state.runActive || state.mirrorActive) return;
    state.q = q.map((value, index) => displayAngle(index, value));
    syncSlidersFromState();
    motion.pushStateToMoveIt();
  },
  onInterrupted: () => poseLibrary.cancelPoseExecution(),
});
const physicalPlayback = createPhysicalPlayback({
  state,
  send,
  jointNames: robotScene.jointNames,
  onReference: (q) => {
    motion.renderGhost(q);
    state.dynamicReferenceQ = q;
  },
});
if (!viewerModel.urdf.workspace_supported)
  workspace.refreshWorkspace = () => {};
// ------------------------------------------------------------
// Linha de trajetória do end-effector
// ------------------------------------------------------------

let trailLine = null;

function setTrail(points) {
  if (trailLine) {
    armRoot.remove(trailLine);
    trailLine.geometry.dispose();
    trailLine.material.dispose();
    trailLine = null;
  }

  if (!points || points.length < 2) {
    return;
  }

  const positions = new Float32Array(points.length * 3);
  const probe = new THREE.Vector3();

  points.forEach((point, index) => {
    tool0At(point.q, probe);
    positions[index * 3] = probe.x;
    positions[index * 3 + 1] = probe.y;
    positions[index * 3 + 2] = probe.z;
  });

  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute("position", new THREE.BufferAttribute(positions, 3));

  trailLine = new THREE.Line(
    geometry,
    new THREE.LineBasicMaterial({
      color: 0xf5b66d,
      transparent: true,
      opacity: 0.95,
    }),
  );
  trailLine.renderOrder = 3;
  trailLine.visible = state.showTrail;
  armRoot.add(trailLine);
}

function hideGhostTarget() {
  if (robotScene.ghostTarget) {
    robotScene.ghostTarget.visible = false;
  }
}

function setGhostFromWorld(worldPoint) {
  ensureGhost();
  armRoot.updateMatrixWorld(true);

  // Preso ao volume alcançável: arrastar para fora daria um
  // alvo sem solução de IK, e o braço acabaria numa pose que
  // não é a que foi apontada.
  const local = workspace.clampToWorkspace(
    armRoot.worldToLocal(worldPoint.clone()),
  );

  robotScene.ghostTarget.position.copy(local);
  robotScene.ghostTarget.visible = true;
  return local;
}

// ------------------------------------------------------------
// Conversão Junta 3D -> Motor Real (0..180°)
//
// Os motores giram 180°. Se os limites da junta forem menores
// (ex: 160°), a faixa física é centralizada com margem igual
// nos dois extremos: margem = (180 - spanDeg) / 2.
// Assim, para spanDeg = 160°:
//   q = low  (0° da junta)   -> motor = 10°
//   q = high (160° da junta) -> motor = 170°
// ------------------------------------------------------------

function jointToRealMotorDeg(index, radians) {
  return toMotorDegrees(viewerModel.joints[index], radians);
}

function realMotorToJointDeg(index, motorDeg) {
  return toJointDegrees(viewerModel.joints[index], motorDeg);
}

function pushToRealRobot() {
  if (!state.runActive && !state.sendReal) {
    return;
  }

  const targets = state.q.map((value, index) =>
    jointToRealMotorDeg(index, value),
  );

  send({ type: "set_targets", targets, scope: "real" });
}

// ------------------------------------------------------------
// MoveIt
// ------------------------------------------------------------

const motion = createMotion({
  state,
  robotScene,
  setTrail,
  round,
  displayAngle,
  hideGhostTarget,
  ensureGhost,
  tool0At,
  send,
  jointToRealMotorDeg,
  renderJoints,
  syncSlidersFromState,
  syncSlidersFromGoal,
  pushToRealRobot,
  renderPoses: () => poseLibrary.renderPoses(),
  getExecutionEpoch: () => poseLibrary.executionEpoch,
  startChartTrajectory: (points) => motorChart.startTrajectory(points),
  dynamicTwin,
  physicalPlayback,
});
function updateConnection(connected) {
  state.connected = connected;
  statusDot.classList.toggle("connected", connected);
  statusText.textContent = connected ? "CONNECTED" : "DISCONNECTED";
}

function updateTelemetry() {
  for (let i = 0; i < state.q.length; i += 1) {
    if (state.robot) {
      const motorDeg = state.measured[i];
      const jointDeg = realMotorToJointDeg(i, motorDeg);
      const targetJointDeg = radToDeg(displayAngle(i, state.q[i]));
      const err = targetJointDeg - jointDeg;

      document.getElementById(measuredValueIds[i]).textContent =
        `${round(jointDeg)}°`;
      document.getElementById(errorValueIds[i]).textContent = `${round(err)}°`;
    } else {
      document.getElementById(measuredValueIds[i]).textContent = "--";
      document.getElementById(errorValueIds[i]).textContent = "--";
    }
  }

  pwmMetric.textContent =
    state.robot && Array.isArray(state.pwm)
      ? state.pwm.map((value) => value ?? "--").join(" / ")
      : "--";
  state.measuredQ = state.robot
    ? state.measured.map((value, index) =>
        degreesToRadians(realMotorToJointDeg(index, value)),
      )
    : null;

  motorChart.updateChart();
}

function send(payload) {
  if (state.socket && state.socket.readyState === WebSocket.OPEN) {
    state.socket.send(JSON.stringify(payload));
  }
}

// O slider define o ALVO, não a pose atual — mesmo modelo do
// RViz. O fantasma mostra o alvo; o braço real só se mexe no
// Executar.
function connect() {
  let lastHeartbeat = 0;
  const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  state.socket = new WebSocket(`${protocol}//${window.location.host}/ws`);

  state.socket.onopen = () => {
    updateConnection(true);
    send({ type: "get_simulation" });
    if (state.runActive) {
      send({ type: "enable_pid" });
      pushToRealRobot();
    }
  };

  state.socket.onclose = () => {
    window.renderProximity(null);
    directStartPending = false;
    poseLibrary.cancelPoseExecution();
    state.runActive = false;
    state.sendReal = false;
    state.robot = false;
    robotModes.updateRunButton();
    updateConnection(false);
    dynamicTwin.disconnected();
    physicalPlayback.disconnect();
    window.setTimeout(connect, 1500);
  };

  state.socket.onmessage = (event) => {
    let message;

    try {
      message = JSON.parse(event.data);
    } catch {
      return;
    }
    // Update pause state before playback/sequence handlers process this frame.
    if (message.execution)
      state.proximityPaused = Boolean(message.execution.proximity_paused);
    dynamicTwin.handleMessage(message);
    physicalPlayback.handleMessage(message);
    if (message.type !== "feedback" && gripper.handleMessage(message)) return;
    if (message.type === "welcome") state.sessionId = message.session_id;
    if (message.type === "execution_ack") {
      directStartPending = Boolean(
        message.execution.running &&
          !message.execution.real_running &&
          !state.simulationRunning,
      );
      state.runActive = Boolean(
        message.execution.real_running &&
          message.execution.owner_id === state.sessionId,
      );
      state.sendReal = state.runActive;
      robotModes.updateRunButton();
    }
    if (
      message.type === "error" &&
      ["set_target", "set_targets", "start_execution"].includes(
        message.command,
      ) &&
      !state.planJointMotion
    ) {
      directStartPending = false;
      document.getElementById("mvError").textContent = message.error;
    }
    if (message.type === "error" && message.command === "enable_pid") {
      state.runActive = false;
      state.sendReal = false;
      robotModes.updateRunButton();
      document.getElementById("mvError").textContent = message.error;
    }

    if (message.type === "warning") {
      window.renderExecutionWarnings(
        document.getElementById("executionWarnings"),
        [message.warning],
      );
      return;
    }
    if (message.type === "feedback") {
      state.proximityPaused = Boolean(message.execution?.proximity_paused);
      window.renderProximity(message.telemetry?.proximity, message.execution);
      if (message.simulation?.running) directStartPending = false;
      window.renderExecutionWarnings(
        document.getElementById("executionWarnings"),
        [...(message.execution?.warnings || [])],
        message.simulation,
        message.execution,
      );
      const wasObserver = state.isObserver;
      state.isObserver = Boolean(
        message.execution?.owner_id &&
          message.execution.owner_id !== state.sessionId,
      );
      if (wasObserver !== state.isObserver) poseLibrary.renderPoses();
      if (
        message.execution?.owner_id === state.sessionId &&
        performance.now() - lastHeartbeat > 500
      ) {
        lastHeartbeat = performance.now();
        send({ type: "heartbeat" });
      }
      state.feedbackTimestamp = message.timestamp;
      state.realJointPosition = message.joint_position;
      state.realAcquiredAt =
        message.telemetry?.measurement_at ?? message.telemetry?.acquired_at;
      dynamicTwin.update(message.simulation);
      if (state.runActive && !message.execution?.real_running) {
        state.runActive = false;
        state.sendReal = false;
        poseLibrary.cancelPoseExecution();
        robotModes.updateRunButton();
      }
      state.robot = Boolean(message.robot);
      document.getElementById("btnRun").disabled =
        !state.runActive &&
        (!message.hardware_ready ||
          Boolean(
            message.execution?.owner_id &&
              message.execution.owner_id !== state.sessionId,
          ));
      if (document.getElementById("btnRun").disabled)
        document.getElementById("btnRun").title =
          message.telemetry?.error || "Robot unavailable";
      if (state.runActive && !state.robot) {
        poseLibrary.cancelPoseExecution();
        state.runActive = false;
        state.sendReal = false;
        state.playing = false;
        motion.stopTrajectoryReal();
        motion.stopPreview();
        send({ type: "stop" });
        robotModes.updateRunButton();
      }
      gripper.handleMessage(message);

      if (Array.isArray(message.position)) {
        state.measured = message.position.map((value) =>
          Number.parseFloat(value),
        );

        // Opção 2: O modelo 3D sólido espelha a leitura real dos potenciômetros em tempo real
        if (state.runActive && state.robot) {
          for (let i = 0; i < state.q.length; i += 1) {
            const jointDeg = realMotorToJointDeg(i, state.measured[i]);
            state.q[i] = degreesToRadians(jointDeg);
          }
          renderJoints();
          motion.pushStateToMoveIt();
        }

        // Modo Mirror: espelha leitura real para 3D, sliders e gráfico
        if (state.mirrorActive && state.robot) {
          for (let i = 0; i < state.q.length; i += 1) {
            const jointDeg = realMotorToJointDeg(i, state.measured[i]);
            state.q[i] = degreesToRadians(jointDeg);
          }
          renderJoints();
          syncSlidersFromState();
        }
      }

      if (Array.isArray(message.error)) {
        state.errors = message.error.map((value) => Number.parseFloat(value));
      }

      if (Array.isArray(message.pwm)) {
        state.pwm = message.pwm;
      }

      updateTelemetry();
    }
  };
}

function resizeRenderer() {
  const rect = canvas.getBoundingClientRect();
  robotScene.camera.aspect = rect.width / rect.height;
  robotScene.camera.updateProjectionMatrix();
  robotScene.renderer.setSize(rect.width, rect.height, false);
}

function animate() {
  requestAnimationFrame(animate);
  dynamicTwin.animate(performance.now());
  robotScene.controls.update();
  robotScene.renderer.render(robotScene.scene, robotScene.camera);
}

// ============================================================
// GRÁFICO DE POSIÇÕES DOS MOTORES
//
// Janela deslizante de 10 s, idêntica ao dashboard.
// Dados em {x, y} com eixo X linear fixo.
// ============================================================

const motorChart = createMotorChart({
  state,
  chartCanvas,
  radToDeg,
  sampleTrajectory: motion.sampleTrajectory,
  jointNames: robotScene.jointNames,
});
// ------------------------------------------------------------
// Botões do MoveIt
// ------------------------------------------------------------

document.getElementById("mvExecute").addEventListener("click", () => {
  motion.executePlan();
});

document.getElementById("mvHome").addEventListener("click", () => {
  // Preso a janela: se o zero de alguma junta ficou fora dos
  // limites, o plano violaria a restricao de caminho.
  state.goalQ = [0, 0, 0].map((value, i) => clampJoint(i, value));
  syncSlidersFromGoal();

  state.goal = { type: "joint", q: state.goalQ.slice() };
  hideGhostTarget();
  motion.requestPlan(state.goal);
});

// ------------------------------------------------------------
// Modo posição / limites
// ------------------------------------------------------------

// ------------------------------------------------------------
// Botões de visualização
// ------------------------------------------------------------

document.getElementById("mvWorkspace").addEventListener("click", (event) => {
  state.showWorkspace = !state.showWorkspace;
  event.currentTarget.classList.toggle("active", state.showWorkspace);

  // O modelo ja existe desde a inicializacao; aqui so
  // desenha.
  if (state.showWorkspace && !workspace.workspaceBuilt) {
    workspace.buildWorkspace();
  }

  workspace.workspaceGroup.visible = state.showWorkspace;
});

document.getElementById("mvTrail").addEventListener("click", (event) => {
  state.showTrail = !state.showTrail;
  event.currentTarget.classList.toggle("active", state.showTrail);

  if (trailLine) {
    trailLine.visible = state.showTrail;
  }
});

// ------------------------------------------------------------
// Biblioteca de poses
//
// Guarda configurações de junta, não posições do TCP: uma
// posição pode ter mais de uma solução, e a que interessa é a
// que o braço estava de fato assumindo.
// ------------------------------------------------------------

const gripper = window.createGripperControl({
  button: document.getElementById("gripperToggle"),
  status: document.getElementById("gripperStatus"),
  send,
  getContext: () => ({
    connected: state.connected,
    runActive: state.runActive,
    robot: state.robot,
    observer: state.isObserver,
    mirror: state.mirrorActive,
    busy:
      state.playing ||
      state.planning ||
      state.sequenceRunning ||
      state.poseActionRunning,
  }),
  onState: (closed) => {
    if (state.runActive || state.mirrorActive) {
      state.gripperClosed = closed;
      poseLibrary.updateGripperAction();
    }
  },
  onPending: (pending) => {
    if (pending) motion.mvError.textContent = "";
    state.gripperPending = pending;
    poseLibrary.renderPoses();
  },
  onError: (message) => {
    motion.mvError.textContent = message;
  },
});
const poseLibrary = createPoseLibrary({
  stopMotion: () => {
    motion.stopPreview();
    motion.stopTrajectoryReal();
  },
  state,
  gripper,
  round,
  radToDeg,
  previewPose: motion.previewPose,
  syncSlidersFromGoal,
  hideGhostTarget,
  runGoal: motion.runGoal,
  setMoveItStatus: motion.setMoveItStatus,
  mvError: motion.mvError,
});
// Toggle do gráfico
chartToggle.addEventListener("click", () => {
  state.showChart = !state.showChart;
  chartWrap.classList.toggle("visible", state.showChart);
  document
    .querySelector(".viewer")
    .classList.toggle("has-chart", state.showChart);
  chartToggle.classList.toggle("active", state.showChart);
  if (!state.showChart) motorChart.reset();
  // Espera o browser reflowar antes de criar/grafico
  requestAnimationFrame(() => {
    resizeRenderer();
    if (state.showChart) {
      motorChart.initChart();
    }
  });
});

window.addEventListener("resize", () => {
  resizeRenderer();
  if (state.showChart) {
    motorChart.resizeChart();
  }
});

bindTcpDrag({
  state,
  canvas,
  robotScene,
  setGhostFromWorld,
  syncSlidersFromGoal,
  motion,
});
const robotModes = createRobotModes({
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
});
const jointControls = createJointControls({
  state,
  robotScene,
  poseLibrary,
  motion,
  workspace,
  sliders,
  clampJoint,
  clamp,
  round,
  radToDeg,
  renderJoints,
  syncSlidersFromState,
  hideGhostTarget,
  targetLabelIds,
  resizeRenderer,
  JOINT_LIMITS,
  DEFAULT_LIMITS,
  MAX_SPAN,
  onDirectJoint: (index, radians) => {
    motion.stopPreview();
    hideGhostTarget();
    if (!state.connected) {
      document.getElementById("mvError").textContent = "Not connected.";
      return;
    }
    document.getElementById("mvError").textContent = "";
    const target = jointToRealMotorDeg(index, radians);
    if (state.runActive) {
      send({ type: "set_target", motor: index, target, scope: "real" });
    } else if (state.dynamicEnabled && state.dynamicAvailable) {
      if (!state.simulationRunning && !directStartPending) {
        const q = (state.simulationQ || state.q).slice();
        q[index] = radians;
        send({
          type: "set_targets",
          targets: q.map((value, joint) => jointToRealMotorDeg(joint, value)),
        });
        directStartPending = true;
        send({ type: "start_execution", mode: "simulation" });
      } else {
        send({ type: "set_target", motor: index, target });
      }
      state.q[index] = radians;
      renderJoints();
    } else {
      state.q[index] = radians;
      renderJoints();
    }
    motion.setMoveItStatus("idle", "direct control");
  },
});
buildFkProbe();
buildArm();
ensureGhost();
jointControls.setMode("position");
jointControls.applyLimits(false);
if (viewerModel.urdf.workspace_supported) workspace.computeWorkspaceModel();
else document.getElementById("mvWorkspace").disabled = true;
poseLibrary.loadPoses();
poseLibrary.renderPoses();
renderJoints();
syncSlidersFromState();
updateTelemetry();
updateConnection(false);
connect();
motion.checkMoveIt();
motion.pushStateToMoveIt();
window.setInterval(motion.checkMoveIt, 5000);
resizeRenderer();
animate();

window.addEventListener("resize", resizeRenderer);
