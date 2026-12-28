import { Matrix4, Plane, ShapeUtils, Vector2, Vector3 } from 'three';
import { dropToBed, layOnFace, objectBox, objectFromParts, transformPart, translated } from './geometry';
import { paintForPiece } from './paint';
import { isSolid, type EditorObject, type Paint, type PaintKey, type Part } from './types';

/** Triangles being collected for one side of the cut. */
class Side {
  readonly map: Int32Array;
  readonly points: number[] = [];
  readonly indices: number[] = [];
  readonly paint: Paint = {};
  private readonly from: Float32Array;

  constructor(from: Float32Array) {
    this.from = from;
    this.map = new Int32Array(from.length / 3).fill(-1);
  }

  /** Index here of a vertex of the original mesh. */
  old(v: number): number {
    if (this.map[v] < 0) {
      this.map[v] = this.points.length / 3;
      this.points.push(this.from[v * 3], this.from[v * 3 + 1], this.from[v * 3 + 2]);
    }
    return this.map[v];
  }

  point(p: Vector3): number {
    this.points.push(p.x, p.y, p.z);
    return this.points.length / 3 - 1;
  }

  triangle(a: number, b: number, c: number): void {
    if (a !== b && b !== c && a !== c) this.indices.push(a, b, c);
  }

  copyPaint(source: [PaintKey, Map<number, string>][], triangle: number, first: number, whole: boolean): void {
    for (const [key, map] of source) {
      const value = map.get(triangle);
      if (!value) continue;
      const kept = whole ? value : paintForPiece(value);
      if (!kept) continue;
      const target = (this.paint[key] ??= new Map());
      for (let t = first; t < this.indices.length / 3; t++) target.set(t, kept);
    }
  }

  toPart(part: Part): Part | null {
    if (this.indices.length === 0) return null;
    return {
      ...part,
      positions: Float32Array.from(this.points),
      indices: Uint32Array.from(this.indices),
      paint: this.paint,
    };
  }
}

/** Follow the cut's segments round into closed outlines. */
function chainLoops(segments: Map<number, number[]>): number[][] {
  const loops: number[][] = [];
  for (const start of segments.keys()) {
    while (segments.get(start)?.length) {
      const loop: number[] = [];
      let at = start;
      for (;;) {
        const next = segments.get(at)?.pop();
        if (next === undefined) break; // An open mesh: close it straight.
        loop.push(at);
        at = next;
        if (at === start) break;
      }
      if (loop.length >= 3) loops.push(loop);
    }
  }
  return loops;
}

interface Loop {
  ids: number[];
  points: Vector2[];
  area: number;
}

function contains(points: Vector2[], p: Vector2): boolean {
  let inside = false;
  for (let i = 0, j = points.length - 1; i < points.length; j = i++) {
    const a = points[i];
    const b = points[j];
    if (a.y > p.y !== b.y > p.y && p.x < ((b.x - a.x) * (p.y - a.y)) / (b.y - a.y) + a.x) inside = !inside;
  }
  return inside;
}

/**
 * Triangulate one outline with its holes. The triangulation leaves out points
 * that lie on a straight edge; they are put back, because the walls beside the
 * lid do have them and the mesh would be left with open edges.
 */
function fillOutline(outer: Loop, holes: Loop[]): [number, number, number][] {
  const rings = [outer, ...holes];
  const ids = rings.flatMap((r) => r.ids);
  const points = rings.flatMap((r) => r.points);
  const next = new Int32Array(ids.length);
  let base = 0;
  for (const ring of rings) {
    for (let i = 0; i < ring.ids.length; i++) next[base + i] = base + ((i + 1) % ring.ids.length);
    base += ring.ids.length;
  }
  const faces = ShapeUtils.triangulateShape(
    outer.points,
    holes.map((h) => h.points),
  );
  const used = new Uint8Array(ids.length);
  for (const face of faces) for (const v of face) used[v] = 1;

  const out: [number, number, number][] = [];
  for (const face of faces) {
    const a = face[0];
    let [, b, c] = face;
    const cross =
      (points[b].x - points[a].x) * (points[c].y - points[a].y) -
      (points[b].y - points[a].y) * (points[c].x - points[a].x);
    if (cross < 0) [b, c] = [c, b];
    const queue: [number, number, number][] = [[a, b, c]];
    while (queue.length) {
      const tri = queue.pop()!;
      let done = true;
      for (let e = 0; e < 3; e++) {
        const from = tri[e];
        const to = tri[(e + 1) % 3];
        const far = tri[(e + 2) % 3];
        const skipped: number[] = [];
        let v = next[from];
        while (!used[v] && v !== from) {
          skipped.push(v);
          v = next[v];
        }
        if (skipped.length === 0 || v !== to) continue;
        const run = [from, ...skipped, to];
        for (const s of skipped) used[s] = 1;
        for (let i = 0; i + 1 < run.length; i++) queue.push([run[i], run[i + 1], far]);
        done = false;
        break;
      }
      if (done) out.push([ids[tri[0]], ids[tri[1]], ids[tri[2]]]);
    }
  }
  return out;
}

