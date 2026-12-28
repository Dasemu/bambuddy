import { describe, expect, it, vi } from 'vitest';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';

const api = vi.hoisted(() => ({
  getExpenses: vi.fn(() => Promise.resolve([{ id: 1, name: 'Correas', amount: '12.50', spent_on: '2026-12-01', category: 'part', shop: 'Tienda', spool_ref: null, notes: null }])),
  getExcludedSpools: vi.fn(() => Promise.resolve([])),
  createExpense: vi.fn(() => Promise.resolve({})),
}));
vi.mock('../api', async (original) => ({ ...(await original<typeof import('../api')>()), businessApi: api }));
vi.mock('../../contexts/ToastContext', () => ({ useToast: () => ({ showToast: vi.fn() }) }));
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));

describe('ExpensesTab', () => {
  it('lists purchases on their own day and records a new one', async () => {
    const { ExpensesTab } = await import('../pages/ExpensesTab');
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter>
          <ExpensesTab />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(await screen.findByText('Correas')).toBeTruthy();
    expect(screen.getByText('1/12/2026 · expenses.categories.part · Tienda')).toBeTruthy();

    fireEvent.click(screen.getByText('expenses.new'));
    const save = screen.getByText('common.save').closest('button')!;
    expect(save.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText('expenses.name'), { target: { value: ' Boquilla ' } });
    fireEvent.change(screen.getByLabelText('expenses.amount'), { target: { value: '9,99' } });
    fireEvent.change(screen.getByLabelText('expenses.date'), { target: { value: '2026-12-28' } });
    fireEvent.click(save);
    await waitFor(() =>
      expect(api.createExpense).toHaveBeenCalledWith({ name: 'Boquilla', amount: '9.99', spent_on: '2026-12-28', category: 'part', shop: null, notes: null }),
    );
  });
});
