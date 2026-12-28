import { BoxGeometry, Matrix4 } from 'three';
import { describe, expect, it } from 'vitest';
import { makePart, objectFromParts, translated, weld } from '../model/geometry';
import { DEFAULT_BED } from '../model/types';
import { isDirty, reducer, type EditorState } from '../state';

const cube = () => {
  const g = new BoxGeometry(10, 10, 10).toNonIndexed();
  const { positions, indices } = weld(g.getAttribute('position').array as Float32Array);
  return objectFromParts('Cube', [makePart('Cube', positions, indices)]);
};
const start: EditorState = {
  fileId: null, source: null, folderId: null, name: 'New', plates: [], plate: null, projectSettings: null,
  colors: [], bed: DEFAULT_BED, scene: { objects: [], selected: null }, past: [], future: [], saved: null,
};

describe('editor state', () => {
  it('undoes and redoes edits, and a new edit drops what was undone', () => {
    const a = cube();
    let s = reducer(start, { type: 'edit', objects: [a] });
    s = reducer(s, { type: 'edit', objects: [translated(a, 5, 0, 0)] });
    s = reducer(s, { type: 'undo' });
    expect(s.scene.objects[0]).toBe(a);
    s = reducer(s, { type: 'redo' });
    expect(s.scene.objects[0].matrix.equals(new Matrix4().makeTranslation(5, 0, 0).multiply(a.matrix))).toBe(true);
    s = reducer(reducer(s, { type: 'undo' }), { type: 'edit', objects: [] });
    expect(s.future).toEqual([]);
  });

  it('is dirty until saved, and again after an edit or a rename', () => {
    let s = reducer(start, { type: 'edit', objects: [cube()] });
    expect(isDirty(s)).toBe(true);
    s = reducer(s, { type: 'saved', saved: { objects: s.scene.objects, name: s.name, id: 1, filename: 'a.3mf' } });
    expect(isDirty(s)).toBe(false);
    expect(isDirty(reducer(s, { type: 'rename', name: 'Other' }))).toBe(true);
    expect(isDirty(reducer(s, { type: 'edit', objects: [] }))).toBe(true);
  });
});
