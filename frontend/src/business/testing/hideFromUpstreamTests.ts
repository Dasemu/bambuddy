/**
 * Vitest setup for the fork. Upstream's tests spell out the whole sidebar, so
 * the fork's entries are left out of the sidebar while they run; upstream's
 * tests then keep passing unchanged after every merge. The module's own tests
 * read the real list with vi.importActual (see business/__tests__/nav.test.ts).
 * Likewise, Settings keeps upstream's updater in them.
 */
import type { ReactNode } from 'react';
import { vi } from 'vitest';

vi.mock('../nav', () => ({ businessNavItems: [] }));
vi.mock('../../editor/nav', () => ({ editorNavItems: [] }));
vi.mock('../components/ForkUpdater', () => ({ UpdaterSlot: ({ children }: { children: ReactNode }) => children }));
