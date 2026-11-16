export function contoursFromGrid(
  grid,
  width,
  height,
  originX,
  stepX,
  originZ,
  stepZ,
) {
  const at = (i, j) =>
    i < 0 || j < 0 || i >= width || j >= height
      ? 0
      : grid[j * width + i]
        ? 1
        : 0;

  const segments = [];
  const key = (x, z) => `${Math.round(x * 1e5)}:${Math.round(z * 1e5)}`;

  const px = (i) => originX + i * stepX;
  const pz = (j) => originZ + j * stepZ;

  for (let j = -1; j < height; j += 1) {
    for (let i = -1; i < width; i += 1) {
      const a = at(i, j);
      const b = at(i + 1, j);
      const c = at(i + 1, j + 1);
      const d = at(i, j + 1);

      const code = a | (b << 1) | (c << 2) | (d << 3);
      if (code === 0 || code === 15) {
        continue;
      }

      // Pontos médios das quatro arestas da célula.
      const bottom = { x: px(i + 0.5), z: pz(j) };
      const right = { x: px(i + 1), z: pz(j + 0.5) };
      const top = { x: px(i + 0.5), z: pz(j + 1) };
      const left = { x: px(i), z: pz(j + 0.5) };

      const push = (from, to) => segments.push([from, to]);

      // Cada caso tem direcao propria: um caso e seu
      // COMPLEMENTO percorrem a borda em sentidos
      // opostos. Usar a mesma direcao para os dois
      // quebra a costura, e o contorno sai em pedacos.
      switch (code) {
        case 1:
          push(left, bottom);
          break;
        case 2:
          push(bottom, right);
          break;
        case 3:
          push(left, right);
          break;
        case 4:
          push(right, top);
          break;
        case 5:
          push(left, bottom);
          push(right, top);
          break;
        case 6:
          push(bottom, top);
          break;
        case 7:
          push(left, top);
          break;
        case 8:
          push(top, left);
          break;
        case 9:
          push(top, bottom);
          break;
        case 10:
          push(bottom, right);
          push(top, left);
          break;
        case 11:
          push(top, right);
          break;
        case 12:
          push(right, left);
          break;
        case 13:
          push(right, bottom);
          break;
        case 14:
          push(bottom, left);
          break;
        default:
          break;
      }
    }
  }

  // Costura os segmentos em laços fechados.
  const byStart = new Map();
  segments.forEach((segment) => {
    const k = key(segment[0].x, segment[0].z);
    if (!byStart.has(k)) {
      byStart.set(k, []);
    }
    byStart.get(k).push(segment);
  });

  const used = new Set();
  const loops = [];

  segments.forEach((segment) => {
    if (used.has(segment)) {
      return;
    }

    const loop = [segment[0]];
    let current = segment;

    for (let guard = 0; guard < 100000; guard += 1) {
      used.add(current);
      loop.push(current[1]);

      const next = (byStart.get(key(current[1].x, current[1].z)) || []).find(
        (candidate) => !used.has(candidate),
      );

      if (!next) {
        break;
      }
      current = next;
    }

    if (loop.length >= 8) {
      loops.push(loop);
    }
  });

  // Uma única passada de suavização, só para tirar a escada
  // da grade. Mais que isso — e qualquer decimação por passo
  // fixo — corta atalho nas reentrâncias e infla o contorno
  // para fora da região alcançável: medido, o erro ia a
  // 84 mm no pior caso.
  return loops
    .map((loop) => {
      const points = loop.slice(0, -1);

      return points.map((point, index) => {
        const before = points[(index - 1 + points.length) % points.length];
        const after = points[(index + 1) % points.length];
        return {
          x: (before.x + 2 * point.x + after.x) / 4,
          z: (before.z + 2 * point.z + after.z) / 4,
        };
      });
    })
    .filter((loop) => loop.length >= 6);
}
