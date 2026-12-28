import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import { Button } from '../../components/Button';
import { Card } from '../../components/Card';
import { useToast } from '../../contexts/ToastContext';
import { businessApi, ROUNDING_RULES, type Rates, type RatesUpdate, type RoundingRule } from '../api';
import { DecimalInput, Field, IntInput, Row, inputClass } from '../components/fields';
import { decimalToInput, formatDateTime, formatDecimal, formatEur, parseDecimalInput } from '../format';
import { BUSINESS_NS } from '../i18n/register';
import { ChannelsCard } from './ChannelsCard';
import { DeployCard } from './DeployCard';

const DECIMAL_FIELDS = [
  ['printer_power_kw', 'rates.power'],
  ['machine_eur_per_hour', 'rates.machine'],
  ['labour_eur_per_hour', 'rates.labour'],
  ['price_multiplier', 'rates.multiplier'],
] as const;

type DecimalKey = (typeof DECIMAL_FIELDS)[number][0];
type Form = Record<DecimalKey, string> & { rounding_rule: RoundingRule; cost_window: string; note: string };

function toForm(r: Rates): Form {
  return {
    printer_power_kw: decimalToInput(r.printer_power_kw),
    machine_eur_per_hour: decimalToInput(r.machine_eur_per_hour),
    labour_eur_per_hour: decimalToInput(r.labour_eur_per_hour),
    price_multiplier: decimalToInput(r.price_multiplier),
    rounding_rule: r.rounding_rule,
    cost_window: String(r.cost_window),
    note: '',
  };
}

/** Settings for every rate. Saving adds a version; old records keep theirs. */
export function RatesTab() {
  const { t } = useTranslation(BUSINESS_NS);
  const { showToast } = useToast();
  const queryClient = useQueryClient();
  const rates = useQuery({ queryKey: ['business', 'rates'], queryFn: businessApi.getRates, refetchOnMount: 'always' });
  const history = useQuery({
    queryKey: ['business', 'rates', 'history'],
    queryFn: businessApi.getRatesHistory,
    enabled: rates.isFetched && !rates.isFetching, // reading the rates can add a version
    refetchOnMount: 'always',
  });
  const [form, setForm] = useState<Form | null>(null);

  useEffect(() => {
    if (rates.data) setForm(toForm(rates.data));
  }, [rates.data]);

  const save = useMutation({
    mutationFn: (data: RatesUpdate) => businessApi.updateRates(data),
    onSuccess: () => {
      showToast(t('common.saved'), 'success');
      void queryClient.invalidateQueries({ queryKey: ['business'] });
    },
    onError: (e: Error) => showToast(t('common.error', { message: e.message }), 'error'),
  });

  if (!form) return <p className="text-bambu-gray">{t('common.loading')}</p>;

  const parsed = DECIMAL_FIELDS.map(([key]) => [key, parseDecimalInput(form[key])] as const);
  const windowOk = /^\d+$/.test(form.cost_window) && Number(form.cost_window) >= 1 && Number(form.cost_window) <= 100;
  const valid = parsed.every(([, v]) => typeof v === 'string') && windowOk;

  const submit = () => {
    const data: RatesUpdate = {
      rounding_rule: form.rounding_rule,
      cost_window: Number(form.cost_window),
      note: form.note.trim() || null,
    };
    for (const [key, value] of parsed) if (typeof value === 'string') data[key] = value;
    save.mutate(data);
  };

  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card className="p-4 space-y-4">
        <p className="text-sm text-bambu-gray">{t('rates.help')}</p>
        <div className="rounded-lg bg-bambu-dark p-3 text-sm">
          <Row label={t('rates.filament')} value={`${formatEur(rates.data?.filament_eur_per_kg)}/kg`} />
          <Row label={t('rates.energy')} value={`${formatEur(rates.data?.energy_eur_per_kwh, true)}/kWh`} />
          <p className="text-xs text-bambu-gray mt-1">
            {t('rates.fromSettings')}{' '}
            <Link to="/settings" className="text-bambu-green hover:underline">
              {t('rates.openSettings')}
            </Link>
          </p>
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          {DECIMAL_FIELDS.map(([key, label]) => (
            <Field key={key} label={t(label)} help={key === 'machine_eur_per_hour' ? t('rates.machineHelp') : undefined}>
              <DecimalInput value={form[key]} onChange={(v) => setForm({ ...form, [key]: v })} />
            </Field>
          ))}
          <Field label={t('rates.rounding')}>
            <select
              className={inputClass}
              value={form.rounding_rule}
              onChange={(e) => setForm({ ...form, rounding_rule: e.target.value as RoundingRule })}
            >
              {ROUNDING_RULES.map((rule) => (
                <option key={rule} value={rule}>
                  {t(`rounding.${rule}`)}
                </option>
              ))}
            </select>
          </Field>
          <Field label={t('rates.window')}>
            <IntInput value={form.cost_window} onChange={(v) => setForm({ ...form, cost_window: v })} />
          </Field>
        </div>
        <Field label={t('rates.note')}>
          <input className={inputClass} value={form.note} maxLength={255} onChange={(e) => setForm({ ...form, note: e.target.value })} />
        </Field>
        <div className="flex justify-end">
          <Button onClick={submit} disabled={!valid || save.isPending}>
            {t('common.save')}
          </Button>
        </div>
      </Card>
      <Card className="p-4">
        <h3 className="font-semibold text-white mb-3">{t('rates.history')}</h3>
        <ul className="space-y-3 text-sm">
          {(history.data ?? []).map((r) => (
            <li key={r.id} className="border-b border-bambu-dark-tertiary pb-2">
              <div className="flex justify-between text-white">
                <span>{t('rates.version', { id: r.id })}</span>
                <span className="text-bambu-gray">{r.created_at ? formatDateTime(r.created_at) : ''}</span>
              </div>
              <div className="text-bambu-gray-light">
                {formatEur(r.filament_eur_per_kg)}/kg · {formatEur(r.energy_eur_per_kwh, true)}/kWh ·{' '}
                {formatEur(r.machine_eur_per_hour)}/h · {formatEur(r.labour_eur_per_hour)}/h · ×{formatDecimal(r.price_multiplier)}
              </div>
              {r.note && <div className="text-bambu-gray">{r.note}</div>}
            </li>
          ))}
        </ul>
      </Card>
      <ChannelsCard />
      <DeployCard />
    </div>
  );
}
