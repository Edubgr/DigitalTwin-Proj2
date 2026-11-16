// Calibration and kinematics are delivered by the same model used by the backend.
export async function loadViewerModel() {
  const response = await fetch("/api/model");
  if (!response.ok) throw new Error("Could not load the robot manifest");
  const model = await response.json();
  const container = document.querySelector(".control-list");
  container.replaceChildren();
  model.joints.forEach((joint, index) => {
    const low = joint.direction * (joint.min - joint.zero_degrees);
    const high = joint.direction * (joint.max - joint.zero_degrees);
    const minimum = Math.min(low, high),
      maximum = Math.max(low, high);
    const card = document.createElement("div");
    card.className = "joint-card";
    card.innerHTML = `<div class="joint-card-head"><div class="joint-name"></div><div class="joint-readout"><span id="targetLabel${index}">0</span>°</div></div>
      <div class="joint-pos"><input id="slider${index}" type="range" min="${minimum}" max="${maximum}" step="0.1" />
      <div class="joint-meta"><span id="limitLabel${index}"></span><span>measured <strong id="measuredValue${index}">--</strong></span><span>error <strong id="errorValue${index}">--</strong></span></div></div>
      <div class="joint-lim"><div class="lim-row"><input id="limMin${index}" type="range" min="${minimum}" max="${maximum}" step="0.1" /><input id="limMax${index}" type="range" min="${minimum}" max="${maximum}" step="0.1" /></div>
      <div class="joint-meta"><span>min <strong id="limMinLabel${index}"></strong></span><span>max <strong id="limMaxLabel${index}"></strong></span><span>span <strong id="limSpan${index}"></strong></span></div></div>`;
    card.querySelector(".joint-name").textContent = joint.name;
    container.append(card);
  });
  return model;
}

export function toMotorDegrees(joint, radians) {
  const value =
    joint.zero_degrees + (joint.direction * radians * 180) / Math.PI;
  if (value < joint.min - 0.001 || value > joint.max + 0.001)
    throw new Error(`${joint.name}: reference outside the calibration range`);
  return Math.min(joint.max, Math.max(joint.min, value));
}

export function toJointDegrees(joint, motorDegrees) {
  return joint.direction * (motorDegrees - joint.zero_degrees);
}
