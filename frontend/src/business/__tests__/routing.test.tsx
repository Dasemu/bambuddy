import { describe, expect, it, vi } from 'vitest';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';

const api = vi.hoisted(() => ({ syncPrints: vi.fn(() => Promise.resolve({ imported: 0, settling: [] })) }));
vi.mock('../api', () => ({ businessApi: api }));
vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => ({ isAdmin: true }) }));
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
for (const [file, name] of [
  ['DashboardTab', 'DashboardTab'],
  ['ProductsTab', 'ProductsTab'],
  ['PrintsTab', 'PrintsTab'],
  ['SalesTab', 'SalesTab'],
  ['ExpensesTab', 'ExpensesTab'],
  ['StockTab', 'StockTab'],
  ['QuoteTab', 'QuoteTab'],
  ['RatesTab', 'RatesTab'],
]) {
  vi.doMock(`../pages/${file}`, () => ({ [name]: () => <div data-testid="tab">{name}</div> }));
}

function Where() {
  return <div data-testid="path">{useLocation().pathname}</div>;
}

async function renderAt(path: string) {
  const { BusinessPage } = await import('../BusinessPage');
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="business/*" element={<BusinessPage />} />
          <Route path="*" element={null} />
        </Routes>
        <Where />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('business tabs', () => {
  it('opens the dashboard first', async () => {
    await renderAt('/business');
    expect(screen.getByTestId('path').textContent).toBe('/business/dashboard');
    expect(screen.getByTestId('tab').textContent).toBe('DashboardTab');
  });

  it('switches tabs without nesting the path', async () => {
    await renderAt('/business/dashboard');
    fireEvent.click(screen.getByText('tabs.products'));
    expect(screen.getByTestId('path').textContent).toBe('/business/products');
    expect(screen.getByTestId('tab').textContent).toBe('ProductsTab');
    fireEvent.click(screen.getByText('tabs.rates'));
    expect(screen.getByTestId('path').textContent).toBe('/business/rates');
    expect(screen.getByTestId('tab').textContent).toBe('RatesTab');
  });

  it('copies new prints once on opening, not on every tab', async () => {
    api.syncPrints.mockClear();
    await renderAt('/business/dashboard');
    fireEvent.click(screen.getByText('tabs.products'));
    await waitFor(() => expect(api.syncPrints).toHaveBeenCalledTimes(1));
  });

  it('sends the old rolls tab to the inventory', async () => {
    await renderAt('/business/rolls');
    expect(screen.getByTestId('path').textContent).toBe('/inventory');
  });

  it('sends unknown tabs to the dashboard', async () => {
    await renderAt('/business/nope/deeper');
    expect(screen.getByTestId('path').textContent).toBe('/business/dashboard');
  });
});
