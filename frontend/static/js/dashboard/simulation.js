// UI composition follows model metadata instead of assuming three URDF joints.
function motorColor(index) {
  return ["#f39c4a", "#45d6c0", "#e5c454", "#7aa7ff", "#e28bd2"][index % 5];
}

function buildMotorCards(joints) {
  const targets = document.getElementById("targetGrid");
  const motors = document.getElementById("motorGrid");
  targets.replaceChildren();
  motors.replaceChildren();
  const pidSelect = document.getElementById("pidMotor");
  const previousPidSelection = pidSelect.value;
  const testSelect = document.getElementById("testMotorSelect");
  pidSelect.replaceChildren(new Option("ALL", "all"));
  testSelect.replaceChildren();
  joints.forEach((joint, index) => {
    const number = index + 1;
    const target = document.createElement("div");
    target.className = "target-box";
    target.innerHTML = `<div class="target-header"><span class="target-name"></span><span id="sliderValue${number}" class="target-value">0.0°</span></div>
      <div class="slider-container"><input id="slider${number}" type="range" step="0.1" /></div>
      <div class="slider-scale"><span>${joint.min}°</span><span>${joint.max}°</span></div>
      <div class="angle-input"><label for="target${number}">ANGLE [DEG]</label><input id="target${number}" type="number" step="0.1" /></div>
      <div class="chart-toggle"><label><input type="checkbox" class="motor-chart-toggle" data-motor="${index}" checked /> CONTROL / CHART</label></div>`;
    target.querySelector(".target-name").textContent = joint.name;
    target.querySelector(".target-header").style.color = motorColor(index);
    const slider = target.querySelector('input[type="range"]');
    const input = target.querySelector('input[type="number"]');
    for (const element of [slider, input]) {
      element.min = joint.min;
      element.max = joint.max;
      element.value = Math.max(joint.min, Math.min(joint.max, 0));
    }
    slider.addEventListener("input", () => sliderChanged(index, slider.value));
    input.addEventListener("change", () => angleChanged(index, input.value));
    target
      .querySelector(".motor-chart-toggle")
      .addEventListener("change", (event) =>
        setMotorChartVisibility(index, event.target.checked),
      );
    targets.append(target);
    const motor = document.createElement("div");
    motor.className = "motor-card";
    motor.style.borderTop = `2px solid ${motorColor(index)}`;
    const name = document.createElement("div");
    name.className = "motor-name";
    name.style.color = motorColor(index);
    name.textContent = joint.name;
    motor.append(name);
    const gains = document.createElement("div");
    gains.className = "pid-row";
    gains.innerHTML = ["kp", "ki", "kd"]
      .map(
        (key) =>
          `<span class="pid-item"><span class="pid-label">${key.toUpperCase()}</span><span id="pid${key}${number}" class="pid-val">--</span></span>`,
      )
      .join("");
    motor.append(gains);
    for (const [prefix, label] of [
      ["pos", "REAL"],
      ["simpos", "SIMULATED"],
      ["tar", "TARGET"],
      ["err", "REAL ERROR"],
      ["simerr", "SIM. ERROR"],
      ["pwm", "PWM REAL"],
      ["simpwm", "PWM SIM."],
    ]) {
      const row = document.createElement("div");
      row.className = "value-row";
      row.innerHTML = `<span class="value-label">${label}</span><span id="${prefix}${number}" class="value">--</span>`;
      motor.append(row);
    }
    motors.append(motor);
    pidSelect.add(new Option(joint.name, String(index)));
    testSelect.add(new Option(joint.name, String(index)));
  });
  motorChartEnabled = joints.map(() => true);
  if (
    [...pidSelect.options].some(
      (option) => option.value === previousPidSelection,
    )
  )
    pidSelect.value = previousPidSelection;
  if (pidStateReady) onPidMotorChanged();
  for (const option of document.getElementById("executionMode").options) {
    option.disabled = option.value !== "simulation" && joints.length !== 3;
  }
  clearGraphs();
}

