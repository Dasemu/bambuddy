import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Download } from 'lucide-react';
import { Bar, BarChart, CartesianGrid, ComposedChart, Legend, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { Button } from '../../components/Button';
import { Card } from '../../components/Card';
import { useToast } from '../../contexts/ToastContext';
import { businessApi, EXPORT_DATASETS, type ExportDataset, type MonthFigures } from '../api';
import { inputClass } from '../components/fields';
import { formatDecimal, formatEur, formatMonth, formatPct, monthsBack } from '../format';
import { BUSINESS_NS } from '../i18n/register';

const PERIODS = [1, 3, 6, 12, 24];
const AXIS = { stroke: '#9ca3af', tick: { fontSize: 12 } };
const TOOLTIP = { contentStyle: { backgroundColor: '#2d2d2d', border: '1px solid #3d3d3d', borderRadius: '8px' } };

/** Monthly business figures for a period, with charts, top products and CSV export. */
export function DashboardTab() {
  const { t } = useTranslation(BUSINESS_NS);
  const { showToast } = useToast();
  const [months, setMonths] = useState(12);
  const [style, setStyle] = useState<'excel' | 'standard'>('excel');
  const { first, last } = monthsBack(months);
  const board = useQuery({ queryKey: ['business', 'dashboard', first, last], queryFn: () => businessApi.getDashboard(first, last) });

  const download = (dataset: ExportDataset) =>
    businessApi
      .downloadCsv(dataset, first, last, style)
      .catch((e: Error) => showToast(t('common.error', { message: e.message }), 'error'));

  const data = board.data;
  const totals = data?.totals;
  // Chart values are display-only; every figure is computed by the backend.
  const rows = (data?.months ?? []).map((m: MonthFigures) => ({
    label: formatMonth(m.month),
    revenue: Number(m.revenue),
    costs: Number(m.fees) + Number(m.purchases),
    profit: Number(m.net_profit),
    grams: Number(m.filament_grams) - Number(m.failed_grams),
    failed: Number(m.failed_grams),
  }));
  const eur = (v: number) => formatEur(String(v));
  const kg = (grams: string) => `${formatDecimal(String(Number(grams) / 1000), 2)} kg`;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <label className="text-sm text-bambu-gray-light" htmlFor="biz-period">
          {t('dashboard.period')}
        </label>
        <select id="biz-period" className={`${inputClass} w-auto`} value={months} onChange={(e) => setMonths(Number(e.target.value))}>
          {PERIODS.map((n) => (
            <option key={n} value={n}>
              {t('dashboard.months', { count: n })}
            </option>
          ))}
        </select>
      </div>

      {board.isLoading && <p className="text-bambu-gray">{t('common.loading')}</p>}
      {totals && (
        <>
          <div className="grid gap-3 grid-cols-2 lg:grid-cols-5">
            <Kpi label={t('dashboard.revenue')} value={formatEur(totals.revenue)} />
            <Kpi label={t('dashboard.purchases')} value={formatEur(totals.purchases)} />
            <Kpi
              label={t('dashboard.netProfit')}
              value={formatEur(totals.net_profit)}
              tone={Number(totals.net_profit) < 0 ? 'bad' : 'good'}
            />
            <Kpi label={t('dashboard.grossProfit')} value={formatEur(totals.gross_profit)} />
            <Kpi label={t('dashboard.productionCost')} value={formatEur(totals.production_cost)} />
            <Kpi label={t('dashboard.failureExpense')} value={formatEur(totals.failure_expense)} />
            <Kpi
              label={t('dashboard.filament')}
              value={kg(totals.filament_grams)}
              sub={
                Number(totals.personal_grams) > 0
                  ? t('dashboard.personal', { amount: kg(totals.personal_grams), cost: formatEur(totals.personal_cost) })
                  : undefined
              }
            />
            <Kpi label={t('dashboard.failureRate')} value={formatPct(totals.failure_rate)} sub={`${totals.failed_prints} / ${totals.prints}`} />
            <Kpi label={t('dashboard.unitsSold')} value={String(totals.units_sold)} />
            <Kpi label={t('dashboard.piecesGood')} value={String(totals.pieces_good)} />
          </div>
          <p className="text-xs text-bambu-gray">
            {t('dashboard.help')} {t('dashboard.timezone', { zone: data.timezone })}
          </p>

          <Card className="p-4">
            <h3 className="font-semibold text-white mb-3">{t('dashboard.moneyChart')}</h3>
            <ResponsiveContainer width="100%" height={260}>
              <ComposedChart data={rows}>
                <CartesianGrid strokeDasharray="3 3" stroke="#3d3d3d" />
                <XAxis dataKey="label" {...AXIS} interval="preserveStartEnd" />
                <YAxis {...AXIS} width={48} />
                <Tooltip {...TOOLTIP} formatter={(v) => eur(Number(v))} />
                <Legend />
                <Bar dataKey="revenue" name={t('dashboard.revenue')} fill="#00ae42" radius={[4, 4, 0, 0]} />
                <Bar dataKey="costs" name={t('dashboard.purchases')} fill="#6b7280" radius={[4, 4, 0, 0]} />
                <Line dataKey="profit" name={t('dashboard.netProfit')} stroke="#f59e0b" strokeWidth={2} dot={false} />
              </ComposedChart>
            </ResponsiveContainer>
          </Card>

          <Card className="p-4">
            <h3 className="font-semibold text-white mb-3">{t('dashboard.filamentChart')}</h3>
            <ResponsiveContainer width="100%" height={220}>
              <BarChart data={rows}>
                <CartesianGrid strokeDasharray="3 3" stroke="#3d3d3d" />
                <XAxis dataKey="label" {...AXIS} interval="preserveStartEnd" />
                <YAxis {...AXIS} width={48} />
                <Tooltip {...TOOLTIP} formatter={(v) => `${formatDecimal(String(v), 0)} g`} />
                <Legend />
                <Bar dataKey="grams" stackId="g" name={t('dashboard.filament')} fill="#00ae42" />
                <Bar dataKey="failed" stackId="g" name={t('dashboard.failedFilament')} fill="#ef4444" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </Card>

          <div className="grid gap-4 lg:grid-cols-2">
            <Card className="p-4">
              <h3 className="font-semibold text-white mb-2">{t('dashboard.topProducts')}</h3>
              {data.top_products.length === 0 ? (
                <p className="text-sm text-bambu-gray">{t('dashboard.noTop')}</p>
              ) : (
                <table className="w-full text-sm">
                  <thead className="text-bambu-gray text-left">
                    <tr>
                      <th className="py-1 font-normal">{t('dashboard.product')}</th>
                      <th className="py-1 pl-3 font-normal text-right">{t('dashboard.unitsSold')}</th>
                      <th className="py-1 pl-3 font-normal text-right">{t('dashboard.revenue')}</th>
                      <th className="py-1 pl-3 font-normal text-right">{t('dashboard.profit')}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-bambu-dark-tertiary text-bambu-gray-light">
                    {data.top_products.map((p) => (
                      <tr key={p.product_id}>
                        <td className="py-1.5 text-white">{p.name}</td>
                        <td className="py-1.5 pl-3 text-right tabular-nums whitespace-nowrap">{p.units_sold}</td>
                        <td className="py-1.5 pl-3 text-right tabular-nums whitespace-nowrap">{formatEur(p.revenue)}</td>
                        <td className="py-1.5 pl-3 text-right tabular-nums whitespace-nowrap">{formatEur(p.profit)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Card>

            <Card className="p-4 space-y-3">
              <h3 className="font-semibold text-white">{t('dashboard.export')}</h3>
              <p className="text-xs text-bambu-gray">{t('dashboard.exportHelp')}</p>
              <select className={inputClass} value={style} onChange={(e) => setStyle(e.target.value as 'excel' | 'standard')}>
                <option value="excel">{t('dashboard.style.excel')}</option>
                <option value="standard">{t('dashboard.style.standard')}</option>
              </select>
              <div className="flex flex-wrap gap-2">
                {EXPORT_DATASETS.map((dataset) => (
                  <Button key={dataset} variant="secondary" size="sm" onClick={() => void download(dataset)}>
                    <Download className="w-4 h-4" />
                    {t(`dashboard.datasets.${dataset}`)}
                  </Button>
                ))}
              </div>
            </Card>
          </div>

          <Card className="p-4 overflow-x-auto">
            <table className="w-full text-sm min-w-[640px]">
              <thead className="text-bambu-gray text-left">
                <tr>
                  <th className="py-1 font-normal">{t('dashboard.month')}</th>
                  <th className="py-1 pl-3 font-normal text-right">{t('dashboard.prints')}</th>
                  <th className="py-1 pl-3 font-normal text-right">{t('dashboard.failureRate')}</th>
                  <th className="py-1 pl-3 font-normal text-right">{t('dashboard.filament')}</th>
                  <th className="py-1 pl-3 font-normal text-right">{t('dashboard.productionCost')}</th>
                  <th className="py-1 pl-3 font-normal text-right">{t('dashboard.revenue')}</th>
                  <th className="py-1 pl-3 font-normal text-right">{t('dashboard.netProfit')}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-bambu-dark-tertiary text-bambu-gray-light">
                {[...data.months].reverse().map((m) => (
                  <tr key={m.month}>
                    <td className="py-1.5 text-white">{formatMonth(m.month)}</td>
                    <td className="py-1.5 pl-3 text-right tabular-nums whitespace-nowrap">{m.prints}</td>
                    <td className="py-1.5 pl-3 text-right tabular-nums whitespace-nowrap">{formatPct(m.failure_rate)}</td>
                    <td className="py-1.5 pl-3 text-right tabular-nums whitespace-nowrap">{t('common.grams', { value: formatDecimal(m.filament_grams, 0) })}</td>
                    <td className="py-1.5 pl-3 text-right tabular-nums whitespace-nowrap">{formatEur(m.production_cost)}</td>
                    <td className="py-1.5 pl-3 text-right tabular-nums whitespace-nowrap">{formatEur(m.revenue)}</td>
                    <td className={`py-1.5 text-right tabular-nums ${Number(m.net_profit) < 0 ? 'text-red-400' : ''}`}>
                      {formatEur(m.net_profit)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
        </>
      )}
    </div>
  );
}

function Kpi({ label, value, sub, tone }: { label: string; value: string; sub?: string; tone?: 'good' | 'bad' }) {
  const color = tone === 'bad' ? 'text-red-400' : tone === 'good' ? 'text-bambu-green' : 'text-white';
  return (
    <Card className="p-3">
      <div className="text-xs text-bambu-gray">{label}</div>
      <div className={`text-xl font-semibold tabular-nums ${color}`}>{value}</div>
      {sub && <div className="text-xs text-bambu-gray tabular-nums">{sub}</div>}
    </Card>
  );
}
