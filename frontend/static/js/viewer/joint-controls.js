import { loadJointLimits, saveJointLimits } from "./joint-settings.js";

export function createJointControls({
  state,
  robotScene,
  poseLibrary,
  motion,
  workspace,
  sliders,
  clampJoint,
  clamp,
  round,
  radToDeg,
  renderJoints,
  syncSlidersFromState,
  hideGhostTarget,
  targetLabelIds,
  resizeRenderer,
  JOINT_LIMITS,
  DEFAULT_LIMITS,
  MAX_SPAN,
  onDirectJoint,
}) {
  let sliderPlanTimer = null;
  let editingSlider = null;
  const PLAN_DELAY_MS = 5000;
  const limitsKey = `twin.jointLimits.${state.modelId || state.kinematicHash}`;
  if (DEFAULT_LIMITS) {
    try {
      state.limits = loadJointLimits(
        window.localStorage,
        limitsKey,
        DEFAULT_LIMITS,
        MAX_SPAN,
      );
    } catch {
      /* Keep the model defaults. */
    }
  }
  state.planJointMotion = true;
  const planToggle = document.getElementById("jointPlanToggle");
  planToggle.addEventListener("click", () => {
    if (
      state.playing ||
      state.sequenceRunning ||
      state.isObserver ||
      state.mirrorActive
    )
      return;
    state.planJointMotion = !state.planJointMotion;
    planToggle.classList.toggle("active", state.planJointMotion);
    planToggle.setAttribute("aria-pressed", String(state.planJointMotion));
    clearTimeout(sliderPlanTimer);
    state.planRevision = (state.planRevision || 0) + 1;
    state.plan = null;
    state.sliderPlanReadyAt = 0;
    motion.stopPreview();
    motion.setExecuteEnabled(false);
    // Switching modes never sends a movement; only the next slider input does.
    motion.setMoveItStatus(
      "idle",
      state.planJointMotion ? "planning mode" : "direct control",
    );
  });

  function schedulePlan() {
    clearTimeout(sliderPlanTimer);
    if (!state.planJointMotion) {
      state.sliderPlanReadyAt = 0;
      return;
    }
    state.sliderPlanReadyAt = performance.now() + PLAN_DELAY_MS;
    sliderPlanTimer = setTimeout(() => {
      if (
        state.goal &&
        !state.sliderEditing &&
        !state.playing &&
        !state.mirrorActive &&
        !state.isObserver
      )
        motion.requestPlan(state.goal);
    }, PLAN_DELAY_MS);
  }

  function beginEdit(slider) {
    editingSlider = slider;
    state.sliderEditing = true;
    state.sliderPlanReadyAt = Infinity;
    clearTimeout(sliderPlanTimer);
    motion.stopPreview();
  }

  function endEdit() {
    if (!editingSlider) return;
    editingSlider = null;
    state.sliderEditing = false;
    schedulePlan();
  }

  function setSlider(index, value) {
    if (state.sequenceRunning || state.mirrorActive || state.isObserver) return;
    if (!state.planJointMotion && state.playing) return;
    state.planRevision = (state.planRevision || 0) + 1;
    const degrees = Number.parseFloat(value);
    const radians = clampJoint(index, (degrees * Math.PI) / 180);

    state.goalQ[index] = radians;

    // Alvo novo invalida o plano anterior.
    state.plan = null;
    motion.setExecuteEnabled(false);

    sliders[index].value = String(radToDeg(radians));
    document.getElementById(targetLabelIds[index]).textContent = round(
      radToDeg(radians),
    );

    state.goal = { type: "joint", q: state.goalQ.slice() };

    if (!state.planJointMotion) {
      state.sliderPlanReadyAt = 0;
      clearTimeout(sliderPlanTimer);
      onDirectJoint?.(index, radians);
      return;
    }

    // Mostra o alvo no fantasma, parado (sem trajetória ainda).
    motion.stopPreview();
    robotScene.ghostRoot.visible = true;
    motion.renderGhost(state.goalQ);
    hideGhostTarget();

    motion.setMoveItStatus(
      "idle",
      state.playing ? "next target queued" : "target set",
    );

    if (!state.sliderEditing) schedulePlan();
  }

  const controlsPanel = document.querySelector(".controls");
  const layout = document.querySelector(".layout");
  const posesPanel = document.getElementById("posesPanel");
  const posesToggle = document.getElementById("posesToggle");

  function togglePoses() {
    const visible = !posesPanel.classList.contains("visible");
    posesPanel.classList.toggle("visible", visible);
    layout.classList.toggle("poses-open", visible);
    posesToggle.classList.toggle("active", visible);
    posesToggle.setAttribute("aria-expanded", String(visible));
    posesPanel.setAttribute("aria-hidden", String(!visible));
    requestAnimationFrame(resizeRenderer);
  }

  posesToggle.addEventListener("click", togglePoses);

  const limMin = state.q.map((value, i) =>
    document.getElementById("limMin" + i),
  );
  const limMax = state.q.map((value, i) =>
    document.getElementById("limMax" + i),
  );

  function setMode(mode) {
    state.mode = mode;
    controlsPanel.classList.toggle("limits", mode === "limits");

    document.querySelectorAll("#modeToggle .seg-btn").forEach((button) => {
      button.classList.toggle("active", button.dataset.mode === mode);
    });
  }

  // Escreve os limites na interface e propaga: o slider de
  // posição passa a ter a nova faixa, o alvo e o gêmeo são
  // reapertados para dentro dela e o volume é refeito.
  function applyLimits(refresh) {
    if (refresh) state.planRevision = (state.planRevision || 0) + 1;
    for (let i = 0; i < state.q.length; i += 1) {
      const [low, high] = state.limits[i];
      const lowDeg = radToDeg(low);
      const highDeg = radToDeg(high);

      limMin[i].value = String(lowDeg);
      limMax[i].value = String(highDeg);

      document.getElementById("limMinLabel" + i).textContent =
        `${round(lowDeg)}°`;
      document.getElementById("limMaxLabel" + i).textContent =
        `${round(highDeg)}°`;
      document.getElementById("limSpan" + i).textContent =
        `${round(highDeg - lowDeg)}°`;
      document.getElementById("limitLabel" + i).textContent =
        `${round(lowDeg)}° … ${round(highDeg)}°`;

      // Arredondado: o ida-e-volta graus->radianos deixa
      // resíduo (-60 vira -59.99999999999999).
      sliders[i].min = lowDeg.toFixed(2);
      sliders[i].max = highDeg.toFixed(2);

      state.q[i] = clampJoint(i, state.q[i]);
      state.goalQ[i] = clampJoint(i, state.goalQ[i]);
    }

    renderJoints();
    syncSlidersFromState();

    // Limite novo invalida o plano: ele foi tracado sob outra
    // faixa e pode sair dela.
    if (state.plan) {
      state.plan = null;
      motion.setExecuteEnabled(false);
      motion.stopPreview();
    }

    if (refresh) {
      clearTimeout(sliderPlanTimer);
      try {
        saveJointLimits(window.localStorage, limitsKey, state.limits);
      } catch {
        /* Keep in-memory limits. */
      }
      workspace.refreshWorkspace();
    }

    // Limites novos podem deixar poses salvas fora da janela.
    poseLibrary.renderPoses();
  }

  document.querySelectorAll("#modeToggle .seg-btn").forEach((button) => {
    button.addEventListener("click", () => setMode(button.dataset.mode));
  });

  document.getElementById("limReset").addEventListener("click", () => {
    state.limits = DEFAULT_LIMITS.map((pair) => pair.slice());
    applyLimits(true);
  });

  // A janela pode ficar em qualquer lugar do círculo, mas nunca
  // passa de MAX_SPAN: ao alargar demais, o handle oposto é
  // empurrado junto e a janela desliza em vez de crescer.
  const MIN_SPAN = (2 * Math.PI) / 180;

  state.q.forEach((angle, i) => {
    const bound = (value) =>
      clamp(value, JOINT_LIMITS[i][0], JOINT_LIMITS[i][1]);

    limMin[i].addEventListener("input", () => {
      const value = bound((Number.parseFloat(limMin[i].value) * Math.PI) / 180);
      const low = Math.min(value, state.limits[i][1] - MIN_SPAN);

      state.limits[i][0] = low;

      if (state.limits[i][1] - low > MAX_SPAN) {
        state.limits[i][1] = bound(low + MAX_SPAN);
      }

      applyLimits(true);
    });

    limMax[i].addEventListener("input", () => {
      const value = bound((Number.parseFloat(limMax[i].value) * Math.PI) / 180);
      const high = Math.max(value, state.limits[i][0] + MIN_SPAN);

      state.limits[i][1] = high;

      if (high - state.limits[i][0] > MAX_SPAN) {
        state.limits[i][0] = bound(high - MAX_SPAN);
      }

      applyLimits(true);
    });
  });

  sliders.forEach((slider, index) => {
    slider.addEventListener("pointerdown", () => beginEdit(slider));
    slider.addEventListener("keydown", (event) => {
      if (
        [
          "ArrowLeft",
          "ArrowRight",
          "ArrowUp",
          "ArrowDown",
          "PageUp",
          "PageDown",
          "Home",
          "End",
        ].includes(event.key)
      )
        beginEdit(slider);
    });
    slider.addEventListener("keyup", endEdit);
    slider.addEventListener("blur", endEdit);
    slider.addEventListener("input", (event) => {
      setSlider(index, event.target.value);
    });
  });
  window.addEventListener("pointerup", endEdit);
  window.addEventListener("pointercancel", endEdit);

  return { setMode, applyLimits };
}
