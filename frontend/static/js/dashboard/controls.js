function sliderChanged(motor, value) {
  let angle = parseFloat(value);
  angle = Math.max(
    jointMetadata[motor].min,
    Math.min(jointMetadata[motor].max, angle),
  );
  /*
   * Atualiza campo numérico
   */
  document.getElementById(`target${motor + 1}`).value = angle.toFixed(1);
  /*
   * Atualiza valor ao lado do slider
   */
  document.getElementById(`sliderValue${motor + 1}`).textContent =
    angle.toFixed(1) + "°";
  /*
   * Envia para Python
   */
  setTarget(motor, angle);
}
/* ============================================================
   CAMPO NUMÉRICO
   ============================================================ */
function angleChanged(motor, value) {
  let angle = parseFloat(value);
  if (isNaN(angle)) {
    angle = 0;
  }
  angle = Math.max(
    jointMetadata[motor].min,
    Math.min(jointMetadata[motor].max, angle),
  );
  /*
   * Atualiza input
   */
  document.getElementById(`target${motor + 1}`).value = angle.toFixed(1);
  /*
   * Atualiza slider
   */
  document.getElementById(`slider${motor + 1}`).value = angle;
  /*
   * Atualiza texto
   */
  document.getElementById(`sliderValue${motor + 1}`).textContent =
    angle.toFixed(1) + "°";
  /*
   * Envia target
   */
  setTarget(motor, angle);
}
/* ============================================================
   TARGET
   ============================================================ */
function setTarget(motor, target) {
  send({
    type: "set_target",
    motor: motor,
    target: parseFloat(target),
  });
}
/* ============================================================
   PID
   ============================================================ */
let pidMotorCache = {};
let pidStateReady = false;

function setPidFieldsEnabled(enabled) {
  for (const id of ["pidMotor", "kp", "ki", "kd", "applyPidButton"]) {
    document.getElementById(id).disabled = !enabled;
  }
}

function synchronizePID(allPids, refreshInputs = true) {
  const entries = Object.entries(allPids || {});
  if (!entries.length) return;
  pidMotorCache = Object.fromEntries(
    entries.map(([key, gains]) => [key.replace("motor_", ""), { ...gains }]),
  );
  const values = Object.values(pidMotorCache);
  pidMotorCache.all = values.every((gains) =>
    ["kp", "ki", "kd"].every((key) => gains[key] === values[0][key]),
  )
    ? { ...values[0] }
    : null;
  pidStateReady = true;
  setPidFieldsEnabled(true);
  if (refreshInputs) onPidMotorChanged();
}
function onPidMotorChanged() {
  const motor = document.getElementById("pidMotor").value;
  const cached = pidMotorCache[motor];
  for (const key of ["kp", "ki", "kd"]) {
    const field = document.getElementById(key);
    field.value = cached ? cached[key] : "";
    field.placeholder = cached ? "" : "mixed";
  }
}
function applyPID() {
  const motor = document.getElementById("pidMotor").value;
  const kp = parseFloat(document.getElementById("kp").value);
  const ki = parseFloat(document.getElementById("ki").value);
  const kd = parseFloat(document.getElementById("kd").value);
  if (![kp, ki, kd].every(Number.isFinite)) {
    alert("Invalid PID values.");
    return;
  }
  send({
    type: "set_pid",
    motor: motor,
    kp: kp,
    ki: ki,
    kd: kd,
    domain: document.getElementById("pidDomain").value,
  });
}
/* ============================================================
   TOGGLE SIMULATION BUTTON
   ============================================================ */
function syncSimulationButtonState(isRunning) {
  const button = document.getElementById("simulationButton");
  if (!button) return;
  if (isRunning) {
    button.textContent = "STOP";
    button.classList.remove("primary");
    button.classList.add("danger");
    return;
  }
  button.textContent = "RUN";
  button.classList.remove("danger");
  button.classList.add("primary");
}
function toggleSimulation() {
  const button = document.getElementById("simulationButton");
  if (!button) return;
  const isRunning = graphRunning;
  if (isRunning) {
    stopRobot();
    return;
  }
  enablePID();
}
/* ============================================================
   ENABLE SIMULATION
   ============================================================ */
function enablePID() {
  if (!connected || executionPending) return;
  executionPending = true;
  document.getElementById("dashboardError").textContent = "";
  document.getElementById("simulationButton").disabled = true;
  document.getElementById("executionMode").disabled = true;
  send({
    type: "start_execution",
    mode: document.getElementById("executionMode").value,
    hold_current: true,
  });
  if (testRecording) {
    updateTestStatus("RECORDING", true);
    return;
  }
  updateTestStatus("IDLE", false);
}
/* ============================================================
   STOP
   ============================================================ */
function stopRobot() {
  gripperRobotAvailable = false;
  dashboardGripper.cancel();
  if (testProfileActive) {
    stopTest();
  }
  /*
   * O gráfico para SOMENTE aqui.
   */
  graphRunning = false;
  executionPending = false;
  /*
   * Para o robô.
   */
  send({
    type: "stop",
  });
  syncSimulationButtonState(false);
  if (testRecording) {
    updateTestStatus("RECORDING", true);
    return;
  }
  updateTestStatus("IDLE", false);
}
/* ============================================================
   START TEST
   ============================================================ */
