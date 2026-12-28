import type { Bed, EditorObject } from './model/types';
import type { PlateInfo } from './model/read3mf';

/** What undo goes back over. */
export interface Scene {
  objects: EditorObject[];
  selected: number | null;
}

export interface EditorState {
  /** Library file the plate came from, or null. */
  fileId: number | null;
  /** The file's bytes are read again to show another of its plates. */
  source: { name: string; data: ArrayBuffer } | null;
  folderId: number | null;
  name: string;
  plates: PlateInfo[];
  plate: number | null;
  projectSettings: string | null;
  colors: string[];
  bed: Bed;
  scene: Scene;
  past: Scene[];
  future: Scene[];
  /** The scene as last saved, and the library file it went to. */
  saved: { objects: EditorObject[]; name: string; id: number; filename: string } | null;
}

const MAX_UNDO = 50;

export type Action =
  | { type: 'load'; state: EditorState }
  | { type: 'edit'; objects: EditorObject[]; selected?: number | null }
  | { type: 'select'; id: number | null }
  | { type: 'rename'; name: string }
  | { type: 'add'; objects: EditorObject[]; projectSettings: string | null; colors: string[]; bed: Bed | null; name: string }
  | { type: 'saved'; saved: NonNullable<EditorState['saved']> }
  | { type: 'undo' }
  | { type: 'redo' };

/** Keep the selection only while its object is there. */
const valid = (scene: Scene): Scene =>
  scene.objects.some((o) => o.id === scene.selected) ? scene : { ...scene, selected: null };

function commit(state: EditorState, scene: Scene): EditorState {
  return { ...state, scene: valid(scene), past: [...state.past, state.scene].slice(-MAX_UNDO), future: [] };
}

export function reducer(state: EditorState, action: Action): EditorState {
  switch (action.type) {
    case 'load':
      return action.state;
    case 'edit':
      return commit(state, {
        objects: action.objects,
        selected: action.selected === undefined ? state.scene.selected : action.selected,
      });
    case 'select':
      return { ...state, scene: { ...state.scene, selected: action.id } };
    case 'rename':
      return { ...state, name: action.name };
    case 'add': {
      const next = commit(state, {
        objects: [...state.scene.objects, ...action.objects],
        selected: action.objects[0]?.id ?? null,
      });
      const first = state.scene.objects.length === 0 && state.fileId === null;
      return {
        ...next,
        name: first ? action.name : state.name,
        // One project's settings per file: the first one to come.
        ...(state.projectSettings === null && action.projectSettings !== null
          ? { projectSettings: action.projectSettings, colors: action.colors, bed: action.bed ?? state.bed }
          : {}),
      };
    }
    case 'saved':
      return { ...state, saved: action.saved };
    case 'undo': {
      const scene = state.past.at(-1);
      if (!scene) return state;
      return { ...state, scene: valid(scene), past: state.past.slice(0, -1), future: [state.scene, ...state.future] };
    }
    case 'redo': {
      const [scene, ...future] = state.future;
      if (!scene) return state;
      return { ...state, scene: valid(scene), past: [...state.past, state.scene], future };
    }
  }
}

/** Whether the plate has edits that no file has. */
export function isDirty(state: EditorState): boolean {
  const { objects } = state.scene;
  if (state.saved) return state.saved.objects !== objects || state.saved.name !== state.name;
  return state.past.length > 0 && objects.length > 0;
}
