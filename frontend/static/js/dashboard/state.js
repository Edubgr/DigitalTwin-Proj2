// Shared state for the dashboard's ordered scripts and inline UI handlers.
let socket = null;
let connected = false;
let graphRunning = false;
const MAX_POINTS = 500;
const GRAPH_TIME_WINDOW = 10;
let motorChartEnabled = [true, true, true];
let timeData = [];
let realTimeData = [];
let lastGraphSampleTime = 0;
let positionData = [[], [], []];
let targetData = [[], [], []];
let errorData = [[], [], []];
let pwmData = [[], [], []];
let graphStartTime = null;
let testData = [];
let testRecording = false;
let pendingTestExport = false;
let activeTestProfile = null;
let activeTestTimer = null;
let activeTestStart = 0;
let testProfileActive = false;
let pendingTestStart = false;
let executionPending = false;
let showSimulated = true;
let jointMetadata = [0, 1, 2].map((index) => ({
  name: `motor_${index}`,
  min: 0,
  max: 180,
  initial: 0,
}));
let simulatedPositionData = [[], [], []];
let simulatedErrorData = [[], [], []];
let simulatedPwmData = [[], [], []];
let dashboardModelId = null;
let lastSimulation = null;
let lastExecution = null;
let pendingSimulationSettings = null;
let simulationSettingsSequence = 0;
let sessionId = null;
let lastHeartbeat = 0;
let gripperRobotAvailable = false;

function setTestActionButtonState(isRunning) {
  const button = document.getElementById("testActionButton");
  if (!button) return;
  button.textContent = isRunning ? "STOP" : "START";
  button.classList.toggle("danger", isRunning);
  button.classList.toggle("primary", !isRunning);
}

function updateTestStatus(statusText, recording) {
  testRecording = recording;
  const label = document.getElementById("testStatus");
  if (label) label.textContent = statusText;
}