/** Lids for the outlines, as triangles facing along the plane's normal. */
function fillCaps(loops: number[][], position: (id: number) => Vector3, normal: Vector3): [number, number, number][] {
  const u = Math.abs(normal.z) < 0.9 ? new Vector3(0, 0, 1) : new Vector3(1, 0, 0);
  u.cross(normal).normalize();
  const v = new Vector3().crossVectors(normal, u);
  const flat: Loop[] = [];
  for (const loop of loops) {
    const ids: number[] = [];
    const points: Vector2[] = [];
    for (const id of loop) {
      const p = position(id);
      ids.push(id);
      points.push(new Vector2(p.dot(u), p.dot(v)));
    }
    const area = ShapeUtils.area(points);
    if (Math.abs(area) > 1e-9) flat.push({ ids, points, area });
  }
  const outers = flat.filter((l) => l.area > 0).sort((a, b) => a.area - b.area);
  const holes = new Map<Loop, Loop[]>(outers.map((o) => [o, []]));
  for (const loop of flat) {
    if (loop.area > 0) continue;
    const outer = outers.find((o) => o.area >= -loop.area && contains(o.points, loop.points[0]));
    if (outer) holes.get(outer)!.push(loop);
  }
  return outers.flatMap((outer) => fillOutline(outer, holes.get(outer)!));
}

/**
 * Cut a mesh by a plane into the part on the side its normal points to
 * (``above``) and the rest (``below``), each closed with a lid.
 */
export function cutPart(part: Part, plane: Plane): { above: Part | null; below: Part | null } {
  const { positions, indices } = part;
  const count = positions.length / 3;
  const { normal } = plane;
  const distance = new Float64Array(count);
  let anyAbove = false;
  let anyBelow = false;
  for (let v = 0; v < count; v++) {
    const d =
      normal.x * positions[v * 3] + normal.y * positions[v * 3 + 1] + normal.z * positions[v * 3 + 2] + plane.constant;
    // A vertex on the plane counts as just above it, so every triangle is
    // either whole or cut in two, never touched in a corner.
    distance[v] = Math.abs(d) < 1e-5 ? 0 : d;
    if (distance[v] > 0) anyAbove = true;
    if (distance[v] < 0) anyBelow = true;
  }
  if (!anyBelow) return { above: part, below: null };
  if (!anyAbove) return { above: null, below: part };

  const above = new Side(positions);
  const below = new Side(positions);
  const paint = Object.entries(part.paint) as [PaintKey, Map<number, string>][];
  // Where the plane crosses an edge, one point shared by the triangles on
  // both sides of that edge. An edge that starts on the plane is crossed at
  // that vertex, so all of its edges share the vertex itself.
  const crossings = new Map<number, number>();
  const crossPoints: Vector3[] = [];
  const crossAbove: number[] = [];
  const crossBelow: number[] = [];
  const crossing = (up: number, down: number): number => {
    const key = distance[up] === 0 ? up : count + (up < down ? up * count + down : down * count + up);
    let id = crossings.get(key);
    if (id === undefined) {
      const t = distance[up] / (distance[up] - distance[down]);
      const a = up * 3;
      const b = down * 3;
      const p = new Vector3(
        positions[a] + (positions[b] - positions[a]) * t,
        positions[a + 1] + (positions[b + 1] - positions[a + 1]) * t,
        positions[a + 2] + (positions[b + 2] - positions[a + 2]) * t,
      );
      id = crossPoints.length;
      crossings.set(key, id);
      crossPoints.push(p);
      crossAbove.push(distance[up] === 0 ? above.old(up) : above.point(p));
      crossBelow.push(below.point(p));
    }
    return id;
  };
  const segments = new Map<number, number[]>();
  const segment = (from: number, to: number) => {
    if (from === to) return;
    const list = segments.get(from);
    if (list) list.push(to);
    else segments.set(from, [to]);
  };

  for (let i = 0; i < indices.length; i += 3) {
    let a = indices[i];
    let b = indices[i + 1];
    let c = indices[i + 2];
    const ups = Number(distance[a] >= 0) + Number(distance[b] >= 0) + Number(distance[c] >= 0);
    if (ups === 3 || ups === 0) {
      const side = ups === 3 ? above : below;
      const first = side.indices.length / 3;
      side.triangle(side.old(a), side.old(b), side.old(c));
      if (paint.length) side.copyPaint(paint, i / 3, first, true);
      continue;
    }
    // Turn the triangle so that ``a`` is the vertex alone on its side.
    const alone = ups === 1;
    while (distance[a] >= 0 !== alone) [a, b, c] = [b, c, a];
    const ab = alone ? crossing(a, b) : crossing(b, a);
    const ca = alone ? crossing(a, c) : crossing(c, a);
    const near = alone ? above : below;
    const rest = alone ? below : above;
    const nearIds = alone ? crossAbove : crossBelow;
    const restIds = alone ? crossBelow : crossAbove;
    const nearFirst = near.indices.length / 3;
    const restFirst = rest.indices.length / 3;
    near.triangle(near.old(a), nearIds[ab], nearIds[ca]);
    rest.triangle(restIds[ab], rest.old(b), rest.old(c));
    rest.triangle(restIds[ab], rest.old(c), restIds[ca]);
    if (paint.length) {
      near.copyPaint(paint, i / 3, nearFirst, false);
      rest.copyPaint(paint, i / 3, restFirst, false);
    }
    // The lid of the lower half runs along this edge the other way.
    if (alone) segment(ab, ca);
    else segment(ca, ab);
  }

  for (const [a, b, c] of fillCaps(chainLoops(segments), (id) => crossPoints[id], normal)) {
    below.triangle(crossBelow[a], crossBelow[b], crossBelow[c]);
    above.triangle(crossAbove[a], crossAbove[c], crossAbove[b]);
  }
  return { above: above.toPart(part), below: below.toPart(part) };
}

