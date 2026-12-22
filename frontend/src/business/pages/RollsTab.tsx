import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Button } from '../../components/Button';
import { Card } from '../../components/Card';
import { useToast } from '../../contexts/ToastContext';
import { businessApi, type SpoolPrice } from '../api';
import { DecimalInput, Field, IntInput } from '../components/fields';
import { decimalToInput, formatEur, parseDecimalInput } from '../format';
import { BUSINESS_NS } from '../i18n/register';

/** What each roll cost, which sets the €/kg used for prints from that spool. */
export function RollsTab() {
  const { t } = useTranslation(BUSINESS_NS);
  const [showArchived, setShowArchived] = useState(false);
  const spools = useQuery({
    queryKey: ['business', 'spool-prices', showArchived],
    queryFn: () => businessApi.getSpoolPrices(showArchived),
  });

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-bambu-gray">{t('rolls.help')}</p>
        <label className="flex items-center gap-2 text-sm text-bambu-gray-light">
          <input type="checkbox" checked={showArchived} onChange={(e) => setShowArchived(e.target.checked)} />
          {t('rolls.showArchived')}
        </label>
      </div>
      {spools.isLoading && <p className="text-bambu-gray">{t('common.loading')}</p>}
      {spools.data?.length === 0 && <p className="text-bambu-gray">{t('rolls.empty')}</p>}
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {spools.data?.map((spool) => <RollCard key={spool.spool_id} spool={spool} />)}
      </div>
    </div>
  );
}

function RollCard({ spool }: { spool: SpoolPrice }) {
  const { t } = useTranslation(BUSINESS_NS);
  const { showToast } = useToast();
  const queryClient = useQueryClient();
  const [price, setPrice] = useState(decimalToInput(spool.roll_price));
  const [grams, setGrams] = useState(spool.roll_grams ? String(spool.roll_grams) : String(spool.label_weight));

  const onDone = () => void queryClient.invalidateQueries({ queryKey: ['business', 'spool-prices'] });
  const onError = (e: Error) => showToast(t('common.error', { message: e.message }), 'error');
  const save = useMutation({
    mutationFn: () => businessApi.setSpoolPrice(spool.spool_id, parseDecimalInput(price) as string, grams ? Number(grams) : null),
    onSuccess: () => {
      showToast(t('common.saved'), 'success');
      onDone();
    },
    onError,
  });
  const clear = useMutation({ mutationFn: () => businessApi.deleteSpoolPrice(spool.spool_id), onSuccess: onDone, onError });

  const priceValue = parseDecimalInput(price);
  const valid = typeof priceValue === 'string' && /^\d+$/.test(grams) && Number(grams) > 0;
  const title = [spool.brand, spool.material, spool.color_name].filter(Boolean).join(' · ') || `#${spool.spool_id}`;

  return (
    <Card className="p-4 space-y-3">
      <div className="flex items-start justify-between gap-2">
        <div>
          <div className="font-medium text-white">{title}</div>
          <div className="text-xs text-bambu-gray">
            {t('rolls.spool')} #{spool.spool_id} · {t(`rolls.source.${spool.source}`)}
          </div>
        </div>
        <div className="text-right">
          <div className="text-white tabular-nums">{formatEur(spool.eur_per_kg)}</div>
          <div className="text-xs text-bambu-gray">{t('rolls.eurPerKg')}</div>
        </div>
      </div>
      <div className="grid grid-cols-2 gap-3">
        <Field label={t('rolls.rollPrice')}>
          <DecimalInput value={price} onChange={setPrice} />
        </Field>
        <Field label={t('rolls.rollGrams')}>
          <IntInput value={grams} onChange={setGrams} />
        </Field>
      </div>
      <div className="flex justify-end gap-2">
        {spool.roll_price !== null && (
          <Button variant="ghost" size="sm" onClick={() => clear.mutate()} disabled={clear.isPending}>
            {t('common.delete')}
          </Button>
        )}
        <Button size="sm" onClick={() => save.mutate()} disabled={!valid || save.isPending}>
          {t('common.save')}
        </Button>
      </div>
    </Card>
  );
}
