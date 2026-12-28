import JSZip from 'jszip';
import { Matrix4 } from 'three';
import { makePart, objectFromParts, transformPart } from './geometry';
import { PAINT_KEYS, type Bed, type EditorObject, type Paint, type Part, type ProjectInfo } from './types';

/** A growing typed array: a plain array of 20 million numbers does not fit. */
class Numbers<T extends Float32Array | Uint32Array> {
  private data: T;
  private readonly make: (n: number) => T;
  length = 0;
  constructor(make: (n: number) => T) {
    this.make = make;
    this.data = make(3072);
  }
  push3(a: number, b: number, c: number): void {
    if (this.length + 3 > this.data.length) {
      const bigger = this.make(this.data.length * 2);
      bigger.set(this.data);
      this.data = bigger;
    }
    this.data[this.length++] = a;
    this.data[this.length++] = b;
    this.data[this.length++] = c;
  }
  done(): T {
    return this.data.slice(0, this.length) as T;
  }
}

interface Mesh {
  positions: Float32Array;
  indices: Uint32Array;
  paint: Paint;
}

interface RawObject {
  name: string;
  mesh: Mesh | null;
  components: { path: string; id: string; matrix: Matrix4 }[];
}

interface ModelFile {
  objects: Map<string, RawObject>;
  items: { id: string; path: string; matrix: Matrix4 }[];
  /** Millimetres per unit of the file. */
  unit: number;
}

const UNITS: Record<string, number> = {
  micron: 0.001,
  millimeter: 1,
  centimeter: 10,
  inch: 25.4,
  foot: 304.8,
  meter: 1000,
};

const ENTITIES: Record<string, string> = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'" };

export function unescapeXml(text: string): string {
  return text.replace(/&(#x[0-9a-f]+|#\d+|\w+);/gi, (all, code: string) => {
    if (code[0] !== '#') return ENTITIES[code] ?? all;
    const point = code[1].toLowerCase() === 'x' ? Number.parseInt(code.slice(2), 16) : Number.parseInt(code.slice(1), 10);
    return point > 0 && point <= 0x10ffff ? String.fromCodePoint(point) : all;
  });
}

/** Attributes of a tag, without their namespace prefix. */
function attributes(text: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const m of text.matchAll(/([\w.:-]+)\s*=\s*(?:"([^"]*)"|'([^']*)')/g)) {
    out[m[1].slice(m[1].indexOf(':') + 1)] = unescapeXml(m[2] ?? m[3] ?? '');
  }
  return out;
}

/** 3MF writes the matrix by rows for row vectors; Matrix4 is the transpose. */
export function parseMatrix(text: string | undefined): Matrix4 {
  const matrix = new Matrix4();
  const v = text?.trim().split(/\s+/).map(Number) ?? [];
  if (v.length === 12 && v.every(Number.isFinite)) {
    matrix.set(v[0], v[3], v[6], v[9], v[1], v[4], v[7], v[10], v[2], v[5], v[8], v[11], 0, 0, 0, 1);
  }
  return matrix;
}

const pause = () => new Promise<void>((resolve) => setTimeout(resolve, 0));
const CHUNK = 4 * 1024 * 1024;

/**
 * Read one .model file. The browser's own XML parser needs several gigabytes
 * for a detailed model, so the file is read tag by tag in pieces, with a pause
 * between them that keeps the page alive.
 */
