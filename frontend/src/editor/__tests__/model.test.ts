import { BoxGeometry, Matrix4, Plane, SphereGeometry, TorusGeometry, Vector3, type BufferGeometry } from 'three';
import { describe, expect, it } from 'vitest';
import { cutObject, cutPart, cutPlane } from '../model/cut';
import {
  arrange,
  dropToBed,
  isOffBed,
  layOnFace,
  makePart,
  mirrored,
  objectBox,
  objectFromParts,
  transformPart,
  volume,
  weld,
} from '../model/geometry';
import { isEditableFile } from '../model/editable';
import { loadModel } from '../model/load';
import { asPurgeObject, isPurgeObject } from '../model/purge';
import { paintForPiece } from '../model/paint';
import { plateOrigin, read3mf } from '../model/read3mf';
import { DEFAULT_BED, type Part } from '../model/types';
import { write3mf } from '../model/write3mf';

function part(geometry: BufferGeometry, name = 'p'): Part {
  const flat = geometry.index ? geometry.toNonIndexed() : geometry;
  const welded = weld(
    // Rounded: three.js leaves its seams a rounding error open.
    Float32Array.from(flat.getAttribute('position').array, (n) => Math.round(n * 1e4) / 1e4),
  );
  return makePart(name, welded.positions, welded.indices);
}

/** Edges without exactly one neighbour running the other way. */
function openEdges({ indices }: Part): number {
  const edges = new Map<string, number>();
  for (let i = 0; i < indices.length; i += 3) {
    for (let e = 0; e < 3; e++) {
      const a = indices[i + e];
      const b = indices[i + ((e + 1) % 3)];
      edges.set(`${a},${b}`, (edges.get(`${a},${b}`) ?? 0) + 1);
    }
  }
  let open = 0;
  for (const [key, n] of edges) {
    const [a, b] = key.split(',');
    if (n !== 1 || edges.get(`${b},${a}`) !== 1) open++;
  }
  return open;
}

const z = (at: number) => new Plane().setFromNormalAndCoplanarPoint(new Vector3(0, 0, 1), new Vector3(0, 0, at));

describe('cutting', () => {
  // A tube: a torus cut across gives two rings, cut flat gives a ring with a hole.
  const shapes: [string, Part][] = [
    ['box', part(new BoxGeometry(20, 20, 20, 3, 3, 3))],
    ['sphere', part(new SphereGeometry(10, 24, 16))],
    ['torus', part(new TorusGeometry(10, 3, 16, 32))],
  ];
  const planes: [string, Plane][] = [
    ['flat', z(1.2345)],
    ['through vertices', z(0)],
    ['along a grid line', cutPlane(0, new Vector3(20 / 6, 0, 0))],
    ['across', cutPlane(0, new Vector3(0.4, 0, 0))],
    ['tilted', cutPlane(1, new Vector3(0.3, 0.1, -0.2), [0.5, -0.8])],
  ];
  for (const [shape, mesh] of shapes) {
    for (const [name, plane] of planes) {
      it(`leaves two closed halves of a ${shape}, ${name}`, () => {
        const { above, below } = cutPart(mesh, plane);
        expect(above && below).toBeTruthy();
        expect(openEdges(above!)).toBe(0);
        expect(openEdges(below!)).toBe(0);
        expect(volume(above!)).toBeGreaterThan(0);
        expect(volume(below!)).toBeGreaterThan(0);
        expect(Math.abs(volume(above!) + volume(below!) - volume(mesh))).toBeLessThan(volume(mesh) * 1e-4);
      });
    }
  }

  it('returns the mesh untouched when the plane misses it', () => {
    const box = shapes[0][1];
    expect(cutPart(box, z(50))).toEqual({ above: null, below: box });
    expect(cutPart(box, z(-10))).toEqual({ above: box, below: null });
  });

  it('closes a mesh that had a hole in it', () => {
    const box = shapes[0][1];
    const torn = { ...box, indices: box.indices.slice(3) };
    const { above, below } = cutPart(torn, z(1));
    expect(volume(above!) + volume(below!)).toBeGreaterThan(7000);
  });

  it('makes two objects standing side by side with the cut face down', () => {
    const object = dropToBed(objectFromParts('cubo', [part(new BoxGeometry(20, 20, 20))]));
    const [a, b] = cutObject(object, z(5), { keepAbove: true, keepBelow: true, layFlat: true });
    expect([a.name, b.name]).toEqual(['cubo A', 'cubo B']);
    expect(objectBox(a).max.z).toBeCloseTo(5, 4);
    expect(objectBox(b).max.z).toBeCloseTo(15, 4);
    expect(objectBox(b).min.x).toBeCloseTo(objectBox(a).max.x + 5, 3);
    expect(cutObject(object, z(5), { keepAbove: true, keepBelow: false, layFlat: false })).toHaveLength(1);
    expect(cutObject(object, z(99), { keepAbove: true, keepBelow: false, layFlat: false })).toEqual([object]);
  });

  it('leaves the lower half standing and lays sideways halves on the cut', () => {
    const object = dropToBed(objectFromParts('pieza', [part(new BoxGeometry(10, 20, 30))]));
    const [low] = cutObject(object, z(12), { keepAbove: false, keepBelow: true, layFlat: true });
    expect(low.matrix.elements[10]).toBeCloseTo(1, 6);
    const sideways = new Plane(new Vector3(1, 0, 0), -objectBox(object).getCenter(new Vector3()).x);
    for (const half of cutObject(object, sideways, { keepAbove: true, keepBelow: true, layFlat: true })) {
      expect(objectBox(half).max.z).toBeCloseTo(5, 4);
    }
  });

  it('keeps the paint of each triangle on both halves', () => {
    const box = part(new BoxGeometry(20, 20, 20));
    const all = new Map(Array.from({ length: box.indices.length / 3 }, (_, i) => [i, '8'] as const));
    const { above } = cutPart({ ...box, paint: { paint_color: all } }, z(0));
    // Everything but the new lid, which nobody painted.
    const lid = above!.indices.length / 3 - above!.paint.paint_color!.size;
    expect(lid).toBeGreaterThan(0);
    expect(new Set(above!.paint.paint_color!.values())).toEqual(new Set(['8']));
  });
});

