import { Box3, Matrix4, Quaternion, Vector3 } from 'three';
import { isSolid, newId, type Bed, type EditorObject, type Part } from './types';

export function makePart(name: string, positions: Float32Array, indices: Uint32Array, over: Partial<Part> = {}): Part {
  return { name, positions, indices, extruder: 0, subtype: 'normal_part', paint: {}, settings: [], ...over };
}

/** Join vertices at exactly the same place. An STL repeats each vertex in
 *  every triangle; cutting needs to know which triangles are neighbours. */
export function weld(positions: Float32Array, indices?: Uint32Array): { positions: Float32Array; indices: Uint32Array } {
  const count = positions.length / 3;
  // Open addressing over the coordinates: a Map of strings needs gigabytes on
  // a detailed figurine.
  let size = 1024;
  while (size < count * 2) size *= 2;
  const table = new Int32Array(size).fill(-1);
  const hashed = new Float32Array(3);
  const bits = new Int32Array(hashed.buffer);
  const remap = new Uint32Array(count);
  const out = new Float32Array(positions.length);
  let used = 0;
  for (let v = 0; v < count; v++) {
    // "+ 0" turns -0 into 0, which has other bits but is the same place.
    const x = (hashed[0] = positions[v * 3] + 0);
    const y = (hashed[1] = positions[v * 3 + 1] + 0);
    const z = (hashed[2] = positions[v * 3 + 2] + 0);
    let slot = (Math.imul(bits[0], 73856093) ^ Math.imul(bits[1], 19349663) ^ Math.imul(bits[2], 83492791)) >>> 0;
    slot = (slot ^ (slot >>> 15)) & (size - 1);
    for (;;) {
      const found = table[slot];
      if (found < 0) {
        table[slot] = used;
        out[used * 3] = x;
        out[used * 3 + 1] = y;
        out[used * 3 + 2] = z;
        remap[v] = used++;
        break;
      }
      if (out[found * 3] === x && out[found * 3 + 1] === y && out[found * 3 + 2] === z) {
        remap[v] = found;
        break;
      }
      slot = (slot + 1) & (size - 1);
    }
  }
  const newIndices = new Uint32Array(indices ? indices.length : count);
  for (let i = 0; i < newIndices.length; i++) newIndices[i] = remap[indices ? indices[i] : i];
  return { positions: out.slice(0, used * 3), indices: newIndices };
}

/** The part with ``matrix`` applied to its vertices. */
export function transformPart(part: Part, matrix: Matrix4): Part {
  const e = matrix.elements;
  const from = part.positions;
  const positions = new Float32Array(from.length);
  for (let i = 0; i < from.length; i += 3) {
    const x = from[i];
    const y = from[i + 1];
    const z = from[i + 2];
    positions[i] = e[0] * x + e[4] * y + e[8] * z + e[12];
    positions[i + 1] = e[1] * x + e[5] * y + e[9] * z + e[13];
    positions[i + 2] = e[2] * x + e[6] * y + e[10] * z + e[14];
  }
  let indices = part.indices;
  if (matrix.determinant() < 0) {
    // A mirrored mesh is inside out until its triangles turn the other way.
    indices = indices.slice();
    for (let i = 0; i < indices.length; i += 3) {
      const second = indices[i + 1];
      indices[i + 1] = indices[i + 2];
      indices[i + 2] = second;
    }
  }
  return { ...part, positions, indices };
}

export function partsBox(parts: Part[], matrix?: Matrix4): Box3 {
  const box = new Box3();
  const point = new Vector3();
  // Modifiers and negative volumes are not printed, so they don't count
  // unless there is nothing else.
  const solid = parts.filter(isSolid);
  for (const { positions } of solid.length ? solid : parts) {
    for (let i = 0; i < positions.length; i += 3) {
      point.set(positions[i], positions[i + 1], positions[i + 2]);
      if (matrix) point.applyMatrix4(matrix);
      box.expandByPoint(point);
    }
  }
  return box;
}

export const objectBox = (object: EditorObject): Box3 => partsBox(object.parts, object.matrix);

/** An object from parts already in plate space: its own space starts at the
 *  centre of its box, so it turns and scales around its middle. */
export function objectFromParts(
  name: string,
  parts: Part[],
  over: Partial<Pick<EditorObject, 'extruder' | 'settings'>> = {},
): EditorObject {
  const center = partsBox(parts).getCenter(new Vector3());
  const back = new Matrix4().makeTranslation(-center.x, -center.y, -center.z);
  return {
    id: newId(),
    name,
    extruder: over.extruder ?? 1,
    settings: over.settings ?? [],
    parts: parts.map((part) => transformPart(part, back)),
    matrix: new Matrix4().makeTranslation(center.x, center.y, center.z),
  };
}

export function translated(object: EditorObject, x: number, y: number, z: number): EditorObject {
  return { ...object, matrix: new Matrix4().makeTranslation(x, y, z).multiply(object.matrix) };
}

/** Stand the object on the plate. */
export function dropToBed(object: EditorObject): EditorObject {
  const { min } = objectBox(object);
  return Number.isFinite(min.z) && Math.abs(min.z) > 1e-6 ? translated(object, 0, 0, -min.z) : object;
}

/** Turn the object so that ``normal`` (in plate space) points down, and stand
 *  it on the plate. */