async function readModel(bytes: Uint8Array, ownPath: string): Promise<ModelFile> {
  const file: ModelFile = { objects: new Map(), items: [], unit: 1 };
  const decoder = new TextDecoder();
  let object: RawObject | null = null;
  let vertices = new Numbers<Float32Array>((n) => new Float32Array(n));
  let triangles = new Numbers<Uint32Array>((n) => new Uint32Array(n));
  let paint: Paint = {};
  let rest = '';

  const tag = (closing: boolean, name: string, text: string) => {
    if (closing) {
      if (name === 'mesh' && object) {
        object.mesh = { positions: vertices.done(), indices: triangles.done(), paint };
        vertices = new Numbers((n) => new Float32Array(n));
        triangles = new Numbers((n) => new Uint32Array(n));
        paint = {};
      } else if (name === 'object') object = null;
      return;
    }
    const a = attributes(text);
    if (name === 'vertex') vertices.push3(Number(a.x), Number(a.y), Number(a.z));
    else if (name === 'triangle') {
      const at = triangles.length / 3;
      triangles.push3(Number(a.v1), Number(a.v2), Number(a.v3));
      for (const key of PAINT_KEYS) {
        // PrusaSlicer's name for painted colours.
        const value = a[key] || (key === 'paint_color' ? a.mmu_segmentation : '');
        if (value) (paint[key] ??= new Map()).set(at, value);
      }
    } else if (name === 'object') {
      object = { name: a.name ?? '', mesh: null, components: [] };
      if (a.id) file.objects.set(a.id, object);
    } else if (name === 'component') {
      object?.components.push({ path: a.path ?? ownPath, id: a.objectid, matrix: parseMatrix(a.transform) });
    } else if (name === 'item') {
      file.items.push({ id: a.objectid, path: a.path ?? ownPath, matrix: parseMatrix(a.transform) });
    } else if (name === 'model') file.unit = UNITS[a.unit] ?? 1;
  };

  // The two tags that make up nearly all of a file, matched directly.
  const quick =
    /<vertex\s+x="([^"]*)"\s+y="([^"]*)"\s+z="([^"]*)"\s*\/>|<triangle\s+v1="(\d+)"\s+v2="(\d+)"\s+v3="(\d+)"\s*\/>|<(\/?)(?:[\w-]+:)?([\w-]+)((?:[^>"']|"[^"]*"|'[^']*')*)>/g;
  for (let at = 0; at < bytes.length || rest; at += CHUNK) {
    const last = at + CHUNK >= bytes.length;
    const text = rest + decoder.decode(bytes.subarray(at, at + CHUNK), { stream: !last });
    const end = last ? text.length : text.lastIndexOf('<');
    quick.lastIndex = 0;
    const part = end < 0 ? '' : text.slice(0, end);
    for (let m = quick.exec(part); m; m = quick.exec(part)) {
      if (m[1] !== undefined) vertices.push3(Number(m[1]), Number(m[2]), Number(m[3]));
      else if (m[4] !== undefined) triangles.push3(Number(m[4]), Number(m[5]), Number(m[6]));
      else tag(m[7] === '/', m[8], m[9]);
    }
    rest = last ? '' : text.slice(Math.max(end, 0));
    if (last) break;
    await pause();
  }
  return file;
}

// --- Bambu Studio's settings files -------------------------------------------

interface PartConfig {
  name: string;
  extruder: number;
  subtype: string;
  settings: [string, string][];
}
interface ObjectConfig {
  name: string;
  extruder: number;
  settings: [string, string][];
  parts: Map<string, PartConfig>;
}
export interface PlateInfo {
  id: number;
  name: string;
  /** "object id:instance number" of what stands on it. */
  members: Set<string>;
}

// Written from what the editor knows, or no longer true after an edit.
const OWN_KEYS = new Set(['name', 'extruder', 'matrix', 'module']);
const isOwnKey = (key: string) => OWN_KEYS.has(key) || key.startsWith('source_') || key.startsWith('text_');

function metadata(element: Element): [string, string][] {
  return Array.from(element.children)
    .filter((c) => c.tagName === 'metadata' && c.getAttribute('key'))
    .map((c) => [c.getAttribute('key')!, c.getAttribute('value') ?? '']);
}

function parseModelSettings(text: string): { objects: Map<string, ObjectConfig>; plates: PlateInfo[] } {
  const objects = new Map<string, ObjectConfig>();
  const plates: PlateInfo[] = [];
  const root = new DOMParser().parseFromString(text, 'application/xml').documentElement;
  for (const element of Array.from(root?.children ?? [])) {
    const pairs = metadata(element);
    const values = new Map(pairs);
    if (element.tagName === 'object') {
      const parts = new Map<string, PartConfig>();
      for (const child of Array.from(element.children)) {
        if (child.tagName !== 'part') continue;
        const own = metadata(child);
        const partValues = new Map(own);
        parts.set(child.getAttribute('id') ?? '', {
          name: partValues.get('name') ?? '',
          extruder: Number(partValues.get('extruder')) || 0,
          subtype: child.getAttribute('subtype') || 'normal_part',
          settings: own.filter(([key]) => !isOwnKey(key)),
        });
      }
      objects.set(element.getAttribute('id') ?? '', {
        name: values.get('name') ?? '',
        extruder: Number(values.get('extruder')) || 1,
        settings: pairs.filter(([key]) => !isOwnKey(key)),
        parts,
      });
    } else if (element.tagName === 'plate') {
      const members = new Set<string>();
      for (const child of Array.from(element.children)) {
        if (child.tagName !== 'model_instance') continue;
        const own = new Map(metadata(child));
        members.add(`${own.get('object_id')}:${own.get('instance_id') ?? 0}`);
      }
      plates.push({
        id: Number(values.get('plater_id')) || plates.length + 1,
        name: values.get('plater_name') ?? '',
        members,
      });
    }
  }
  return { objects, plates };
}

function parseProject(text: string): { colors: string[]; bed: Bed | null } {
  try {
    const project = JSON.parse(text) as Record<string, unknown>;
    const colors = Array.isArray(project.filament_colour) ? project.filament_colour.map(String) : [];
    const area = Array.isArray(project.printable_area)
      ? project.printable_area.map((p) => String(p).split('x').map(Number))
      : [];
    const x = Math.max(...area.map((p) => p[0]));
    const y = Math.max(...area.map((p) => p[1]));
    const z = Number(project.printable_height);
    return { colors, bed: x > 0 && y > 0 && Number.isFinite(x + y) ? { x, y, z: z > 0 ? z : 256 } : null };
  } catch {
    return { colors: [], bed: null };
  }
}