describe('paint', () => {
  it('keeps one colour and takes the largest of several', () => {
    expect(paintForPiece('8')).toBe('8');
    expect(paintForPiece('1C')).toBe('1C');
    // Split in three (read from the end): colour 1, 2 and 2.
    expect(paintForPiece('8842')).toBe('8');
    expect(paintForPiece('zz')).toBe('');
  });
});

describe('placing', () => {
  const object = objectFromParts('caja', [part(new BoxGeometry(10, 20, 30))]);

  it('stands a face on the plate', () => {
    const laid = layOnFace(object, new Vector3(1, 0, 0));
    const box = objectBox(laid);
    expect(box.min.z).toBeCloseTo(0, 4);
    expect(box.max.z).toBeCloseTo(10, 4);
  });

  it('arranges objects apart and inside the plate', () => {
    const out = arrange([object, object, object, object].map(dropToBed), DEFAULT_BED);
    const boxes = out.map(objectBox);
    boxes.forEach((box) => expect(isOffBed(box, DEFAULT_BED)).toBe(false));
    for (let i = 0; i < 4; i++) for (let j = 0; j < i; j++) expect(boxes[i].intersectsBox(boxes[j])).toBe(false);
  });

  it('keeps a mirrored mesh facing outwards', () => {
    const flipped = mirrored(object, 0);
    expect(flipped.matrix.determinant()).toBeLessThan(0);
    expect(volume(transformPart(flipped.parts[0], flipped.matrix))).toBeCloseTo(6000, 0);
  });
});

