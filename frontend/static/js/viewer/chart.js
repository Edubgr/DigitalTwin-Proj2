export function createMotorChart({
  state,
  chartCanvas,
  radToDeg,
  sampleTrajectory,
  jointNames,
}) {
  const WINDOW = 10;
  const MOTOR_COLORS = ["#f39c4a", "#45d6c0", "#e5c454"];
  const SIM_COLORS = ["#c084fc", "#e879f9", "#a78bfa"];
  const GROUPS = ["planned", "actual", "simulated", "goal"];
  const LABELS = {
    planned: "reference",
    actual: "real",
    simulated: "simulated",
    goal: "target",
  };
  let chart = null;
  let startTime = null;
  let lastTimestamp = null;
  let trajectory = null;
  let trajectoryStart = null;
  let lastPlanned = null;

  function initChart() {
    if (chart) chart.destroy();
    startTime = null;
    lastTimestamp = null;
    chart = new Chart(chartCanvas.getContext("2d"), {
      type: "line",
      data: {
        datasets: GROUPS.flatMap((kind) =>
          jointNames.map((name, index) => ({
            label: `${name} ${LABELS[kind]}`,
            kind,
            jointIndex: index,
            data: [],
            borderColor:
              kind === "simulated"
                ? SIM_COLORS[index % SIM_COLORS.length]
                : kind === "goal"
                  ? "rgba(255,255,255,0.25)"
                  : MOTOR_COLORS[index % MOTOR_COLORS.length],
            backgroundColor: "transparent",
            borderWidth: kind === "actual" || kind === "simulated" ? 2 : 1,
            borderDash:
              kind === "simulated"
                ? [8, 4]
                : kind === "planned"
                  ? [4, 3]
                  : kind === "goal"
                    ? [2, 3]
                    : [],
            pointRadius: 0,
            fill: false,
            tension: 0,
            spanGaps: false,
            hidden:
              (kind === "planned" && state.mirrorActive) ||
              (kind === "simulated" && !state.showDynamicChart),
          })),
        ),
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: {
            position: "top",
            labels: {
              color: "#cdd5df",
              font: { size: 10, family: "Consolas, monospace" },
              usePointStyle: true,
              padding: 8,
            },
          },
          tooltip: {
            callbacks: {
              title: (items) =>
                items.length ? `${items[0].parsed.x.toFixed(2)} s` : "",
              label: (item) =>
                `${item.dataset.label}: ${item.parsed.y.toFixed(2)}°`,
            },
          },
        },
        scales: {
          x: {
            type: "linear",
            min: 0,
            max: WINDOW,
            title: { display: true, text: "Tempo [s]", color: "#8b97a8" },
            ticks: {
              color: "#8b97a8",
              font: { size: 9 },
              callback: (value) => `${value.toFixed(0)}s`,
            },
            grid: { color: "rgba(38,50,65,0.5)" },
          },
          y: {
            min: -180,
            max: 180,
            title: { display: true, text: "Junta URDF [°]", color: "#8b97a8" },
            ticks: { color: "#8b97a8", font: { size: 9 }, stepSize: 60 },
            grid: { color: "rgba(38,50,65,0.5)" },
          },
        },
      },
    });
  }

  function updateChart() {
    if (!chart || !state.showChart || !Number.isFinite(state.feedbackTimestamp))
      return;
    if (lastTimestamp === state.feedbackTimestamp) return;
    lastTimestamp = state.feedbackTimestamp;
    if (startTime === null) startTime = lastTimestamp;
    const elapsed = lastTimestamp - startTime;
    let planned = state.q;
    if (state.simulationOwnsReference && state.dynamicReferenceQ)
      planned = state.dynamicReferenceQ;
    else if (trajectory && trajectoryStart !== null) {
      const time = (performance.now() - trajectoryStart) / 1000;
      planned = sampleTrajectory(
        trajectory,
        Math.min(time, trajectory.at(-1).t),
      );
      lastPlanned = planned;
      if (time >= trajectory.at(-1).t) {
        trajectory = null;
        trajectoryStart = null;
      }
    } else if (lastPlanned) planned = lastPlanned;
    const values = {
      planned,
      actual: state.robot ? state.measuredQ : null,
      simulated: state.simulationValid ? state.simulationQ : null,
      goal: state.goalQ,
    };
    for (const dataset of chart.data.datasets) {
      const value = values[dataset.kind]?.[dataset.jointIndex];
      const sampleX =
        dataset.kind === "actual" && Number.isFinite(state.realAcquiredAt)
          ? state.realAcquiredAt - startTime
          : elapsed;
      if (dataset.data.at(-1)?.x !== sampleX)
        dataset.data.push({
          x: sampleX,
          y: Number.isFinite(value) ? radToDeg(value) : null,
        });
      if (dataset.kind === "simulated")
        dataset.hidden = !state.showDynamicChart;
      if (dataset.kind === "planned") dataset.hidden = state.mirrorActive;
      const minimum = Math.max(0, elapsed - WINDOW);
      const visible = dataset.data.findIndex((point) => point.x >= minimum);
      if (visible > 0) dataset.data.splice(0, visible);
      else if (visible < 0) dataset.data.length = 0;
    }
    chart.options.scales.x.min = Math.max(0, elapsed - WINDOW);
    chart.options.scales.x.max = chart.options.scales.x.min + WINDOW;
    chart.update("none");
  }

  function reset() {
    if (chart) chart.destroy();
    chart = null;
    startTime = null;
    lastTimestamp = null;
  }

  function startTrajectory(points) {
    trajectory = points;
    trajectoryStart = performance.now();
  }
  function setMirror() {
    trajectory = null;
    trajectoryStart = null;
    lastPlanned = null;
  }
  function resizeChart() {
    if (chart) chart.resize();
  }
  return {
    initChart,
    updateChart,
    reset,
    startTrajectory,
    setMirror,
    resizeChart,
  };
}
