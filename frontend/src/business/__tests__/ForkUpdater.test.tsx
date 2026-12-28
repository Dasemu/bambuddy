import { expect, it, vi } from 'vitest';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';

const api = vi.hoisted(() => ({
  getDeployStatus: vi.fn(() => Promise.resolve({ configured: true, installed: { tag: 'fork-1.4.0-7' } })),
  requestDeploy: vi.fn(() => Promise.resolve({ accepted: true })),
}));
vi.mock('../api', () => ({ businessApi: api }));
vi.mock('../../contexts/ToastContext', () => ({ useToast: () => ({ showToast: vi.fn() }) }));
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));

it("takes the place of upstream's updater and asks before updating", async () => {
  const { UpdaterSlot } = await vi.importActual<typeof import('../components/ForkUpdater')>('../components/ForkUpdater');
  render(
    <QueryClientProvider client={new QueryClient()}>
      <UpdaterSlot>
        <p>upstream</p>
      </UpdaterSlot>
    </QueryClientProvider>,
  );
  expect(await screen.findByText('deploy.installed')).toBeTruthy();
  expect(screen.queryByText('upstream')).toBeNull();
  fireEvent.click(screen.getByText('deploy.button'));
  expect(api.requestDeploy).not.toHaveBeenCalled();
  fireEvent.click(screen.getAllByText('deploy.button').at(-1)!);
  await waitFor(() => expect(api.requestDeploy).toHaveBeenCalledWith('main'));
});
