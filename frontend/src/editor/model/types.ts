import type { Matrix4 } from 'three';

/** Triangle attributes Bambu Studio paints with, kept as the strings the 3MF
 *  stores: colours, painted supports and painted seams. */
export const PAINT_KEYS = ['paint_color', 'paint_supports', 'paint_seam'] as const;
export type PaintKey = (typeof PAINT_KEYS)[number];
export type Paint = Partial<Record<PaintKey, Map<number, string>>>;

/** One mesh of an object. Never changed in place, so copies and undo steps
 *  can share it. */
export interface Part {
  name: string;
  /** xyz per vertex, in the object's own space. */
  positions: Float32Array;
  /** Three vertex indices per triangle. */
  indices: Uint32Array;
  /** Filament slot, from 1. 0 means the object's. */
  extruder: number;
  /** Bambu Studio's part type: normal_part, negative_part, modifier_part… */
  subtype: string;
  paint: Paint;
  /** Other settings of the part, written back as they came. */
  settings: [string, string][];
}

export interface EditorObject {
  id: number;
  name: string;
  extruder: number;
  settings: [string, string][];
  parts: Part[];
  /** Places the object on the plate: millimetres, Z up, plate corner at 0,0. */
  matrix: Matrix4;
}

export interface Bed {
  x: number;
  y: number;
  z: number;
}

export const DEFAULT_BED: Bed = { x: 256, y: 256, z: 256 };

/** What a file brings besides its objects. */
export interface ProjectInfo {
  /** Bambu Studio's project_settings.config, as text. Null for STL and STEP. */
  projectSettings: string | null;
  colors: string[];
  bed: Bed | null;
}

let nextId = 1;
export const newId = (): number => nextId++;

export function isSolid(part: Part): boolean {
  return part.subtype === 'normal_part';
}
