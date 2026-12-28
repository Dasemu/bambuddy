import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Trash2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { Button } from '../../components/Button';
import { Card } from '../../components/Card';
import { useToast } from '../../contexts/ToastContext';
import { businessApi, ROUNDING_RULES, type QuoteIn, type QuoteOut, type RoundingRule, type SavedQuote } from '../api';
import { DecimalInput, Field, IntInput, Row, inputClass } from '../components/fields';
import { SpoolSelect } from '../components/SpoolSelect';
import { decimalToInput, formatDateTime, formatEur, formatPct, parseDecimalInput } from '../format';
import { BUSINESS_NS } from '../i18n/register';

const EMPTY = {
  grams: '',
  kgPrice: '',
  spoolId: null as number | null, // where kgPrice came from
  minutes: '',
  piecesPerPlate: '1',
  quantity: '1',
  labour: '0',
  extras: '0',
  multiplier: '',
  rounding: '' as RoundingRule | '',
};

/** Estimate cost and price from the slicer's numbers, before printing. */
export function QuoteTab() {
  const { t } = useTranslation(BUSINESS_NS);
  const { showToast } = useToast();
  const rates = useQuery({ queryKey: ['business', 'rates'], queryFn: businessApi.getRates, refetchOnMount: 'always' });
  const queryClient = useQueryClient();
  const [form, setForm] = useState(EMPTY);
  const [shown, setShown] = useState<{ input: QuoteIn; result: QuoteOut } | null>(null);
  const [name, setName] = useState('');
  const onError = (e: Error) => showToast(t('common.error', { message: e.message }), 'error');
  const quote = useMutation({
    mutationFn: (data: QuoteIn) => businessApi.quote(data).then((result) => ({ input: data, result })),
    onSuccess: setShown,
    onError,
  });
  const saved = useQuery({ queryKey: ['business', 'quotes'], queryFn: businessApi.getQuotes });
  const refreshSaved = () => void queryClient.invalidateQueries({ queryKey: ['business', 'quotes'] });
  const save = useMutation({
    mutationFn: () => businessApi.saveQuote(name.trim(), (shown as { input: QuoteIn }).input),
    onSuccess: (q) => {
      setShown({ input: q.input, result: q.result });
      setName('');
      showToast(t('common.saved'), 'success');
      refreshSaved();
    },
    onError,
  });
  const remove = useMutation({ mutationFn: (id: number) => businessApi.deleteQuote(id), onSuccess: refreshSaved, onError });

  const load = (q: SavedQuote) => {
    const i = q.input;
    setForm({
      grams: decimalToInput(i.grams_per_plate),
      kgPrice: decimalToInput(i.eur_per_kg),
      spoolId: null,
      minutes: decimalToInput(i.print_minutes_per_plate),
      piecesPerPlate: String(i.pieces_per_plate),
      quantity: String(i.quantity),
      labour: decimalToInput(i.labour_minutes_per_piece),
      extras: decimalToInput(i.extras_per_piece),
      multiplier: decimalToInput(i.multiplier),
      rounding: i.rounding_rule ?? '',
    });
    setShown({ input: i, result: q.result });
  };

  const set = (key: Exclude<keyof typeof EMPTY, 'spoolId'>) => (value: string) => setForm({ ...form, [key]: value });
  const grams = parseDecimalInput(form.grams);
  const kgPrice = parseDecimalInput(form.kgPrice);
  const minutes = parseDecimalInput(form.minutes);
  const labour = parseDecimalInput(form.labour);
  const extras = parseDecimalInput(form.extras);
  const multiplier = parseDecimalInput(form.multiplier);
  const isInt = (v: string) => /^\d+$/.test(v) && Number(v) >= 1;
  const valid =
    typeof grams === 'string' &&
    Number(grams) > 0 &&
    kgPrice !== undefined &&
    typeof minutes === 'string' &&
    typeof labour === 'string' &&
    typeof extras === 'string' &&
    multiplier !== undefined &&
    (multiplier === null || Number(multiplier) > 0) &&
    isInt(form.piecesPerPlate) &&
    isInt(form.quantity);

  const submit = () => {
    if (!valid) return;
    quote.mutate({
      grams_per_plate: grams,
      eur_per_kg: kgPrice,
      print_minutes_per_plate: minutes,
      pieces_per_plate: Number(form.piecesPerPlate),
      quantity: Number(form.quantity),
      labour_minutes_per_piece: labour,
      extras_per_piece: extras,
      multiplier,
      rounding_rule: form.rounding || null,
    });
  };

  const result = shown?.result;
  const r = rates.data;

  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card className="p-4 space-y-4">
        <div>
          <h3 className="font-semibold text-white">{t('quote.title')}</h3>
          <p className="text-sm text-bambu-gray">{t('quote.help')}</p>
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={t('quote.gramsPerPlate')}>
            <DecimalInput value={form.grams} onChange={set('grams')} />
          </Field>
          <Field label={t('quote.minutesPerPlate')}>
            <DecimalInput value={form.minutes} onChange={set('minutes')} />
          </Field>
          <Field label={t('quote.piecesPerPlate')}>
            <IntInput value={form.piecesPerPlate} onChange={set('piecesPerPlate')} />
          </Field>
          <Field label={t('quote.quantity')}>
            <IntInput value={form.quantity} onChange={set('quantity')} />
          </Field>
          <Field label={t('spools.label')} help={t('quote.spoolHelp')}>
            <SpoolSelect
              value={form.spoolId}
              onChange={(s) => setForm({ ...form, spoolId: s?.spool_id ?? null, kgPrice: decimalToInput(s?.eur_per_kg) })}
            />
          </Field>
          <Field label={t('quote.kgPrice')} help={r ? t('quote.kgPriceHelp', { value: decimalToInput(r.filament_eur_per_kg) }) : undefined}>
            <DecimalInput value={form.kgPrice} onChange={(v) => setForm({ ...form, kgPrice: v, spoolId: null })} />
          </Field>
          <Field label={t('quote.labour')}>
            <DecimalInput value={form.labour} onChange={set('labour')} />
          </Field>
          <Field label={t('quote.extras')}>
            <DecimalInput value={form.extras} onChange={set('extras')} />
          </Field>
          <Field label={t('quote.multiplier')} help={r ? t('products.multiplierHelp', { value: decimalToInput(r.price_multiplier) }) : undefined}>
            <DecimalInput value={form.multiplier} onChange={set('multiplier')} />
          </Field>
          <Field label={t('products.roundingRule')}>
            <select className={inputClass} value={form.rounding} onChange={(e) => set('rounding')(e.target.value)}>
              <option value="">{t('products.roundingDefault')}</option>
              {ROUNDING_RULES.map((rule) => (
                <option key={rule} value={rule}>
                  {t(`rounding.${rule}`)}
                </option>
              ))}
            </select>
          </Field>
        </div>
        <div className="flex justify-end">
          <Button onClick={submit} disabled={!valid || quote.isPending}>
            {t('quote.calculate')}
          </Button>
        </div>
      </Card>
      {result && (
        <Card className="p-4">
          <Row label={t('quote.plates')} value={String(result.plates)} />
          <Row label={t('prints.filament')} value={formatEur(result.plate_filament, true)} />
          <Row label={t('prints.energy')} value={formatEur(result.plate_energy, true)} />
          <Row label={t('prints.machine')} value={formatEur(result.plate_machine, true)} />
          <Row label={t('quote.plateCost')} value={formatEur(result.plate_total, true)} strong />
          <div className="my-2 border-t border-bambu-dark-tertiary" />
          <Row label={t('quote.unitCost')} value={formatEur(result.unit_cost, true)} />
          <Row label={t('quote.unitPrice')} value={formatEur(result.unit_price.price)} strong />
          <Row
            label={t('products.margin')}
            value={`${formatEur(result.unit_price.margin)} (${formatPct(result.unit_price.margin_pct)})`}
          />
          <div className="my-2 border-t border-bambu-dark-tertiary" />
          <Row label={t('quote.totalCost')} value={formatEur(result.total_cost)} />
          <Row label={t('quote.totalPrice')} value={formatEur(result.total_price)} strong />
          <p className="text-xs text-bambu-gray mt-2">{t('rates.version', { id: result.rate_set_id })}</p>
          <div className="mt-3 flex gap-2 items-end">
            <Field label={t('quotes.name')} className="flex-1">
              <input className={inputClass} value={name} maxLength={200} onChange={(e) => setName(e.target.value)} />
            </Field>
            <Button onClick={() => save.mutate()} disabled={!name.trim() || save.isPending}>
              {t('quotes.save')}
            </Button>
          </div>
        </Card>
      )}
      <Card className="p-4 lg:col-span-2">
        <h3 className="font-semibold text-white mb-2">{t('quotes.saved')}</h3>
        {saved.data?.length === 0 && <p className="text-sm text-bambu-gray">{t('quotes.empty')}</p>}
        <ul className="divide-y divide-bambu-dark-tertiary text-sm">
          {saved.data?.map((q) => (
            <li key={q.id} className="py-2 flex items-center justify-between gap-2">
              <div className="min-w-0">
                <div className="text-white truncate">{q.name}</div>
                <div className="text-xs text-bambu-gray">
                  {q.created_at ? `${formatDateTime(q.created_at)} · ` : ''}
                  {t('quotes.summary', {
                    quantity: q.input.quantity,
                    price: formatEur(q.result.unit_price.price),
                    total: formatEur(q.result.total_price),
                  })}
                </div>
              </div>
              <div className="flex gap-1 shrink-0">
                <Button variant="secondary" size="sm" onClick={() => load(q)}>
                  {t('quotes.load')}
                </Button>
                <Button variant="ghost" size="sm" aria-label={t('common.delete')} onClick={() => remove.mutate(q.id)}>
                  <Trash2 className="w-4 h-4" />
                </Button>
              </div>
            </li>
          ))}
        </ul>
      </Card>
    </div>
  );
}
