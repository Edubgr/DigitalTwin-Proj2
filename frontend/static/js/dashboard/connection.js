function setMotorChartVisibility(motor, enabled) {
  motorChartEnabled[motor] = enabled;
  send({ type: "set_joint_enabled", motor, enabled });
  drawAllCharts();
}
function updateJointControlState(values) {
  if (!Array.isArray(values) || values.length !== jointMetadata.length) return;
  const changed = values.some(
    (value, index) => motorChartEnabled[index] !== value,
  );
  motorChartEnabled = values.slice();
  document.querySelectorAll(".motor-chart-toggle").forEach((checkbox) => {
    checkbox.checked = values[Number(checkbox.dataset.motor)];
  });
  if (changed) drawAllCharts();
}
function bindMotorChartToggles() {
  document.querySelectorAll(".motor-chart-toggle").forEach((checkbox) => {
    checkbox.addEventListener("change", () => {
      const motor = Number(checkbox.dataset.motor);
      setMotorChartVisibility(motor, checkbox.checked);
    });
  });
}
function connect() {
  const protocol = location.protocol === "https:" ? "wss:" : "ws:";
  socket = new WebSocket(`${protocol}//${location.host}/ws`);
  socket.onopen = function () {
    connected = true;
    document.getElementById("statusDot").classList.add("connected");
    document.getElementById("statusText").textContent = "CONNECTED";
    send({
      type: "get_pid",
      domain: document.getElementById("pidDomain").value,
    });
    send({ type: "get_simulation" });
  };
  socket.onclose = function () {
    window.renderProximity(null);
    connected = false;
    gripperRobotAvailable = false;
    dashboardGripper.cancel("Execution connection lost");
    pidStateReady = false;
    setPidFieldsEnabled(false);
    executionPending = false;
    pendingSimulationSettings = null;
    graphRunning = false;
    syncSimulationButtonState(false);
    document.getElementById("simulationButton").disabled = false;
    document.getElementById("executionMode").disabled = false;
    if (testProfileActive) finishTest(false);
    document.getElementById("statusDot").classList.remove("connected");
    document.getElementById("statusText").textContent = "DISCONNECTED";
    setTimeout(connect, 2000);
  };
  socket.onmessage = function (event) {
    try {
      const data = JSON.parse(event.data);
      if (data.type !== "feedback" && dashboardGripper.handleMessage(data))
        return;
      if (data.type === "welcome") sessionId = data.session_id;
      if (data.type === "simulation_state") {
        if (pendingSimulationSettings?.request_id === data.request_id)
          pendingSimulationSettings = null;
        updateSimulationState(data.simulation);
      }
      if (data.type === "execution_ack") {
        if (Array.isArray(data.targets)) {
          data.targets.forEach((value, index) => {
            if (!Number.isFinite(value)) return;
            document.getElementById(`target${index + 1}`).value =
              value.toFixed(1);
            document.getElementById(`slider${index + 1}`).value = value;
            document.getElementById(`sliderValue${index + 1}`).textContent =
              `${value.toFixed(1)}°`;
          });
        }
        executionPending = false;
        document.getElementById("simulationButton").disabled = false;
        graphStartTime = null;
        clearGraphs();
        updateExecutionState(data.execution);
      }
      if (data.type === "error") dashboardError(data.error, data.command);
      if (data.type === "joint_control_ack")
        updateJointControlState(data.joint_enabled);
      if (data.type === "warning")
        window.renderExecutionWarnings(
          document.getElementById("executionWarnings"),
          [...(lastExecution?.warnings || []), data.warning],
        );
      if (data.type === "feedback") {
        updateFeedback(data);
      }
      if (data.type === "test_status") {
        const statusText =
          data.status === "recording"
            ? "RECORDING"
            : data.status === "ready"
              ? "READY"
              : "IDLE";
        updateTestStatus(statusText, data.running === true);
        if (data.running) pendingTestStart = false;
      }
      if (data.type === "test_data") {
        testData = data.data || [];
        if (pendingTestExport && testData.length > 0) {
          pendingTestExport = false;
          exportTestData();
        }
      }
      if (data.type === "pid_ack") {
        if (data.domain === document.getElementById("pidDomain").value) {
          synchronizePID(data.all);
          updatePidDisplay(data.all);
        }
      }
      if (data.type === "pid_state") {
        if (data.domain === document.getElementById("pidDomain").value) {
          synchronizePID(data.all);
          updatePidDisplay(data.all);
        }
      }
    } catch (error) {
      console.error(error);
    }
  };
}
/* ============================================================
   SEND
   ============================================================ */
function send(data) {
  if (socket && socket.readyState === WebSocket.OPEN) {
    socket.send(JSON.stringify(data));
  }
}
/* ============================================================
   SLIDER
   ============================================================ */
