import { useEffect } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { NavLink, Navigate, Route, Routes } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { Boxes, Calculator, LayoutDashboard, Package, Printer, Receipt, ShoppingCart, SlidersHorizontal, type LucideIcon } from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { businessApi } from './api';
import { BUSINESS_NS } from './i18n/register';
import { DashboardTab } from './pages/DashboardTab';
import { ExpensesTab } from './pages/ExpensesTab';
import { PrintsTab } from './pages/PrintsTab';
import { ProductsTab } from './pages/ProductsTab';
import { QuoteTab } from './pages/QuoteTab';
import { RatesTab } from './pages/RatesTab';
import { SalesTab } from './pages/SalesTab';
import { StockTab } from './pages/StockTab';

const TABS: { path: string; icon: LucideIcon; label: string }[] = [
  { path: 'dashboard', icon: LayoutDashboard, label: 'tabs.dashboard' },
  { path: 'products', icon: Package, label: 'tabs.products' },
  { path: 'prints', icon: Printer, label: 'tabs.prints' },
  { path: 'sales', icon: ShoppingCart, label: 'tabs.sales' },
  { path: 'expenses', icon: Receipt, label: 'tabs.expenses' },
  { path: 'stock', icon: Boxes, label: 'tabs.stock' },
  { path: 'quote', icon: Calculator, label: 'tabs.quote' },
  { path: 'rates', icon: SlidersHorizontal, label: 'tabs.rates' },
];

// Absolute links: under the "business/*" splat route, relative ones resolve
// against the current tab (/business/dashboard/products) and the catch-all
// redirect then appends "dashboard" for ever.
const BASE = '/business';

/** The business module: /business/<tab>. Admin only, like its API. */
export function BusinessPage() {
  const { t } = useTranslation(BUSINESS_NS);
  const { isAdmin } = useAuth();
  const queryClient = useQueryClient();
  // Bring in new prints on opening. A failure is not shown: the Prints tab has
  // a button that does the same and reports it.
  const { mutate: syncPrints } = useMutation({
    mutationFn: businessApi.syncPrints,
    onSuccess: ({ imported }) => {
      if (imported) void queryClient.invalidateQueries({ queryKey: ['business'] });
    },
  });
  useEffect(() => {
    if (isAdmin) syncPrints();
  }, [isAdmin, syncPrints]);

  if (!isAdmin) return <div className="p-4 md:p-8 text-bambu-gray">{t('adminOnly')}</div>;

  return (
    <div className="p-4 md:p-8 space-y-4">
      <h1 className="text-2xl font-bold text-white">{t('title')}</h1>
      <nav className="flex gap-1 overflow-x-auto border-b border-bambu-dark-tertiary -mx-4 px-4 md:mx-0 md:px-0">
        {TABS.map(({ path, icon: Icon, label }) => (
          <NavLink
            key={path}
            to={`${BASE}/${path}`}
            className={({ isActive }) =>
              `flex items-center gap-2 px-3 py-2 text-sm whitespace-nowrap border-b-2 -mb-px ${
                isActive ? 'border-bambu-green text-white' : 'border-transparent text-bambu-gray hover:text-white'
              }`
            }
          >
            <Icon className="w-4 h-4" />
            {t(label)}
          </NavLink>
        ))}
      </nav>
      <Routes>
        <Route index element={<Navigate to={`${BASE}/dashboard`} replace />} />
        <Route path="dashboard" element={<DashboardTab />} />
        <Route path="products" element={<ProductsTab />} />
        <Route path="prints" element={<PrintsTab />} />
        <Route path="sales" element={<SalesTab />} />
        <Route path="expenses" element={<ExpensesTab />} />
        <Route path="stock" element={<StockTab />} />
        <Route path="quote" element={<QuoteTab />} />
        {/* Spool prices are set in the inventory. */}
        <Route path="rolls" element={<Navigate to="/inventory" replace />} />
        <Route path="rates" element={<RatesTab />} />
        <Route path="*" element={<Navigate to={`${BASE}/dashboard`} replace />} />
      </Routes>
    </div>
  );
}
