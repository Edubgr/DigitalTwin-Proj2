// Shared read-only display. No arming or motion command is sent by this panel.
window.renderProximity = function (sensor, execution) {
  const status = document.getElementById("proximityStatus");
  const distance = document.getElementById("proximityDistance");
  const interlock = document.getElementById("proximityInterlock");
  if (!status || !distance || !interlock) return;
  const labels = {
    unavailable: "Not available — sensor telemetry not received",
    unknown: sensor?.kind === "infrared" ? "Sensor not ready" : "No valid echo",
    clear: "Clear",
    blocked: "Presence / clearance pending",
    stale: "Sensor data expired",
  };
  const state = sensor?.state || "unavailable";
  status.textContent = labels[state] || labels.unavailable;
  distance.textContent =
    sensor?.valid && Number.isFinite(sensor.distance_mm)
      ? `${(sensor.distance_mm / 10).toFixed(1)} cm`
      : sensor?.kind === "infrared" ? "Not measured (digital sensor)" : "--";
  interlock.textContent = execution?.proximity_paused
    ? execution.proximity_resuming
      ? "Resuming motion"
      : sensor?.clear_remaining_ms < 2000 && sensor?.clear_remaining_ms > 0
        ? `Paused — resume in ${(sensor.clear_remaining_ms / 1000).toFixed(1)} s if clear`
        : "Paused — automatic resume after 2 seconds clear"
    : !sensor?.available
    ? "--"
    : sensor.latched || !sensor.valid || state !== "clear"
      ? "Motion inhibited"
      : "Released";
};
