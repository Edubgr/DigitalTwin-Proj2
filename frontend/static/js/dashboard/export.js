function exportTestData(filename = "test_data.csv") {
  if (!testData.length) {
    alert("No test data available yet.");
    return;
  }
  const fields = ["position", "target", "error", "pwm"];
  const indices = jointMetadata.map((joint, index) => index);
  const header = [
    "time",
    ...indices.flatMap((index) => {
      const i = index + 1;
      return [
        `pos${i}`,
        `target${i}`,
        `error${i}`,
        `pwm${i}`,
        `sim_pos${i}`,
        `sim_error${i}`,
        `sim_pwm${i}`,
        `sim_torque${i}`,
        `gravity_pwm${i}`,
      ];
    }),
    "real_connected",
    "mode",
    "sim_time",
    "gravity_enabled",
    "compensation_enabled",
    "model_id",
    "timestamp",
    "device_time_ms",
    "sequence",
    "acquired_at",
    "received_at",
    "time_quality",
    "comparison_age",
    ...indices.flatMap((index) =>
      ["kp", "ki", "kd"].flatMap((key) => [
        `sim_${key}${index + 1}`,
        `real_${key}${index + 1}`,
      ]),
    ),
  ];
  const rows = testData.map((row) => [
    row.time,
    ...indices.flatMap((motor) => [
      ...fields.map((field) =>
        field === "target" || row.real_connected !== false
          ? row[field][motor]
          : "",
      ),
      ...["position", "error", "pwm", "torque", "gravity_pwm"].map((field) =>
        row.simulation?.running ? row.simulation[field]?.[motor] : "",
      ),
    ]),
    row.real_connected,
    row.mode,
    row.simulation?.time,
    row.simulation?.gravity_enabled,
    row.simulation?.compensation_enabled,
    row.simulation?.model_id,
    row.timestamp,
    row.telemetry?.device_time_ms,
    row.telemetry?.sequence,
    row.telemetry?.acquired_at,
    row.telemetry?.received_at,
    row.telemetry?.time_quality,
    row.comparison_age,
    ...indices.flatMap((index) =>
      ["kp", "ki", "kd"].flatMap((key) => [
        row.pid?.[`motor_${index}`]?.[key],
        row.physical_pid?.[`motor_${index}`]?.[key],
      ]),
    ),
  ]);
  const escape = (value) => {
    const text = String(value ?? "");
    return /[",\n\r]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
  };
  const csv =
    [header, ...rows].map((row) => row.map(escape).join(",")).join("\n") + "\n";
  const url = URL.createObjectURL(
    new Blob([csv], { type: "text/csv;charset=utf-8;" }),
  );
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
}

function downloadTest() {
  exportTestData("pid_test.csv");
}
document.getElementById("exportSession").addEventListener("click", async () => {
  try {
    if (!lastExecution?.experiment_id)
      throw new Error("Grave um experimento primeiro");
    const response = await fetch(
      `/api/experiments/${lastExecution.experiment_id}`,
    );
    if (!response.ok) throw new Error("Session not found");
    const session = await response.json();
    const url = URL.createObjectURL(
      new Blob([JSON.stringify(session, null, 2)], {
        type: "application/json",
      }),
    );
    const link = document.createElement("a");
    link.href = url;
    link.download = `experiment-${lastExecution.experiment_id}.json`;
    link.click();
    URL.revokeObjectURL(url);
  } catch (error) {
    dashboardError(error.message);
  }
});

window.addEventListener("resize", drawAllCharts);
initializeSimulationUI();
connect();
drawAllCharts();
