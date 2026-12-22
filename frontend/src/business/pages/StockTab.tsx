import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Trash2 } from 'lucide-react';
import { Button } from '../../components/Button';
import { Card } from '../../components/Card';
import { useToast } from '../../contexts/ToastContext';
import { businessApi, type StockLine } from '../api';
import { Dialog } from '../components/Dialog';
import { Field, inputClass } from '../components/fields';
import { formatDateTime, formatEur } from '../format';
import { BUSINESS_NS } from '../i18n/register';

/** Pieces in stock per product: produced − sold ± adjustments. */
export function StockTab() {
  const { t } = useTranslation(BUSINESS_NS);
  const [selected, setSelected] = useState<StockLine | null>(null);
  const stock = useQuery({ queryKey: ['business', 'stock'], queryFn: businessApi.getStock });
  // Summed in whole 1/10,000 € units, as the API stores them, so no float drift.
  const total = (stock.data ?? []).reduce((sum, line) => sum + (line.value ? Math.round(Number(line.value) * 10000) : 0), 0);

  return (
    <div className="space-y-4">
      {stock.isLoading && <p className="text-bambu-gray">{t('common.loading')}</p>}
      {stock.data?.length === 0 && <p className="text-bambu-gray">{t('stock.empty')}</p>}
      {!!stock.data?.length && (
        <div className="text-sm text-bambu-gray-light">
          {t('stock.totalValue')}: <span className="text-white font-semibold tabular-nums">{formatEur((total / 10000).toFixed(4))}</span>
        </div>
      )}
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {stock.data?.map((line) => (
          <Card key={line.product_id} className="p-4 space-y-2" onClick={() => setSelected(line)}>
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <div className="font-medium text-white truncate">{line.product_name}</div>
                {line.sku && <div className="text-xs text-bambu-gray">{line.sku}</div>}
              </div>
              <div className="text-right">
                <div className={`text-2xl font-semibold tabular-nums ${line.on_hand < 0 ? 'text-red-400' : 'text-white'}`}>
                  {line.on_hand}
                </div>
                <div className="text-xs text-bambu-gray">{t('stock.onHand')}</div>
              </div>
            </div>
            <div className="grid grid-cols-3 gap-2 text-xs text-bambu-gray-light">
              <div>
                {t('stock.produced')}: <span className="tabular-nums">{line.produced}</span>
              </div>
              <div>
                {t('stock.sold')}: <span className="tabular-nums">{line.sold}</span>
              </div>
              <div>
                {t('stock.adjusted')}: <span className="tabular-nums">{line.adjusted}</span>
              </div>
            </div>
            {line.value && (
              <div className="text-xs text-bambu-gray">
                {t('stock.value')}: {formatEur(line.value)}
              </div>
            )}
          </Card>
        ))}
      </div>
      {selected && <AdjustDialog line={selected} onClose={() => setSelected(null)} />}
    </div>
  );
}

function AdjustDialog({ line, onClose }: { line: StockLine; onClose: () => void }) {
  const { t } = useTranslation(BUSINESS_NS);
  const { showToast } = useToast();
  const queryClient = useQueryClient();
  const [quantity, setQuantity] = useState('');
  const [notes, setNotes] = useState('');
  const movements = useQuery({
    queryKey: ['business', 'movements', line.product_id],
    queryFn: () => businessApi.getMovements(line.product_id),
  });
  const onDone = () => void queryClient.invalidateQueries({ queryKey: ['business'] });
  const onError = (e: Error) => showToast(t('common.error', { message: e.message }), 'error');
  const add = useMutation({
    mutationFn: () => businessApi.addAdjustment(line.product_id, Number(quantity.replace('−', '-')), notes.trim() || null),
    onSuccess: () => {
      setQuantity('');
      setNotes('');
      onDone();
    },
    onError,
  });
  const remove = useMutation({ mutationFn: (id: number) => businessApi.deleteAdjustment(id), onSuccess: onDone, onError });
  const valid = /^[-−+]?\d+$/.test(quantity.trim()) && Number(quantity.replace('−', '-')) !== 0;

  return (
    <Dialog title={t('stock.adjustTitle', { name: line.product_name })} onClose={onClose}>
      <p className="text-sm text-bambu-gray">{t('stock.adjustHelp')}</p>
      <div className="grid grid-cols-[1fr_2fr] gap-3">
        <Field label={t('stock.adjustQuantity')}>
          <input
            className={inputClass}
            inputMode="numeric"
            value={quantity}
            aria-invalid={quantity !== '' && !valid}
            onChange={(e) => setQuantity(e.target.value)}
          />
        </Field>
        <Field label={t('stock.adjustNotes')}>
          <input className={inputClass} value={notes} maxLength={500} onChange={(e) => setNotes(e.target.value)} />
        </Field>
      </div>
      <div className="flex justify-end">
        <Button onClick={() => add.mutate()} disabled={!valid || add.isPending}>
          {t('stock.adjust')}
        </Button>
      </div>
      <div className="space-y-1">
        <div className="text-sm text-bambu-gray-light">{t('stock.movements')}</div>
        {movements.data?.length === 0 && <p className="text-sm text-bambu-gray">{t('stock.noMovements')}</p>}
        <ul className="text-sm divide-y divide-bambu-dark-tertiary">
          {movements.data?.map((m) => (
            <li key={m.id} className="py-2 flex items-center justify-between gap-2">
              <div className="min-w-0">
                <div className="text-white">{t(`stock.kind.${m.kind}`)}</div>
                <div className="text-xs text-bambu-gray truncate">
                  {formatDateTime(m.occurred_at)}
                  {m.notes ? ` · ${m.notes}` : ''}
                </div>
              </div>
              <div className="flex items-center gap-2">
                <span className={`tabular-nums ${m.quantity < 0 ? 'text-red-400' : 'text-bambu-green'}`}>
                  {m.quantity > 0 ? `+${m.quantity}` : m.quantity}
                </span>
                {m.kind === 'adjustment' && (
                  <Button variant="ghost" size="sm" aria-label={t('common.delete')} onClick={() => remove.mutate(m.id)}>
                    <Trash2 className="w-4 h-4" />
                  </Button>
                )}
              </div>
            </li>
          ))}
        </ul>
      </div>
    </Dialog>
  );
}