function updateSimulationState(simulation) {
  lastSimulation = simulation;
  if (!simulation) return;
  if (simulation.model && simulation.model.fingerprint !== dashboardModelId) {
    dashboardModelId = simulation.model.fingerprint;
    jointMetadata = simulation.model.joints;
    buildMotorCards(jointMetadata);
  }
  document.getElementById("gravityEnabled").checked =
    pendingSimulationSettings?.gravity_enabled ?? simulation.gravity_enabled;
  document.getElementById("gravityCompensation").checked =
    pendingSimulationSettings?.compensation_enabled ??
    simulation.compensation_enabled;
  document.getElementById("simulationController").value =
    simulation.controller_mode || "ideal";
  document.getElementById("simulationModel").textContent = simulation.model
    ? simulation.model.name
    : "";
  document.getElementById("simulationStatus").textContent =
    `${simulation.running ? "RUNNING" : "PAUSED"} · ${simulation.time.toFixed(2)} s`;
  for (const id of [
    "gravityEnabled",
    "gravityCompensation",
    "resetSimulation",
  ]) {
    document.getElementById(id).disabled =
      !simulation.available ||
      (id === "gravityCompensation" &&
        simulation.controller_mode === "hardware_replica") ||
      (id !== "resetSimulation" && pendingSimulationSettings !== null);
  }
}

function updateExecutionState(execution) {
  if (!execution) return;
  lastExecution = execution;
  if (!executionPending) {
    graphRunning = execution.running;
    syncSimulationButtonState(execution.running);
  }
  document.getElementById("executionMode").disabled =
    execution.running || executionPending;
  if (execution.running)
    document.getElementById("executionMode").value = execution.mode;
  if (testProfileActive && !pendingTestStart && !execution.test_running)
    finishTest();
}

function dashboardError(message, command) {
  document.getElementById("dashboardError").textContent = command
    ? `${command}: ${message}`
    : message;
  if (command === "start_execution") {
    executionPending = false;
    document.getElementById("simulationButton").disabled = false;
    updateExecutionState(lastExecution);
  }
  if (command === "start_experiment") finishTest(false);
  if (command === "configure_simulation") {
    pendingSimulationSettings = null;
    updateSimulationState(lastSimulation);
  }
}

function initializeSimulationUI() {
  buildMotorCards(jointMetadata);
  document.getElementById("pidDomain").addEventListener("change", () => {
    pidStateReady = false;
    setPidFieldsEnabled(false);
    send({
      type: "get_pid",
      domain: document.getElementById("pidDomain").value,
    });
  });
  document
    .getElementById("simulationController")
    .addEventListener("change", () => {
      send({
        type: "configure_simulation",
        controller_mode: document.getElementById("simulationController").value,
      });
      document.getElementById("pidDomain").value =
        document.getElementById("simulationController").value ===
        "hardware_replica"
          ? "physical"
          : "simulation";
      document.getElementById("pidDomain").dispatchEvent(new Event("change"));
    });
  try {
    showSimulated = localStorage.getItem("twin.showSimulation") !== "false";
  } catch {
    /* Session only. */
  }
  document.getElementById("showSimulation").checked = showSimulated;
  document
    .getElementById("showSimulation")
    .addEventListener("change", (event) => {
      showSimulated = event.target.checked;
      try {
        localStorage.setItem("twin.showSimulation", String(showSimulated));
      } catch {
        /* Session only. */
      }
      drawAllCharts();
    });
  for (const id of ["gravityEnabled", "gravityCompensation"]) {
    document.getElementById(id).addEventListener("change", () => {
      pendingSimulationSettings = {
        type: "configure_simulation",
        request_id: String(++simulationSettingsSequence),
        gravity_enabled: document.getElementById("gravityEnabled").checked,
        compensation_enabled: document.getElementById("gravityCompensation")
          .checked,
      };
      send(pendingSimulationSettings);
      updateSimulationState(lastSimulation);
    });
  }
  document.getElementById("resetSimulation").addEventListener("click", () => {
    document.getElementById("dashboardError").textContent = "";
    send({
      type: "reset_simulation",
      source: document.getElementById("simulationResetSource").value,
    });
  });
}
