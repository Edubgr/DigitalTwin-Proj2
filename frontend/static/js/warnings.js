// Shared by the classic dashboard scripts and the module-based 3D viewer.
window.renderExecutionWarnings = function (
  element,
  warnings = [],
  simulation,
  execution,
) {
  if (!element) return;
  const entries = [...warnings];
  if (simulation?.error_message)
    entries.push({
      component: "Simulation",
      message: simulation.error_message,
    });
  const messages = [
    ...new Set(
      entries
        .map((warning) => {
          if (
            warning.code === "motor_not_moving" ||
            warning.component?.startsWith("Motor ")
          )
            return `${(warning.component || "Motor").replace(/^Motor /, "")}: no movement.`;
          if (warning.component === "Robot connection")
            return "Robot connection lost.";
          if (warning.component === "Proximity") return warning.code === "proximity_pause"
            ? "Motion paused — automatic resume after 2 seconds clear."
            : "Presence interlock: robot stopped.";
          if (warning.component === "Recording")
            return "Recording unavailable.";
          if (warning.component === "Feedback broadcaster")
            return "Telemetry unavailable.";
          if (
            warning.component === "Simulation" ||
            warning.component === "Simulation initialization"
          )
            return "Simulation unavailable.";
          if (
            warning.component === "Control loop" &&
            warning.code !== "cycle_overrun"
          )
            return "Controller error.";
          return null;
        })
        .filter(Boolean),
    ),
  ];
  const text = messages.join("\n");
  if (element.textContent !== text) element.textContent = text;
  element.hidden = messages.length === 0;
};
