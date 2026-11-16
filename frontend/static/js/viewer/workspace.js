import { contoursFromGrid } from "./contours.js";
import * as THREE from "three";
export function createWorkspace({
  state,
  tool0At,
  radToDeg,
  clamp,
  armRoot,
  camera,
  controls,
}) {
  const workspaceGroup = new THREE.Group();
  let workspaceBuilt = false;
  let workspaceInfo = "";
  let workspaceModel = null;

  // Contorno da região alcançável, por marching squares.
  //
  // Preencher um intervalo [mínimo, máximo] por fatia de altura
  // — como era antes — é uma caixa envolvente: mede 94% de
  // acerto, ou seja 6% do volume desenhado não existia. O
  // contorno real segue a borda célula a célula.
  function computeWorkspaceModel() {
    const [lo1, hi1] = state.limits[0];
    const [lo2, hi2] = state.limits[1];
    const [lo3, hi3] = state.limits[2];

    const STEPS = 150;
    const CELL = 0.008;

    const px = [];
    const pz = [];
    const jointsOfSample = [];
    const probe = new THREE.Vector3();

    let py = 0;
    let xLow = Infinity;
    let xHigh = -Infinity;
    let zLow = Infinity;
    let zHigh = -Infinity;

    for (let a = 0; a < STEPS; a += 1) {
      const q2 = lo2 + (hi2 - lo2) * (a / (STEPS - 1));

      for (let b = 0; b < STEPS; b += 1) {
        const q3 = lo3 + (hi3 - lo3) * (b / (STEPS - 1));
        tool0At([0, q2, q3], probe);

        px.push(probe.x);
        pz.push(probe.z);
        jointsOfSample.push(q2, q3);
        py = probe.y;

        if (probe.x < xLow) {
          xLow = probe.x;
        }
        if (probe.x > xHigh) {
          xHigh = probe.x;
        }
        if (probe.z < zLow) {
          zLow = probe.z;
        }
        if (probe.z > zHigh) {
          zHigh = probe.z;
        }
      }
    }

    if (!(zHigh > zLow)) {
      workspaceModel = null;
      return;
    }

    // Grade de ocupação da secao, com uma célula de folga em
    // volta para o contorno fechar.
    const originX = xLow - CELL;
    const originZ = zLow - CELL;
    const width = Math.ceil((xHigh - originX) / CELL) + 2;
    const height = Math.ceil((zHigh - originZ) / CELL) + 2;

    const grid = new Uint8Array(width * height);

    for (let i = 0; i < px.length; i += 1) {
      const gx = Math.round((px[i] - originX) / CELL);
      const gz = Math.round((pz[i] - originZ) / CELL);
      if (gx >= 0 && gz >= 0 && gx < width && gz < height) {
        grid[gz * width + gx] = 1;
      }
    }

    // Fecha buracos de amostragem: celulas vazias cercadas de
    // cheias sao falha da grade, nao regiao inalcancavel.
    const closed = grid.slice();
    for (let j = 1; j < height - 1; j += 1) {
      for (let i = 1; i < width - 1; i += 1) {
        if (grid[j * width + i]) {
          continue;
        }
        let around = 0;
        for (let dj = -1; dj <= 1; dj += 1) {
          for (let di = -1; di <= 1; di += 1) {
            if (grid[(j + dj) * width + (i + di)]) {
              around += 1;
            }
          }
        }
        if (around >= 7) {
          closed[j * width + i] = 1;
        }
      }
    }

    const contours = contoursFromGrid(
      closed,
      width,
      height,
      originX,
      CELL,
      originZ,
      CELL,
    );

    if (!contours.length) {
      workspaceModel = null;
      return;
    }

    const samples = new Float32Array(px.length * 2);
    for (let i = 0; i < px.length; i += 1) {
      samples[i * 2] = px[i];
      samples[i * 2 + 1] = pz[i];
    }

    // Guardar (q2, q3) de cada amostra deixa o travamento
    // devolver a CONFIGURACAO que atinge o ponto, nao so o
    // ponto. Ela vira semente da IK, que assim converge no
    // ramo certo em vez de achar uma solucao fora da janela.
    const sampleJoints = new Float32Array(jointsOfSample);

    let reach = 0;
    for (let i = 0; i < px.length; i += 1) {
      reach = Math.max(reach, Math.hypot(px[i], py));
    }

    workspaceModel = {
      samples,
      sampleJoints,
      contours,
      py,
      zLow,
      zHigh,
      reach,
      sweep: [lo1, hi1],
      fullTurn: hi1 - lo1 >= Math.PI * 2 - 1e-6,
    };

    const mm = (value) => Math.round(value * 1000);
    const sweepDeg = Math.round(radToDeg(hi1 - lo1));

    workspaceInfo =
      `reach up to ${mm(reach)} mm · height ${mm(zLow)} to ${mm(zHigh)} mm` +
      (workspaceModel.fullTurn ? "" : ` · sweep ${sweepDeg}°`);
  }

  // Projeta um ponto para dentro do volume alcançável.
  //
  // Desfaz a rotação da base: o alvo vira (px, pz) no plano da
  // seção, é preso na amostra alcançável mais próxima, e o
  // ângulo de base necessário é preso na faixa de revbase.
  // Assim o resultado é sempre atingível de verdade.
  function clampToWorkspace(point) {
    if (!workspaceModel) {
      return point;
    }

    const { samples, sampleJoints, py, sweep } = workspaceModel;

    const radius = Math.hypot(point.x, point.y);
    const theta = Math.atan2(point.y, point.x);

    // |px| que produz este raio, já que py é fixo.
    const magnitude = Math.sqrt(Math.max(0, radius * radius - py * py));

    let best = null;

    for (const candidate of [magnitude, -magnitude]) {
      let bestDistance = Infinity;
      let sampleX = candidate;
      let sampleZ = point.z;
      let sampleIndex = -1;
      let refinedJoints = null;

      for (let i = 0; i < samples.length; i += 2) {
        if (samples[i] < 0 !== candidate < 0) {
          continue;
        }

        const dx = samples[i] - candidate;
        const dz = samples[i + 1] - point.z;
        const distance = dx * dx + dz * dz;

        if (distance < bestDistance) {
          bestDistance = distance;
          sampleX = samples[i];
          sampleZ = samples[i + 1];
          sampleIndex = i / 2;
        }
      }

      if (bestDistance === Infinity) {
        continue;
      }

      // Ângulo de base que leva esta amostra ao azimute
      // pedido, preso na faixa de revbase.
      // Fecha o erro da grade antes de calcular a base.
      if (sampleIndex >= 0) {
        const refined = refineToTarget(
          candidate,
          point.z,
          sampleJoints[sampleIndex * 2],
          sampleJoints[sampleIndex * 2 + 1],
        );
        const probe = new THREE.Vector3();
        tool0At([0, refined[0], refined[1]], probe);

        // Só aceita se o refino chegou mais perto.
        if (
          Math.hypot(probe.x - candidate, probe.z - point.z) <
          Math.hypot(sampleX - candidate, sampleZ - point.z)
        ) {
          sampleX = probe.x;
          sampleZ = probe.z;
          refinedJoints = refined;
        }
      }

      const offset = Math.atan2(py, sampleX);
      let base = theta - offset;
      while (base > Math.PI) {
        base -= Math.PI * 2;
      }
      while (base < -Math.PI) {
        base += Math.PI * 2;
      }
      base = clamp(base, sweep[0], sweep[1]);

      const cos = Math.cos(base);
      const sin = Math.sin(base);

      const result = new THREE.Vector3(
        sampleX * cos - py * sin,
        sampleX * sin + py * cos,
        sampleZ,
      );

      const error = result.distanceTo(point);

      if (!best || error < best.error) {
        best = {
          result,
          error,
          seed: refinedJoints
            ? [base, refinedJoints[0], refinedJoints[1]]
            : sampleIndex >= 0
              ? [
                  base,
                  sampleJoints[sampleIndex * 2],
                  sampleJoints[sampleIndex * 2 + 1],
                ]
              : null,
        };
      }
    }

    if (!best) {
      return point;
    }

    // A configuracao fica guardada para virar semente da IK.
    state.goalSeed = best.seed;

    // best.result e a cinematica direta da configuracao que
    // sera enviada, entao o marcador e o movimento coincidem.
    return best.result;
  }

  // Refina a configuração até o alvo exato.
  //
  // A amostra mais próxima erra até meia célula da grade. Como o
  // gêmeo tem a cinemática direta, dá para fechar essa distância
  // com Newton em (revlink1, relink2): duas equações, duas
  // incógnitas, partindo de uma semente já muito boa.
  //
  // Isso substitui o /compute_ik para o arraste. O KDL é um
  // solver local e, com a janela de 180°, escolhia o ramo errado
  // e devolvia solução fora dos limites em ~13% dos alvos — que
  // eram todos alcançáveis, como meta em juntas provou.
  function refineToTarget(targetX, targetZ, seedQ2, seedQ3) {
    const [lo2, hi2] = state.limits[1];
    const [lo3, hi3] = state.limits[2];

    let q2 = seedQ2;
    let q3 = seedQ3;

    const probe = new THREE.Vector3();
    const H = 1e-4;

    for (let iteration = 0; iteration < 12; iteration += 1) {
      tool0At([0, q2, q3], probe);
      const ex = targetX - probe.x;
      const ez = targetZ - probe.z;

      if (Math.hypot(ex, ez) < 1e-6) {
        break;
      }

      tool0At([0, q2 + H, q3], probe);
      const ax = probe.x;
      const az = probe.z;
      tool0At([0, q2 - H, q3], probe);
      const j11 = (ax - probe.x) / (2 * H);
      const j21 = (az - probe.z) / (2 * H);

      tool0At([0, q2, q3 + H], probe);
      const bx = probe.x;
      const bz = probe.z;
      tool0At([0, q2, q3 - H], probe);
      const j12 = (bx - probe.x) / (2 * H);
      const j22 = (bz - probe.z) / (2 * H);

      const det = j11 * j22 - j12 * j21;
      if (Math.abs(det) < 1e-9) {
        break;
      }

      q2 = clamp(q2 + (j22 * ex - j12 * ez) / det, lo2, hi2);
      q3 = clamp(q3 + (-j21 * ex + j11 * ez) / det, lo3, hi3);
    }

    return [q2, q3];
  }

  function disposeWorkspace() {
    workspaceGroup.children.slice().forEach((child) => {
      workspaceGroup.remove(child);
      child.geometry.dispose();
      child.material.dispose();
    });
    workspaceBuilt = false;
  }

  function workspaceMaterial(color, opacity, side) {
    return new THREE.MeshStandardMaterial({
      color,
      roughness: 0.95,
      metalness: 0.0,
      transparent: true,
      opacity,
      side: side || THREE.DoubleSide,
      depthWrite: false,
    });
  }

  // Varre um polígono fechado do plano da seção em torno de z.
  //
  // Cada vértice (x, z) vira (x·cos t − py·sin t, x·sin t +
  // py·cos t, z). É isto que respeita o offset lateral do braço,
  // que a revolução simples ignorava.
  function sweepProfile(polygon, py, from, to, steps) {
    const positions = [];
    const indices = [];
    const count = polygon.length;

    for (let i = 0; i <= steps; i += 1) {
      const t = from + (to - from) * (i / steps);
      const cos = Math.cos(t);
      const sin = Math.sin(t);

      for (let j = 0; j < count; j += 1) {
        const p = polygon[j];
        positions.push(p.x * cos - py * sin, p.x * sin + py * cos, p.z);
      }
    }

    for (let i = 0; i < steps; i += 1) {
      for (let j = 0; j < count; j += 1) {
        const a = i * count + j;
        const b = i * count + ((j + 1) % count);
        const c = (i + 1) * count + ((j + 1) % count);
        const d = (i + 1) * count + j;
        indices.push(a, b, c, a, c, d);
      }
    }

    // Tampas nas duas pontas do arco, quando não dá a volta.
    const partial = Math.abs(to - from - Math.PI * 2) > 1e-6;

    if (partial) {
      for (const [t, flip] of [
        [from, false],
        [to, true],
      ]) {
        const cos = Math.cos(t);
        const sin = Math.sin(t);

        let cx = 0;
        let cz = 0;
        polygon.forEach((p) => {
          cx += p.x;
          cz += p.z;
        });
        cx /= count;
        cz /= count;

        const center = positions.length / 3;
        positions.push(cx * cos - py * sin, cx * sin + py * cos, cz);

        const ring = positions.length / 3;
        for (let j = 0; j < count; j += 1) {
          const p = polygon[j];
          positions.push(p.x * cos - py * sin, p.x * sin + py * cos, p.z);
        }

        for (let j = 0; j < count; j += 1) {
          const a = ring + j;
          const b = ring + ((j + 1) % count);
          if (flip) {
            indices.push(center, b, a);
          } else {
            indices.push(center, a, b);
          }
        }
      }
    }

    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute(
      "position",
      new THREE.Float32BufferAttribute(positions, 3),
    );
    geometry.setIndex(indices);
    geometry.computeVertexNormals();
    return geometry;
  }

  function buildWorkspace() {
    disposeWorkspace();

    if (!workspaceModel) {
      return;
    }

    const { contours, py, sweep, fullTurn } = workspaceModel;

    const from = fullTurn ? 0 : sweep[0];
    const to = fullTurn ? Math.PI * 2 : sweep[1];
    const steps = Math.max(8, Math.round(((to - from) / (Math.PI * 2)) * 72));

    contours.forEach((contour) => {
      const geometry = sweepProfile(contour, py, from, to, steps);

      const shell = new THREE.Mesh(
        geometry,
        workspaceMaterial(0x59d6c9, 0.14, THREE.DoubleSide),
      );
      shell.renderOrder = 1;
      workspaceGroup.add(shell);

      const hull = new THREE.LineSegments(
        new THREE.WireframeGeometry(geometry),
        new THREE.LineBasicMaterial({
          color: 0x59d6c9,
          transparent: true,
          opacity: 0.1,
          depthWrite: false,
        }),
      );
      hull.renderOrder = 1;
      workspaceGroup.add(hull);
    });

    armRoot.add(workspaceGroup);
    workspaceBuilt = true;
  }

  // Reconstrói a área de trabalho para os limites atuais. Cada
  // arrasto de slider dispara isto, então a reconstrução é
  // adiada para um quadro: vários "input" seguidos viram uma
  // reconstrução só.
  let workspacePending = false;

  function refreshWorkspace() {
    if (workspacePending) {
      return;
    }

    workspacePending = true;

    window.requestAnimationFrame(() => {
      workspacePending = false;

      // O modelo e refeito mesmo com a visualizacao
      // desligada: ele trava o arraste do TCP.
      computeWorkspaceModel();

      if (state.showWorkspace) {
        buildWorkspace();
        workspaceGroup.visible = true;
      }
    });
  }

  // A área de trabalho é bem maior que o braço, então ao ligá-la
  // a câmera recua o necessário para caber. Só afasta, nunca
  // aproxima, para não desfazer o zoom que o usuário escolheu.
  function fitWorkspaceInView() {
    if (!workspaceBuilt) {
      return;
    }

    const box = new THREE.Box3().setFromObject(workspaceGroup);
    if (box.isEmpty()) {
      return;
    }

    const sphere = box.getBoundingSphere(new THREE.Sphere());
    const center = sphere.center.clone();

    const halfV = (camera.fov * Math.PI) / 180 / 2;
    const halfH = Math.atan(Math.tan(halfV) * camera.aspect);
    const needed = (sphere.radius / Math.sin(Math.min(halfV, halfH))) * 1.08;

    const direction = camera.position.clone().sub(controls.target).normalize();
    const current = camera.position.distanceTo(controls.target);

    if (current >= needed) {
      return;
    }

    controls.maxDistance = Math.max(controls.maxDistance, needed * 1.8);
    controls.target.copy(center);
    camera.position.copy(center.clone().add(direction.multiplyScalar(needed)));
    controls.update();
  }

  return {
    clampToWorkspace,
    computeWorkspaceModel,
    buildWorkspace,
    refreshWorkspace,
    fitWorkspaceInView,
    get workspaceGroup() {
      return workspaceGroup;
    },
    get workspaceBuilt() {
      return workspaceBuilt;
    },
    get workspaceInfo() {
      return workspaceInfo;
    },
  };
}
