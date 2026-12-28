import { expect, it, vi } from 'vitest';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import type { Print } from '../api';
import { AllocationDialog } from '../pages/AllocationDialog';

const allocation = { product_id: 4, product_name: 'Dragón', good: 2, rejected: 0, grams_override: null, grams: '68', cost_share: '1.4', unit_cost: '0.7' };
const print = { id: 3, name: 'Placa', total_grams: '85.0000', total_cost: '1.7480', is_expense: false, unallocated: false, personal_grams: '0.0000', allocations: [allocation] };
const api = vi.hoisted(() => ({ getProducts: vi.fn(() => Promise.resolve([{ id: 4, name: 'Dragón' }])), setAllocations: vi.fn() }));
vi.mock('../api', async (original) => ({ ...(await original<typeof import('../api')>()), businessApi: api }));
vi.mock('../../contexts/ToastContext', () => ({ useToast: () => ({ showToast: vi.fn() }) }));
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));

it('leaves part of a plate as personal use, never all of it', async () => {
  api.setAllocations.mockResolvedValue(print);
  render(
    <QueryClientProvider client={new QueryClient()}>
      <AllocationDialog print={print as unknown as Print} onClose={vi.fn()} onSaved={vi.fn()} />
    </QueryClientProvider>,
  );
  const personal = screen.getByLabelText(/allocation\.personal/);
  const save = screen.getByText('common.save').closest('button') as HTMLButtonElement;
  fireEvent.change(personal, { target: { value: '85' } });
  expect(save.disabled).toBe(true);
  fireEvent.change(personal, { target: { value: '17,5' } });
  expect(save.disabled).toBe(false);
  fireEvent.click(save);
  await waitFor(() => expect(api.setAllocations).toHaveBeenCalledWith(3, [{ product_id: 4, good: 2, rejected: 0, grams_override: null }], '17.5'));
});
