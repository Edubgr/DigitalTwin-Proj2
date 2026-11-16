const dashboardGripper = window.createGripperControl({
  button: document.getElementById("gripperToggle"),
  status: document.getElementById("gripperStatus"),
  send,
  getContext: () => ({
    connected,
    runActive: lastExecution?.real_running && !executionPending,
    robot: gripperRobotAvailable,
    observer: Boolean(
      lastExecution?.owner_id && lastExecution.owner_id !== sessionId,
    ),
    busy: testProfileActive,
  }),
  onPending: (pending) => {
    if (pending) document.getElementById("dashboardError").textContent = "";
  },
  onError: (message) => dashboardError(message, "set_gripper"),
});
