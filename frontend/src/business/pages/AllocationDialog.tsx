import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Plus, Trash2 } from 'lucide-react';
import { Button } from '../../components/Button';
import { useToast } from '../../contexts/ToastContext';
import { businessApi, type AllocationIn, type Print } from '../api';
import { Dialog } from '../components/Dialog';
import { DecimalInput, Field, IntInput, Row, inputClass } from '../components/fields';
import { decimalToInput, formatDecimal, formatEur, parseDecimalInput } from '../format';
import { BUSINESS_NS } from '../i18n/register';

interface Line {
  productId: string;
  good: string;
  rejected: string;
  grams: string;
}

/** Split one plate between products: good and rejected pieces per product,
 *  with the cost shared by grams. The backend does the split. */
export function AllocationDialog({ print, onClose, onSaved }: { print: Print; onClose: () => void; onSaved: () => void }) {
  const { t } = useTranslation(BUSINESS_NS);
  const { showToast } = useToast();
  const products = useQuery({ queryKey: ['business', 'products', false], queryFn: () => businessApi.getProducts(false) });
  // Nothing good comes out of a failed print.
  const emptyLine: Line = { productId: '', good: print.is_expense ? '0' : '1', rejected: print.is_expense ? '1' : '0', grams: '' };
  const [current, setCurrent] = useState<Print>(print);
  const [lines, setLines] = useState<Line[]>(() =>
    print.allocations.length
      ? print.allocations.map((a) => ({
          productId: String(a.product_id),
          good: String(a.good),
          rejected: String(a.rejected),
          grams: decimalToInput(a.grams_override),
        }))
      : [emptyLine],
  );

  const [personal, setPersonal] = useState(
    !print.unallocated && Number(print.personal_grams) > 0 ? decimalToInput(print.personal_grams) : '',
  );
  const personalGrams = parseDecimalInput(personal);

  const save = useMutation({
    mutationFn: (data: AllocationIn[]) => businessApi.setAllocations(print.id, data, personalGrams ?? '0'),
    onSuccess: (updated) => {
      setCurrent(updated);
      onSaved();
      showToast(t('common.saved'), 'success');
    },
    onError: (e: Error) => showToast(t('common.error', { message: e.message }), 'error'),
  });

  const isCount = (v: string) => /^\d+$/.test(v.trim());
  const ids = lines.map((l) => l.productId);
  const valid =
    personalGrams !== undefined &&
    (!lines.length || Number(personalGrams ?? 0) === 0 || Number(personalGrams) < Number(print.total_grams)) &&
    lines.every(
      (l) =>
        l.productId !== '' &&
        isCount(l.good) &&
        isCount(l.rejected) &&
        Number(l.good) + Number(l.rejected) > 0 &&
        parseDecimalInput(l.grams) !== undefined,
    ) && new Set(ids).size === ids.length;

  const submit = () =>
    save.mutate(
      lines.map((l) => ({
        product_id: Number(l.productId),
        good: Number(l.good),
        rejected: Number(l.rejected),
        grams_override: parseDecimalInput(l.grams) ?? null,
      })),
    );

  const setLine = (i: number, patch: Partial<Line>) => setLines(lines.map((l, j) => (j === i ? { ...l, ...patch } : l)));
  const shares = new Map(current.allocations.map((a) => [String(a.product_id), a]));

  return (
    <Dialog
      title={`${t('allocation.title')}: ${print.name}`}
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            {t('common.close')}
          </Button>
          <Button onClick={submit} disabled={!valid || save.isPending}>
            {t('common.save')}
          </Button>
        </>
      }
    >
      <p className="text-sm text-bambu-gray">{t('allocation.help')}</p>
      <Row label={t('prints.total')} value={formatEur(current.total_cost, true)} strong />
      {lines.map((line, i) => {
        const share = shares.get(line.productId);
        return (
          <div key={i} className="rounded-lg border border-bambu-dark-tertiary p-3 space-y-3">
            <div className="flex gap-2 items-end">
              <Field label={t('allocation.product')} className="flex-1">
                <select className={inputClass} value={line.productId} onChange={(e) => setLine(i, { productId: e.target.value })}>
                  <option value="">{t('allocation.choose')}</option>
                  {products.data?.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </select>
              </Field>
              <Button
                variant="ghost"
                size="sm"
                aria-label={t('common.delete')}
                disabled={lines.length === 1 && !current.allocations.length}
                onClick={() => setLines(lines.filter((_, j) => j !== i))}
              >
                <Trash2 className="w-4 h-4" />
              </Button>
            </div>
            <div className="grid grid-cols-3 gap-2">
              {!print.is_expense && (
                <Field label={t('allocation.good')}>
                  <IntInput value={line.good} onChange={(v) => setLine(i, { good: v })} />
                </Field>
              )}
              <Field label={t('allocation.rejected')}>
                <IntInput value={line.rejected} onChange={(v) => setLine(i, { rejected: v })} />
              </Field>
              <Field label={t('allocation.grams')}>
                <DecimalInput value={line.grams} onChange={(v) => setLine(i, { grams: v })} />
              </Field>
            </div>
            {share && (
              <div className="text-sm">
                <Row label={t('allocation.share')} value={formatEur(share.cost_share, true)} />
                <Row label={t('products.unitCost')} value={formatEur(share.unit_cost, true)} />
              </div>
            )}
          </div>
        );
      })}
      <Button variant="ghost" size="sm" onClick={() => setLines([...lines, emptyLine])}>
        <Plus className="w-4 h-4" />
        {t('allocation.addProduct')}
      </Button>
      {lines.length > 0 && (
        <Field label={t('allocation.personal', { total: formatDecimal(print.total_grams, 1) })} help={t('allocation.personalHelp')}>
          <DecimalInput value={personal} onChange={setPersonal} />
        </Field>
      )}
    </Dialog>
  );
}
