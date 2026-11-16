// References are evaluated at 100 Hz by the backend, not by browser timers.
function disableTargetInputs(disabled) {
  document
    .querySelectorAll(
      '#targetGrid input[type="range"], #targetGrid input[type="number"]',
    )
    .forEach((element) => {
      element.disabled = disabled;
    });
  document.getElementById("testMotorSelect").disabled = disabled;
  document.getElementById("testPresetSelect").disabled = disabled;
}

function toggleTestAction() {
  if (testProfileActive) stopTest();
  else startTest();
}

function startTest() {
  if (!graphRunning || !connected || testProfileActive) {
    if (!graphRunning)
      dashboardError("Start execution before running a test profile.");
    return;
  }
  testData = [];
  testProfileActive = true;
  pendingTestStart = true;
  pendingTestExport = false;
  disableTargetInputs(true);
  setTestActionButtonState(true);
  updateTestStatus("STARTING", false);
  send({
    type: "start_experiment",
    profile: document.getElementById("testPresetSelect").value,
    motor: Number(document.getElementById("testMotorSelect").value),
  });
}

function finishTest(fetchData = true) {
  testProfileActive = false;
  pendingTestStart = false;
  disableTargetInputs(false);
  setTestActionButtonState(false);
  updateTestStatus(fetchData ? "READY" : "IDLE", false);
  if (fetchData && connected) send({ type: "get_test_data" });
}

function stopTest() {
  send({ type: "stop_test_profile" });
  send({ type: "stop_test" });
  finishTest();
}