export function layOnFace(object: EditorObject, normal: Vector3): EditorObject {
  const center = objectBox(object).getCenter(new Vector3());
  const turn = new Quaternion().setFromUnitVectors(normal.clone().normalize(), new Vector3(0, 0, -1));
  const matrix = new Matrix4()
    .makeTranslation(center)
    .multiply(new Matrix4().makeRotationFromQuaternion(turn))
    .multiply(new Matrix4().makeTranslation(-center.x, -center.y, -center.z))
    .multiply(object.matrix);
  return dropToBed({ ...object, matrix });
}

/** Mirror the object across its middle, along one axis of the plate. */
export function mirrored(object: EditorObject, axis: 0 | 1 | 2): EditorObject {
  const center = objectBox(object).getCenter(new Vector3());
  const scale = new Vector3(1, 1, 1).setComponent(axis, -1);
  const matrix = new Matrix4()
    .makeTranslation(center)
    .multiply(new Matrix4().makeScale(scale.x, scale.y, scale.z))
    .multiply(new Matrix4().makeTranslation(-center.x, -center.y, -center.z))
    .multiply(object.matrix);
  return { ...object, matrix };
}

/** Turn the object around its middle, about one axis of the plate. */
export function rotated(object: EditorObject, axis: 0 | 1 | 2, degrees: number): EditorObject {
  const center = objectBox(object).getCenter(new Vector3());
  const matrix = new Matrix4()
    .makeTranslation(center)
    .multiply(new Matrix4().makeRotationAxis(new Vector3().setComponent(axis, 1), (degrees * Math.PI) / 180))
    .multiply(new Matrix4().makeTranslation(-center.x, -center.y, -center.z))
    .multiply(object.matrix);
  return dropToBed({ ...object, matrix });
}

/** Stretch the object along the plate's axes, around its middle. */
export function scaled(object: EditorObject, factors: [number, number, number]): EditorObject {
  const center = objectBox(object).getCenter(new Vector3());
  const matrix = new Matrix4()
    .makeTranslation(center)
    .multiply(new Matrix4().makeScale(...factors))
    .multiply(new Matrix4().makeTranslation(-center.x, -center.y, -center.z))
    .multiply(object.matrix);
  // Stretching a turned object slants its axes, which the handles cannot
  // show: put the change into the mesh instead.
  const [x, y, z] = [new Vector3(), new Vector3(), new Vector3()];
  matrix.extractBasis(x, y, z);
  const slanted = [x.angleTo(y), y.angleTo(z), z.angleTo(x)].some((a) => Math.abs(a - Math.PI / 2) > 1e-4);
  if (!slanted) return dropToBed({ ...object, matrix });
  const baked = objectFromParts(object.name, object.parts.map((part) => transformPart(part, matrix)), object);
  return dropToBed({ ...baked, id: object.id });
}

const GAP = 5;

/** Move the objects apart in rows, centred on the plate. Each keeps its turn
 *  and size. */
export function arrange(objects: EditorObject[], bed: Bed): EditorObject[] {
  const items = objects.map((object, index) => {
    const box = objectBox(object);
    return { object, index, box, width: box.max.x - box.min.x, depth: box.max.y - box.min.y };
  });
  const area = items.reduce((sum, i) => sum + (i.width + GAP) * (i.depth + GAP), 0);
  const limit = Math.min(bed.x, Math.max(...items.map((i) => i.width), Math.sqrt(area) * 1.1));
  const placed: { item: (typeof items)[number]; x: number; y: number }[] = [];
  let x = 0;
  let y = 0;
  let rowDepth = 0;
  let totalWidth = 0;
  for (const item of [...items].sort((a, b) => b.depth - a.depth)) {
    if (x > 0 && x + item.width > limit) {
      y += rowDepth + GAP;
      x = 0;
      rowDepth = 0;
    }
    placed.push({ item, x, y });
    totalWidth = Math.max(totalWidth, x + item.width);
    x += item.width + GAP;
    rowDepth = Math.max(rowDepth, item.depth);
  }
  const left = (bed.x - totalWidth) / 2;
  const front = (bed.y - (y + rowDepth)) / 2;
  const out = [...objects];
  for (const p of placed) {
    const { min } = p.item.box;
    out[p.item.index] = translated(p.item.object, left + p.x - min.x, front + p.y - min.y, 0);
  }
  return out;
}

/** Whether the object sticks out of the plate or its height. */
export function isOffBed(box: Box3, bed: Bed): boolean {
  const slack = 0.01;
  return (
    box.min.x < -slack ||
    box.min.y < -slack ||
    box.min.z < -slack ||
    box.max.x > bed.x + slack ||
    box.max.y > bed.y + slack ||
    box.max.z > bed.z + slack
  );
}

/** Signed volume in mm³ (positive for a mesh that faces outwards). */
export function volume({ positions: p, indices }: Pick<Part, 'positions' | 'indices'>): number {
  let sum = 0;
  for (let i = 0; i < indices.length; i += 3) {
    const a = indices[i] * 3;
    const b = indices[i + 1] * 3;
    const c = indices[i + 2] * 3;
    sum +=
      p[a] * (p[b + 1] * p[c + 2] - p[b + 2] * p[c + 1]) +
      p[a + 1] * (p[b + 2] * p[c] - p[b] * p[c + 2]) +
      p[a + 2] * (p[b] * p[c + 1] - p[b + 1] * p[c]);
  }
  return sum / 6;
}
