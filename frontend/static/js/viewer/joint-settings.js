// Limits belong to this browser and this calibrated kinematic model.
export function loadVelocityScale(storage, minimum, maximum, fallback) {
  try {
    const value = JSON.parse(storage.getItem("twin.velocityScale"));
    return typeof value === "number" &&
      Number.isFinite(value) &&
      value >= minimum &&
      value <= maximum
      ? value
      : fallback;
  } catch {
    return fallback;
  }
}

export function saveVelocityScale(storage, value) {
  try {
    storage.setItem("twin.velocityScale", JSON.stringify(value));
  } catch {
    /* Keep the current speed when storage is unavailable. */
  }
}

export function loadJointLimits(storage, key, defaults, maximumSpan) {
  const fallback = () => defaults.map((pair) => pair.slice());
  try {
    const values = JSON.parse(storage.getItem(key));
    if (!Array.isArray(values) || values.length !== defaults.length)
      return fallback();
    if (
      values.some(
        (pair, index) =>
          !Array.isArray(pair) ||
          pair.length !== 2 ||
          !pair.every(Number.isFinite) ||
          pair[0] < defaults[index][0] - 1e-9 ||
          pair[1] > defaults[index][1] + 1e-9 ||
          pair[1] - pair[0] < (2 * Math.PI) / 180 - 1e-9 ||
          pair[1] - pair[0] > maximumSpan + 1e-9,
      )
    )
      return fallback();
    return values.map((pair) => pair.slice());
  } catch {
    return fallback();
  }
}

export function saveJointLimits(storage, key, values) {
  try {
    storage.setItem(key, JSON.stringify(values));
  } catch {
    /* Storage may be unavailable in private browsing. */
  }
}
