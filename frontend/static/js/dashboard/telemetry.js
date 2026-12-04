function updateFeedback(data) {
  window.renderProximity(data.telemetry?.proximity, data.execution);
  window.renderExecutionWarnings(
    document.getElementById("executionWarnings"),
    data.execution?.warnings,
    data.simulation,
    data.execution,
  );
  if (
    data.execution?.owner_id === sessionId &&
    performance.now() - lastHeartbeat > 500
  ) {
    lastHeartbeat = performance.now();
    send({ type: "heartbeat" });
  }
  updateSimulationState(data.simulation);
  updateExecutionState(data.execution);
  updateJointControlState(data.joint_enabled);
  gripperRobotAvailable = Boolean(data.robot);
  dashboardGripper.handleMessage(data);
  const simulated = data.simulation;
  const validSimulation =
    simulated?.available && simulated.running && !simulated.error_message;
  const positions = data.position || [];
  const targets = data.target || [];
  const errors = data.error || [];
  const pwm = data.pwm || [];
  const display = (id, value, valid, degrees = true) => {
    const element = document.getElementById(id);
    if (element)
      element.textContent =
        valid && Number.isFinite(value)
          ? degrees
            ? `${value.toFixed(2)}°`
            : value.toFixed(1)
          : "--";
  };
  jointMetadata.forEach((joint, index) => {
    const number = index + 1;
    display(`pos${number}`, positions[index], data.robot);
    display(`tar${number}`, targets[index], true);
    display(`err${number}`, errors[index], data.robot);
    display(`pwm${number}`, pwm[index], data.robot, false);
    display(
      `simpos${number}`,
      simulated?.position[index],
      simulated?.available,
    );
    display(
      `simerr${number}`,
      targets[index] - simulated?.position[index],
      simulated?.available,
    );
    display(
      `simpwm${number}`,
      simulated?.pwm[index],
      simulated?.available,
      false,
    );
    const input = document.getElementById(`target${number}`);
    const slider = document.getElementById(`slider${number}`);
    if (Number.isFinite(targets[index])) {
      if (document.activeElement !== input)
        input.value = targets[index].toFixed(1);
      if (document.activeElement !== slider) slider.value = targets[index];
      document.getElementById(`sliderValue${number}`).textContent =
        `${targets[index].toFixed(1)}°`;
    }
  });
  const gains =
    document.getElementById("pidDomain").value === "physical"
      ? data.physical_pid
      : data.pid;
  if (gains) {
    synchronizePID(gains, !pidStateReady);
    updatePidDisplay(gains);
  }
  const observer = Boolean(
    data.execution?.owner_id && data.execution.owner_id !== sessionId,
  );
  document.querySelectorAll(".motor-chart-toggle").forEach((checkbox) => {
    checkbox.disabled = observer;
  });
  const disabled = {
    simulationButton: executionPending,
    resetSimulation: !data.simulation?.available,
    testActionButton: false,
    applyPidButton: !pidStateReady,
    gravityEnabled:
      !data.simulation?.available || pendingSimulationSettings !== null,
    gravityCompensation:
      !data.simulation?.available ||
      pendingSimulationSettings !== null ||
      data.simulation?.controller_mode === "hardware_replica",
    simulationController: !data.simulation?.available,
  };
  for (const [id, value] of Object.entries(disabled))
    document.getElementById(id).disabled = observer || value;
  document
    .querySelectorAll(
      '#targetGrid input[type="range"], #targetGrid input[type="number"]',
    )
    .forEach((input) => {
      input.disabled = observer || testProfileActive || executionPending;
    });
  if (!graphRunning || !Number.isFinite(data.timestamp)) return;
  if (graphStartTime === null) graphStartTime = data.timestamp;
  const now = data.timestamp - graphStartTime;
  if (timeData.length && now - lastGraphSampleTime < 0.04) return;
  lastGraphSampleTime = now;
  timeData.push(now);
  realTimeData.push(
    data.robot && Number.isFinite(data.telemetry?.acquired_at)
      ? (data.telemetry.measurement_at ?? data.telemetry.acquired_at) -
          graphStartTime
      : now,
  );
  jointMetadata.forEach((joint, index) => {
    positionData[index].push(data.robot ? positions[index] : null);
    targetData[index].push(targets[index]);
    errorData[index].push(data.robot ? errors[index] : null);
    pwmData[index].push(data.robot ? pwm[index] : null);
    simulatedPositionData[index].push(
      validSimulation ? simulated.position[index] : null,
    );
    simulatedErrorData[index].push(
      validSimulation ? targets[index] - simulated.position[index] : null,
    );
    simulatedPwmData[index].push(validSimulation ? simulated.pwm[index] : null);
  });
  if (timeData.length > MAX_POINTS) {
    timeData.shift();
    realTimeData.shift();
    for (const series of [
      positionData,
      targetData,
      errorData,
      pwmData,
      simulatedPositionData,
      simulatedErrorData,
      simulatedPwmData,
    ]) {
      series.forEach((values) => values.shift());
    }
  }
  drawAllCharts();
}

function clearGraphs() {
  timeData = [];
  realTimeData = [];
  lastGraphSampleTime = 0;
  positionData = jointMetadata.map(() => []);
  targetData = jointMetadata.map(() => []);
  errorData = jointMetadata.map(() => []);
  pwmData = jointMetadata.map(() => []);
  simulatedPositionData = jointMetadata.map(() => []);
  simulatedErrorData = jointMetadata.map(() => []);
  simulatedPwmData = jointMetadata.map(() => []);
  drawAllCharts();
}

function updatePidDisplay(allPids) {
  jointMetadata.forEach((joint, index) => {
    const gains = allPids[`motor_${index}`];
    if (!gains) return;
    for (const key of ["kp", "ki", "kd"]) {
      document.getElementById(`pid${key}${index + 1}`).textContent = Number(
        gains[key],
      ).toFixed(2);
    }
  });
}