export interface CutOptions {
  keepAbove: boolean;
  keepBelow: boolean;
  /** Lay each half with its cut face on the plate. A half cut off at the top
   *  already stands as it did, and is not turned upside down. */
  layFlat: boolean;
}

/** Cut an object by a plane in plate space. The halves become objects of
 *  their own; an object the plane does not touch is returned as it is. */
export function cutObject(object: EditorObject, plane: Plane, options: CutOptions): EditorObject[] {
  const above: Part[] = [];
  const below: Part[] = [];
  for (const part of object.parts) {
    const halves = cutPart(transformPart(part, object.matrix), plane);
    if (halves.above) above.push(halves.above);
    if (halves.below) below.push(halves.below);
  }
  if (!above.some(isSolid) || !below.some(isSolid)) return [object];
  const half = (parts: Part[], suffix: string, cutFace: Vector3) => {
    const made = objectFromParts(`${object.name} ${suffix}`, parts, {
      extruder: object.extruder,
      settings: object.settings,
    });
    return options.layFlat && cutFace.z < 0.7 ? layOnFace(made, cutFace) : dropToBed(made);
  };
  const out: EditorObject[] = [];
  if (options.keepBelow) out.push(half(below, 'A', plane.normal.clone()));
  if (options.keepAbove) out.push(half(above, 'B', plane.normal.clone().negate()));
  if (out.length === 2) {
    // Both stand on the plate now, one inside the other: put them side by side.
    out[1] = translated(out[1], objectBox(out[0]).max.x + 5 - objectBox(out[1]).min.x, 0, 0);
  }
  return out;
}

/** The plane through ``point`` for a cut across ``axis``, tilted by two angles
 *  (radians) around the other two axes. */
export function cutPlane(axis: 0 | 1 | 2, point: Vector3, tilt: [number, number] = [0, 0]): Plane {
  const normal = new Vector3().setComponent(axis, 1);
  const first = new Vector3().setComponent((axis + 1) % 3, 1);
  const second = new Vector3().setComponent((axis + 2) % 3, 1);
  normal.applyMatrix4(new Matrix4().makeRotationAxis(first, tilt[0]));
  normal.applyMatrix4(new Matrix4().makeRotationAxis(second, tilt[1]));
  return new Plane().setFromNormalAndCoplanarPoint(normal.normalize(), point);
}
