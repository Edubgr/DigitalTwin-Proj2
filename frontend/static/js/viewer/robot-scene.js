import * as THREE from "three";
import { STLLoader } from "three/addons/loaders/STLLoader.js";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";

export function createRobotScene({
  state,
  canvas,
  sliders,
  targetLabelIds,
  model,
}) {
  const loader = new STLLoader();
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x0a0f14);
  scene.fog = new THREE.Fog(0x0a0f14, 1.2, 4);
  const camera = new THREE.PerspectiveCamera(40, 1, 0.01, 100);
  camera.position.set(0.42, 0.34, 0.52);
  const renderer = new THREE.WebGLRenderer({
    canvas,
    antialias: true,
    alpha: true,
  });
  renderer.setPixelRatio(window.devicePixelRatio || 1);
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.target.set(0, 0.12, 0);
  controls.enableDamping = true;
  controls.dampingFactor = 0.08;
  controls.maxDistance = 2.5;
  controls.minDistance = 0.15;
  controls.maxPolarAngle = Math.PI * 0.49;
  scene.add(new THREE.HemisphereLight(0xe8f2ff, 0x101826, 1.8));
  for (const [color, intensity, position] of [
    [0xffffff, 2, [3, 4, 2]],
    [0x59d6c9, 1.1, [-2, 1.5, -2]],
  ]) {
    const light = new THREE.DirectionalLight(color, intensity);
    light.position.set(...position);
    scene.add(light);
  }
  const grid = new THREE.GridHelper(1.2, 24, 0x2a394a, 0x18222d);
  grid.position.y = -0.001;
  scene.add(grid);
  const environment = new THREE.Group();
  environment.rotation.x = -Math.PI / 2;
  scene.add(environment);
  for (const obstacle of model.urdf.environment || []) {
    const box = new THREE.Mesh(
      new THREE.BoxGeometry(...obstacle.size),
      new THREE.MeshStandardMaterial({
        color: 0x4b5d6f,
        transparent: true,
        opacity: 0.4,
        roughness: 0.9,
      }),
    );
    box.position.set(...obstacle.position);
    box.quaternion.setFromEuler(new THREE.Euler(...obstacle.rpy, "ZYX"));
    environment.add(box);
  }
  const armRoot = new THREE.Group(),
    ghostRoot = new THREE.Group(),
    simulatedRoot = new THREE.Group();
  simulatedRoot.name = "dynamic-simulation";
  for (const root of [armRoot, ghostRoot, simulatedRoot]) {
    root.rotation.x = -Math.PI / 2;
    scene.add(root);
  }
  ghostRoot.visible = simulatedRoot.visible = false;
  const jointNames = model.urdf.joint_names;
  const geometryCache = new Map(),
    edgeCache = new WeakMap();
  const solidMeshes = [];
  const visualCount = model.urdf.links.reduce(
    (count, link) => count + link.visuals.length,
    0,
  );
  let viewAdjusted = false;
  let viewTouched = false;
  controls.addEventListener("start", () => {
    viewTouched = true;
  });
  const colors = [0x7f8b98, 0x59d6c9, 0x7aa7ff, 0xf5b66d, 0xe7edf6];
  let jointGroups = [],
    ghostJointGroups = [],
    simulatedJointGroups = [],
    fkJoints = [];
  let tcpHandle = null,
    ghostTarget = null,
    fkTip = null;
  const fkProbe = new THREE.Group();

  const degreesToRadians = (value) => (value * Math.PI) / 180;
  const radToDeg = (value) => (value * 180) / Math.PI;
  const clamp = (value, low, high) => Math.max(low, Math.min(high, value));
  const round = (value) => Number(value).toFixed(1);
  const displayAngle = (index, value) => value;
  const clampJoint = (index, value) => clamp(value, ...state.limits[index]);

  function transform(object, description) {
    object.position.set(...description.xyz);
    object.quaternion.setFromEuler(new THREE.Euler(...description.rpy, "ZYX"));
  }

  function geometry(description) {
    if (description.kind === "mesh") {
      if (!geometryCache.has(description.url))
        geometryCache.set(
          description.url,
          new Promise((resolve, reject) =>
            loader.load(
              description.url,
              (shape) => {
                shape.computeVertexNormals();
                resolve(shape);
              },
              undefined,
              reject,
            ),
          ),
        );
      return geometryCache.get(description.url);
    }
    if (description.kind === "box")
      return Promise.resolve(new THREE.BoxGeometry(...description.size));
    if (description.kind === "sphere")
      return Promise.resolve(
        new THREE.SphereGeometry(description.radius, 16, 16),
      );
    const cylinder = new THREE.CylinderGeometry(
      description.radius,
      description.radius,
      description.length,
      20,
    );
    cylinder.rotateX(Math.PI / 2);
    return Promise.resolve(cylinder);
  }

  function addVisual(parent, description, kind, index) {
    const simulated = kind === "simulation",
      ghost = kind !== "solid";
    const color = simulated
      ? 0xc084fc
      : ghost
        ? 0x7aa7ff
        : colors[index % colors.length];
    geometry(description)
      .then((shape) => {
        const mesh = new THREE.Mesh(
          shape,
          new THREE.MeshStandardMaterial({
            color,
            metalness: ghost ? 0 : 0.3,
            roughness: 0.6,
            transparent: ghost,
            opacity: simulated ? 0.26 : ghost ? 0.32 : 1,
            emissive: simulated ? 0x7c3aed : ghost ? 0x2c4a7a : 0,
            emissiveIntensity: 0.6,
            depthWrite: !ghost,
            depthTest: !simulated,
          }),
        );
        transform(mesh, description);
        if (description.scale) mesh.scale.set(...description.scale);
        mesh.renderOrder = simulated ? 4 : ghost ? 2 : 0;
        if (simulated) {
          if (!edgeCache.has(shape))
            edgeCache.set(shape, new THREE.EdgesGeometry(shape, 25));
          const outline = new THREE.LineSegments(
            edgeCache.get(shape),
            new THREE.LineBasicMaterial({
              color: 0xc084fc,
              transparent: true,
              opacity: 0.75,
              depthTest: false,
              depthWrite: false,
            }),
          );
          outline.renderOrder = 5;
          mesh.add(outline);
        }
        parent.add(mesh);
        if (kind === "solid") {
          solidMeshes.push(mesh);
          if (
            !viewAdjusted &&
            !viewTouched &&
            solidMeshes.length === visualCount
          ) {
            viewAdjusted = true;
            armRoot.updateMatrixWorld(true);
            const bounds = new THREE.Box3();
            for (const visual of solidMeshes) bounds.expandByObject(visual);
            const center = bounds.getCenter(new THREE.Vector3());
            const size = bounds.getSize(new THREE.Vector3());
            const distance =
              (Math.max(size.y, size.x / camera.aspect, size.z) /
                (2 * Math.tan((camera.fov * Math.PI) / 360))) *
              1.4;
            const direction = camera.position
              .clone()
              .sub(controls.target)
              .normalize();
            controls.target.copy(center);
            camera.position
              .copy(center)
              .addScaledVector(direction, Math.max(0.4, distance));
            controls.update();
          }
        }
      })
      .catch((error) => {
        document.getElementById("mvError").textContent =
          `Mesh unavailable: ${error.message}`;
      });
  }

  function buildTree(root, kind = null) {
    root.clear();
    const links = new Map(
      model.urdf.links.map((link) => [link.name, new THREE.Group()]),
    );
    const joints = new Map();
    const base = links.get(model.urdf.base_link);
    root.add(base);
    for (const description of model.urdf.joints) {
      const pivot = new THREE.Group();
      transform(pivot, description);
      const motion = new THREE.Group();
      motion.userData.axis = new THREE.Vector3(...description.axis).normalize();
      pivot.add(motion);
      links.get(description.parent).add(pivot);
      motion.add(links.get(description.child));
      if (jointNames.includes(description.name))
        joints.set(description.name, motion);
    }
    if (kind)
      model.urdf.links.forEach((link, index) =>
        link.visuals.forEach((visual) =>
          addVisual(links.get(link.name), visual, kind, index),
        ),
      );
    const tip = links.get(model.urdf.tip_link);
    if (!tip) throw new Error("The profile TCP does not exist in the URDF");
    let tcp = tip;
    if (kind) {
      const color =
        kind === "simulation"
          ? 0xc084fc
          : kind === "planned"
            ? 0x7aa7ff
            : 0xff5da2;
      tcp = new THREE.Mesh(
        new THREE.SphereGeometry(0.012, 16, 16),
        new THREE.MeshStandardMaterial({
          color,
          emissive: color,
          emissiveIntensity: 0.5,
          transparent: kind !== "solid",
          opacity: kind === "solid" ? 1 : 0.6,
        }),
      );
      tip.add(tcp);
    }
    return { joints: jointNames.map((name) => joints.get(name)), tip: tcp };
  }

  function renderPose(groups, q) {
    const relative = model.urdf.coordinate_matrix
      ? model.urdf.coordinate_matrix.map((row) =>
          row.reduce(
            (value, coefficient, index) => value + coefficient * q[index],
            0,
          ),
        )
      : q;
    groups.forEach((group, index) =>
      group.quaternion.setFromAxisAngle(group.userData.axis, relative[index]),
    );
  }
  function buildArm() {
    const solid = buildTree(armRoot, "solid");
    jointGroups = solid.joints;
    tcpHandle = solid.tip;
    ghostJointGroups = buildTree(ghostRoot, "planned").joints;
    simulatedJointGroups = buildTree(simulatedRoot, "simulation").joints;
    renderPose(jointGroups, state.q);
    renderPose(ghostJointGroups, state.q);
    renderPose(simulatedJointGroups, state.q);
  }
  function buildFkProbe() {
    const built = buildTree(fkProbe);
    fkJoints = built.joints;
    fkTip = built.tip;
  }
  function tool0At(q, out = new THREE.Vector3()) {
    renderPose(fkJoints, q);
    fkProbe.updateMatrixWorld(true);
    return fkTip.getWorldPosition(out);
  }
  function renderJoints(q = state.q) {
    renderPose(jointGroups, q);
  }
  function renderSimulated(q, visible) {
    simulatedRoot.visible = visible;
    if (visible && q) renderPose(simulatedJointGroups, q);
  }
  function syncSliders(q) {
    q.forEach((value, index) => {
      sliders[index].value = radToDeg(value);
      document.getElementById(targetLabelIds[index]).textContent = round(
        radToDeg(value),
      );
    });
  }
  function ensureGhost() {
    if (ghostTarget) return;
    ghostTarget = new THREE.Mesh(
      new THREE.SphereGeometry(0.016, 20, 20),
      new THREE.MeshBasicMaterial({
        color: 0x7aa7ff,
        wireframe: true,
        transparent: true,
        opacity: 0.85,
      }),
    );
    ghostTarget.visible = false;
    armRoot.add(ghostTarget);
  }
  return {
    scene,
    camera,
    renderer,
    controls,
    armRoot,
    ghostRoot,
    simulatedRoot,
    jointNames,
    degreesToRadians,
    radToDeg,
    clamp,
    round,
    displayAngle,
    clampJoint,
    buildArm,
    buildFkProbe,
    tool0At,
    renderJoints,
    renderPose,
    renderSimulated,
    ensureGhost,
    syncSlidersFromGoal: () => syncSliders(state.goalQ),
    syncSlidersFromState: () => syncSliders(state.q),
    get ghostJointGroups() {
      return ghostJointGroups;
    },
    get tcpHandle() {
      return tcpHandle;
    },
    get ghostTarget() {
      return ghostTarget;
    },
  };
}
