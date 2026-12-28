import { expect, it, vi } from 'vitest';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';

const settling = {
  print_log_entry_id: 7,
  name: 'Tanda A ×18',
  status: 'completed',
  started_at: '2026-12-28T13:21:28',
  duration_seconds: 33477,
  total_grams: '230.3000',
  ready_at: '2026-12-28T22:54:25',
};
const api = vi.hoisted(() => ({
  getPrints: vi.fn(() => Promise.resolve([])),
  syncPrints: vi.fn(),
  importPrints: vi.fn(() => Promise.resolve({ imported: 1, prints: [] })),
}));
vi.mock('../api', async (original) => ({ ...(await original<typeof import('../api')>()), businessApi: api }));
vi.mock('../../contexts/ToastContext', () => ({ useToast: () => ({ showToast: vi.fn() }) }));
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));

it('shows a print that just ended until it is copied', async () => {
  api.syncPrints.mockResolvedValueOnce({ imported: 0, settling: [settling] }).mockResolvedValue({ imported: 0, settling: [] });
  const { PrintsTab } = await import('../pages/PrintsTab');
  render(
    <QueryClientProvider client={new QueryClient()}>
      <PrintsTab />
    </QueryClientProvider>,
  );
  expect(await screen.findByText('Tanda A ×18')).toBeTruthy();
  expect(screen.getByText('prints.settling')).toBeTruthy();
  expect(screen.queryByText('prints.empty')).toBeNull();

  fireEvent.click(screen.getByText('prints.import'));
  await waitFor(() => expect(screen.queryByText('Tanda A ×18')).toBeNull());
});
