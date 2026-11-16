import * as THREE from "three";
export function bindTcpDrag({
  state,
  canvas,
  robotScene,
  setGhostFromWorld,
  syncSlidersFromGoal,
  motion,
}) {
  const raycaster = new THREE.Raycaster();
  const pointerNDC = new THREE.Vector2();
  const dragPlane = new THREE.Plane();
  let dragging = false;

  function setPointerNDC(event) {
    const rect = canvas.getBoundingClientRect();
    pointerNDC.x = ((event.clientX - rect.left) / rect.width) * 2 - 1;
    pointerNDC.y = -((event.clientY - rect.top) / rect.height) * 2 + 1;
  }

  // Arrastar o TCP move só a esfera fantasma (o alvo). Ao soltar,
  // o MoveIt planeja e o braço reproduz a trajetória — é o MoveIt
  // que move o robô, não o arraste.

  let ghostGoal = null;

  function onPointerDown(event) {
    if (
      !robotScene.tcpHandle ||
      state.sequenceRunning ||
      state.mirrorActive ||
      state.isObserver ||
      state.planning
    ) {
      return;
    }

    setPointerNDC(event);
    raycaster.setFromCamera(pointerNDC, robotScene.camera);
    const hits = raycaster.intersectObject(robotScene.tcpHandle, false);

    if (hits.length) {
      event.preventDefault();
      dragging = true;
      robotScene.controls.enabled = false;
      canvas.style.cursor = "grabbing";

      // Pelo CENTRO do TCP, não por hits[0].point: aquele é
      // onde o raio toca a superfície da esfera, 12 mm à
      // frente do centro, e era um erro sistemático tanto no
      // alvo inicial quanto no plano de arraste.
      const tcpWorld = new THREE.Vector3();
      robotScene.tcpHandle.getWorldPosition(tcpWorld);

      const camDir = new THREE.Vector3();
      robotScene.camera.getWorldDirection(camDir);
      dragPlane.setFromNormalAndCoplanarPoint(camDir, tcpWorld);

      ghostGoal = setGhostFromWorld(tcpWorld);
    }
  }

  function onPointerMove(event) {
    setPointerNDC(event);
    raycaster.setFromCamera(pointerNDC, robotScene.camera);

    if (dragging) {
      const point = new THREE.Vector3();
      if (raycaster.ray.intersectPlane(dragPlane, point)) {
        ghostGoal = setGhostFromWorld(point);
      }
      return;
    }

    if (robotScene.tcpHandle) {
      const hits = raycaster.intersectObject(robotScene.tcpHandle, false);
      canvas.style.cursor = hits.length ? "grab" : "";
    }
  }

  function onPointerUp() {
    if (!dragging) {
      return;
    }

    dragging = false;
    robotScene.controls.enabled = true;
    canvas.style.cursor = "";

    // Soltar fixa o alvo e planeja automaticamente.
    //
    // Vai como meta em JUNTAS: o travamento já resolveu a
    // configuração exata, então não há motivo para pedir ao
    // KDL que a redescubra — e ele erra o ramo com a janela
    // de 180°.
    if (ghostGoal) {
      state.planRevision = (state.planRevision || 0) + 1;
      state.goal = state.goalSeed
        ? { type: "joint", q: state.goalSeed.slice() }
        : { type: "pose", xyz: [ghostGoal.x, ghostGoal.y, ghostGoal.z] };

      // Os sliders mostram o alvo, então precisam seguir o
      // arraste — e é daí que "salvar pose" tira os valores.
      if (state.goalSeed) {
        state.goalQ = state.goalSeed.slice();
        syncSlidersFromGoal();
      }

      motion.requestPlan(state.goal);
    }
  }

  canvas.addEventListener("pointerdown", onPointerDown);
  window.addEventListener("pointermove", onPointerMove);
  window.addEventListener("pointerup", onPointerUp);

  return {};
}
