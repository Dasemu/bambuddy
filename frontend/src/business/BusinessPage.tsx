import { NavLink, Navigate, Route, Routes } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { Calculator, Disc3, Package, Printer, SlidersHorizontal, type LucideIcon } from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { BUSINESS_NS } from './i18n/register';
import { PrintsTab } from './pages/PrintsTab';
import { ProductsTab } from './pages/ProductsTab';
import { QuoteTab } from './pages/QuoteTab';
import { RatesTab } from './pages/RatesTab';
import { RollsTab } from './pages/RollsTab';

const TABS: { path: string; icon: LucideIcon; label: string }[] = [
  { path: 'products', icon: Package, label: 'tabs.products' },
  { path: 'prints', icon: Printer, label: 'tabs.prints' },
  { path: 'quote', icon: Calculator, label: 'tabs.quote' },
  { path: 'rolls', icon: Disc3, label: 'tabs.rolls' },
  { path: 'rates', icon: SlidersHorizontal, label: 'tabs.rates' },
];

/** The business module: /business/<tab>. Admin only, like its API. */
export function BusinessPage() {
  const { t } = useTranslation(BUSINESS_NS);
  const { isAdmin } = useAuth();

  if (!isAdmin) return <div className="p-4 md:p-8 text-bambu-gray">{t('adminOnly')}</div>;

  return (
    <div className="p-4 md:p-8 space-y-4">
      <h1 className="text-2xl font-bold text-white">{t('title')}</h1>
      <nav className="flex gap-1 overflow-x-auto border-b border-bambu-dark-tertiary -mx-4 px-4 md:mx-0 md:px-0">
        {TABS.map(({ path, icon: Icon, label }) => (
          <NavLink
            key={path}
            to={path}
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
        <Route index element={<Navigate to="products" replace />} />
        <Route path="products" element={<ProductsTab />} />
        <Route path="prints" element={<PrintsTab />} />
        <Route path="quote" element={<QuoteTab />} />
        <Route path="rolls" element={<RollsTab />} />
        <Route path="rates" element={<RatesTab />} />
        <Route path="*" element={<Navigate to="products" replace />} />
      </Routes>
    </div>
  );
}