/** Bambu Studio lays its plates out in a grid, one plate and a fifth apart. */
export function plateOrigin(index: number, count: number, bed: Bed): { x: number; y: number } {
  const columns = Math.ceil(Math.sqrt(count));
  return { x: (index % columns) * bed.x * 1.2, y: -Math.floor(index / columns) * bed.y * 1.2 || 0 };
}

// --- The whole file ----------------------------------------------------------

export interface Read3mf extends ProjectInfo {
  plates: PlateInfo[];
  /** The plate read, or null when the file has only one. */
  plate: number | null;
  objects: EditorObject[];
}

/** Read the objects of one plate of a 3MF (the first by default). */
export async function read3mf(data: ArrayBuffer | Uint8Array, plateId?: number): Promise<Read3mf> {
  const zip = await JSZip.loadAsync(data);
  const find = (path: string) => {
    const wanted = path.replace(/^\//, '');
    return zip.file(wanted) ?? Object.values(zip.files).find((f) => f.name.toLowerCase() === wanted.toLowerCase());
  };
  const files = new Map<string, Promise<ModelFile | null>>();
  const load = (path: string): Promise<ModelFile | null> => {
    let loading = files.get(path);
    if (!loading) {
      loading = (async () => {
        const entry = find(path);
        return entry ? readModel(await entry.async('uint8array'), path) : null;
      })();
      files.set(path, loading);
    }
    return loading;
  };

  const rels = await find('_rels/.rels')?.async('string');
  const target = rels?.match(/<Relationship\b[^>]*3dmodel"[^>]*>/g)?.map((r) => attributes(r).Target)[0];
  const rootPath = target && find(target) ? target : '/3D/3dmodel.model';
  const root = await load(rootPath);
  if (!root) throw new Error('no-model');

  const config = parseModelSettings((await find('Metadata/model_settings.config')?.async('string')) ?? '<config/>');
  const projectSettings = (await find('Metadata/project_settings.config')?.async('string')) ?? null;
  const { colors, bed } = projectSettings ? parseProject(projectSettings) : { colors: [], bed: null };

  const several = config.plates.length > 1;
  const plateIndex = several ? Math.max(0, config.plates.findIndex((p) => p.id === plateId)) : 0;
  const plate = several ? config.plates[plateIndex] : null;
  const origin = plate ? plateOrigin(plateIndex, config.plates.length, bed ?? { x: 256, y: 256, z: 256 }) : { x: 0, y: 0 };
  const toPlate = new Matrix4().makeTranslation(-origin.x, -origin.y, 0);
  const toMm = new Matrix4().makeScale(root.unit, root.unit, root.unit);

  const collect = async (path: string, id: string, matrix: Matrix4, object: ObjectConfig | undefined, depth: number) => {
    const out: Part[] = [];
    const raw = (await load(path))?.objects.get(id);
    if (!raw || depth > 8) return out;
    if (raw.mesh && raw.mesh.indices.length) {
      const own = object?.parts.get(id);
      const part = makePart(own?.name || raw.name, raw.mesh.positions, raw.mesh.indices, {
        paint: raw.mesh.paint,
        extruder: own?.extruder ?? 0,
        subtype: own?.subtype ?? 'normal_part',
        settings: own?.settings ?? [],
      });
      out.push(transformPart(part, matrix));
    }
    for (const component of raw.components) {
      const inner = new Matrix4().multiplyMatrices(matrix, component.matrix);
      out.push(...(await collect(component.path, component.id, inner, object, depth + 1)));
    }
    return out;
  };

  const objects: EditorObject[] = [];
  const instances = new Map<string, number>();
  const items = root.items.length
    ? root.items
    : [...root.objects.keys()].map((id) => ({ id, path: rootPath, matrix: new Matrix4() }));
  for (const item of items) {
    const instance = instances.get(item.id) ?? 0;
    instances.set(item.id, instance + 1);
    if (plate && !plate.members.has(`${item.id}:${instance}`)) continue;
    const object = config.objects.get(item.id);
    const matrix = toPlate.clone().multiply(toMm).multiply(item.matrix);
    const parts = await collect(item.path, item.id, matrix, object, 0);
    if (!parts.length) continue;
    const name = object?.name || root.objects.get(item.id)?.name || parts[0].name || `${objects.length + 1}`;
    objects.push(objectFromParts(name, parts, { extruder: object?.extruder ?? 1, settings: object?.settings ?? [] }));
  }
  return { projectSettings, colors, bed, plates: several ? config.plates : [], plate: plate?.id ?? null, objects };
}
