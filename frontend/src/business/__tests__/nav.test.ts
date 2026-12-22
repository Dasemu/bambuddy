import { describe, expect, it, vi } from 'vitest';

describe('business nav', () => {
  it('adds one sidebar entry for /business', async () => {
    const { businessNavItems } = await vi.importActual<typeof import('../nav')>('../nav');
    expect(businessNavItems).toEqual([expect.objectContaining({ id: 'business', to: '/business', labelKey: 'business:nav' })]);
  });
});
