import { describe, expect, it, vi } from 'vitest';

describe('editor nav', () => {
  it('adds one sidebar entry for /editor', async () => {
    const { editorNavItems } = await vi.importActual<typeof import('../nav')>('../nav');
    expect(editorNavItems).toEqual([expect.objectContaining({ id: 'editor', to: '/editor', labelKey: 'editor:nav' })]);
  });
});