describe('3MF', () => {
  const settings = JSON.stringify({
    filament_colour: ['#FF0000', '#00FF00'],
    printable_area: ['0x0', '180x0', '180x180', '0x180'],
    printable_height: '180',
  });

  it('brings back what it wrote: places, copies, parts, colours and settings', async () => {
    const body: Part = { ...part(new BoxGeometry(10, 10, 10), 'cuerpo'), paint: { paint_color: new Map([[3, '8']]) } };
    const eye: Part = { ...part(new SphereGeometry(2, 8, 6), 'ojo & "cía"'), extruder: 2, settings: [['wall_loops', '4']] };
    const hole: Part = { ...part(new BoxGeometry(1, 1, 1), 'hueco'), subtype: 'negative_part' };
    const first = objectFromParts('Muñeco', [body, eye, hole], { extruder: 1, settings: [['brim_type', 'no_brim']] });
    const moved = { ...first, matrix: new Matrix4().makeTranslation(50, 60, 5).multiply(new Matrix4().makeRotationZ(0.7)) };
    const data = await write3mf([first, moved], { projectSettings: settings }, new Uint8Array([1, 2]));
    const back = await read3mf(data);

    expect(back.colors).toEqual(['#FF0000', '#00FF00']);
    expect(back.bed).toEqual({ x: 180, y: 180, z: 180 });
    expect(back.projectSettings).toBe(settings);
    expect(back.objects.map((o) => o.name)).toEqual(['Muñeco', 'Muñeco']);
    const copy = back.objects[1];
    expect(copy.settings).toEqual([['brim_type', 'no_brim']]);
    expect(copy.parts.map((p) => [p.name, p.extruder, p.subtype])).toEqual([
      ['cuerpo', 0, 'normal_part'],
      ['ojo & "cía"', 2, 'normal_part'],
      ['hueco', 0, 'negative_part'],
    ]);
    expect(copy.parts[1].settings).toEqual([['wall_loops', '4']]);
    expect(copy.parts[0].paint.paint_color).toEqual(new Map([[3, '8']]));
    const [a, b] = [objectBox(copy), objectBox(moved)];
    expect(a.min.distanceTo(b.min)).toBeLessThan(1e-3);
    expect(a.max.distanceTo(b.max)).toBeLessThan(1e-3);
  });

  it('marks one copy for purging and leaves the other as it was', async () => {
    const plain = objectFromParts('Triceratops', [part(new BoxGeometry(10, 10, 10))], { settings: [['wall_loops', '3']] });
    const purge = asPurgeObject({ ...plain }, true);
    const back = await read3mf(await write3mf([plain, purge], { projectSettings: settings }, null));
    expect(back.objects.map(isPurgeObject)).toEqual([false, true]);
    expect(back.objects[1].settings).toEqual([['wall_loops', '3'], ['flush_into_objects', '1']]);
    expect(asPurgeObject(back.objects[1], false).settings).toEqual([['wall_loops', '3']]);
  });

  it('reads one plate of a project with several, moved to the origin', async () => {
    const cube = part(new BoxGeometry(10, 10, 10));
    const at = (x: number, y: number) => ({
      ...objectFromParts(`en ${x}`, [{ ...cube }]),
      matrix: new Matrix4().makeTranslation(x, y, 5),
    });
    const data = await write3mf([at(50, 50), at(216 + 90, 90)], { projectSettings: settings }, null);
    const { default: JSZip } = await import('jszip');
    const zip = await JSZip.loadAsync(data);
    const config = await zip.file('Metadata/model_settings.config')!.async('string');
    const second = config.match(/<model_instance>.*?<\/model_instance>/g)![1];
    zip.file(
      'Metadata/model_settings.config',
      config
        .replace(second, '')
        .replace('</config>', `<plate><metadata key="plater_id" value="2"/>${second}</plate></config>`),
    );
    const edited = await zip.generateAsync({ type: 'uint8array' });
    const one = await read3mf(edited);
    expect(one.plates.map((p) => p.id)).toEqual([1, 2]);
    expect(one.objects.map((o) => o.name)).toEqual(['en 50']);
    const two = await read3mf(edited, 2);
    expect(two.plate).toBe(2);
    expect(objectBox(two.objects[0]).getCenter(new Vector3()).x).toBeCloseTo(90, 3);
  });

  it('knows where Bambu Studio puts each plate', () => {
    expect(plateOrigin(0, 5, DEFAULT_BED)).toEqual({ x: 0, y: 0 });
    expect(plateOrigin(4, 5, DEFAULT_BED).x).toBeCloseTo(307.2);
    expect(plateOrigin(4, 5, DEFAULT_BED).y).toBeCloseTo(-307.2);
  });

  it('writes a plain 3MF when there is no project', async () => {
    const data = await write3mf([objectFromParts('x', [part(new BoxGeometry(1, 1, 1))])], { projectSettings: null }, null);
    const { default: JSZip } = await import('jszip');
    const zip = await JSZip.loadAsync(data);
    expect(Object.keys(zip.files).filter((f) => f.startsWith('Metadata'))).toEqual([]);
    expect((await read3mf(data)).objects).toHaveLength(1);
  });
});

describe('files', () => {
  it('opens an STL in the middle of the plate', async () => {
    const stl = `solid x\n${['0 0 0 10 0 0 0 10 0', '0 0 0 0 10 0 0 0 10', '0 0 0 0 0 10 10 0 0', '10 0 0 0 0 10 0 10 0']
      .map((t) => {
        const n = t.split(' ');
        const v = [0, 3, 6].map((i) => `vertex ${n.slice(i, i + 3).join(' ')}`).join('\n');
        return `facet normal 0 0 0\nouter loop\n${v}\nendloop\nendfacet`;
      })
      .join('\n')}\nendsolid x`;
    const data = new TextEncoder().encode(stl).buffer as ArrayBuffer;
    const { objects } = await loadModel('pieza.stl', data, DEFAULT_BED);
    expect(objects[0].name).toBe('pieza');
    expect(objects[0].parts[0].positions).toHaveLength(12);
    const box = objectBox(objects[0]);
    expect(box.min.z).toBeCloseTo(0);
    expect((box.min.x + box.max.x) / 2).toBeCloseTo(128);
  });

  it('offers only models, not sliced files', () => {
    expect(isEditableFile({ filename: 'a.STL' })).toBe(true);
    expect(isEditableFile({ filename: 'a.3mf', file_type: '3mf' })).toBe(true);
    expect(isEditableFile({ filename: 'a.gcode.3mf' })).toBe(false);
    expect(isEditableFile({ filename: 'a.3mf', file_type: 'gcode.3mf' })).toBe(false);
    expect(isEditableFile({ filename: 'a.pdf' })).toBe(false);
  });
});
