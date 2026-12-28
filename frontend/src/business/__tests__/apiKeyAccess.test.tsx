/** API Keys tab: a key's permissions can be edited, those of the business module included. */
import '@testing-library/jest-dom/vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { server } from '../../__tests__/mocks/server';
import { render } from '../../__tests__/utils';
import { setAuthToken } from '../../api/client';
import { SettingsPage } from '../../pages/SettingsPage';

const key = {
  id: 7, name: 'Asistente', key_prefix: 'bb_abcde...', user_id: 1,
  can_queue: true, can_control_printer: false, can_read_status: true, can_manage_library: true,
  can_manage_inventory: true, can_manage_maintenance: true, can_manage_archives: true, can_manage_projects: true,
  can_access_cloud: false, can_update_energy_cost: false, can_send_notifications: false,
  printer_ids: null, enabled: true, last_used: null, created_at: '2026-01-01T00:00:00Z', expires_at: null,
};

let patches: unknown[];
let grants: { id: string; body: unknown }[];

function serve({ admin = true, permissions = ['settings:read', 'api_keys:read', 'api_keys:update'], apiKey = key } = {}) {
  server.use(
    http.get('/api/v1/settings/', () => HttpResponse.json({ currency: 'EUR', check_updates: false })),
    http.get('/api/v1/printers/', () => HttpResponse.json([])),
    http.get('/api/v1/smart-plugs/', () => HttpResponse.json([])),
    http.get('/api/v1/notifications/', () => HttpResponse.json([])),
    http.get('/api/v1/external-links/', () => HttpResponse.json([])),
    http.get('/api/v1/virtual-printer/status', () => HttpResponse.json({ running: false })),
    http.get('/api/v1/auth/status', () => HttpResponse.json({ auth_enabled: true, requires_setup: false })),
    http.get('/api/v1/auth/me', () => HttpResponse.json({
      id: 1, username: 'u', role: admin ? 'admin' : 'user', is_active: true, is_admin: admin, groups: [], permissions,
      created_at: '2026-01-01T00:00:00Z',
    })),
    http.get('/api/v1/api-keys/', () => HttpResponse.json([apiKey])),
    http.post('/api/v1/api-keys/', () => HttpResponse.json({ ...key, id: 8, key: 'bb_full' })),
    http.patch('/api/v1/api-keys/7', async ({ request }) => {
      patches.push(await request.json());
      return HttpResponse.json(key);
    }),
    http.get('/api/v1/business/api-keys/access', () =>
      HttpResponse.json([{ api_key_id: 7, can_read: true, can_manage: false }])),
    http.put('/api/v1/business/api-keys/:id/access', async ({ request, params }) => {
      grants.push({ id: String(params.id), body: await request.json() });
      return HttpResponse.json({});
    }),
  );
}

async function openTab() {
  window.history.replaceState({}, '', '/?tab=apikeys');
  render(<SettingsPage />);
  await screen.findByText('Asistente');
  return userEvent.setup();
}

async function openDialog(user: ReturnType<typeof userEvent.setup>) {
  const button = await screen.findByRole('button', { name: 'Edit permissions' });
  await waitFor(() => expect(button).toBeEnabled());
  await user.click(button);
  return within(await screen.findByRole('dialog'));
}

beforeEach(() => {
  vi.mocked(localStorage.getItem).mockReset();
  localStorage.clear();
  setAuthToken('test-token');
  patches = [];
  grants = [];
});

describe('API key permissions', () => {
  it('saves only what changed', async () => {
    serve();
    const user = await openTab();
    expect(await screen.findByText('Business (read only)')).toBeInTheDocument();
    const dialog = await openDialog(user);
    expect(dialog.getAllByRole('checkbox')).toHaveLength(13);
    await user.click(dialog.getByRole('checkbox', { name: /^Control Printer/i }));
    await user.click(dialog.getByRole('checkbox', { name: /^Manage the business/ }));
    await user.click(dialog.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(patches).toEqual([{ can_control_printer: true }]);
    expect(grants).toEqual([{ id: '7', body: { can_read: true, can_manage: true } }]);
  });

  it('takes managing away together with viewing', async () => {
    serve();
    const user = await openTab();
    const dialog = await openDialog(user);
    await user.click(dialog.getByRole('checkbox', { name: /^Manage the business/ }));
    await user.click(dialog.getByRole('checkbox', { name: /^View the business/ }));
    await user.click(dialog.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(grants).toEqual([{ id: '7', body: { can_read: false, can_manage: false } }]));
    expect(patches).toEqual([]);
  });

  it('leaves the business out for someone who is not an administrator', async () => {
    serve({ admin: false });
    const user = await openTab();
    const dialog = await openDialog(user);
    expect(dialog.getAllByRole('checkbox')).toHaveLength(11);
    expect(screen.queryByText('Business (read only)')).not.toBeInTheDocument();
  });

  it('has no edit button without the permission', async () => {
    serve({ admin: false, permissions: ['settings:read', 'api_keys:read'] });
    await openTab();
    expect(screen.queryByRole('button', { name: 'Edit permissions' })).not.toBeInTheDocument();
  });

  it('does not offer cloud access to a key without an owner', async () => {
    serve({ apiKey: { ...key, user_id: null as unknown as number } });
    const user = await openTab();
    const dialog = await openDialog(user);
    expect(dialog.getByRole('checkbox', { name: /cloud access/i })).toBeDisabled();
  });

  it('gives a new key the access ticked in the form', async () => {
    serve({ permissions: ['settings:read', 'api_keys:read', 'api_keys:create', 'api_keys:update'] });
    const user = await openTab();
    await user.click(screen.getByRole('button', { name: /^Create Key$/i }));
    await user.click(screen.getByRole('checkbox', { name: /^View the business/ }));
    const create = screen.getAllByRole('button', { name: /^Create Key$/i });
    await user.click(create[create.length - 1]);
    await waitFor(() => expect(grants).toEqual([{ id: '8', body: { can_read: true, can_manage: false } }]));
    expect(await screen.findByText('bb_full')).toBeInTheDocument();
  });
});
