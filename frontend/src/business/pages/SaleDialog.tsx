import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Button } from '../../components/Button';
import { useToast } from '../../contexts/ToastContext';
import { businessApi, type SaleIn } from '../api';
import { Dialog } from '../components/Dialog';
import { DecimalInput, Field, IntInput, inputClass } from '../components/fields';
import { formatEur, nowLocal, parseDecimalInput } from '../format';
import { BUSINESS_NS } from '../i18n/register';

/** Record a sale. The price defaults to the product's current price. */
export function SaleDialog({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const { t } = useTranslation(BUSINESS_NS);
  const { showToast } = useToast();
  const products = useQuery({ queryKey: ['business', 'products', false], queryFn: () => businessApi.getProducts(false) });
  const channels = useQuery({ queryKey: ['business', 'channels'], queryFn: businessApi.getChannels });
  const [productId, setProductId] = useState('');
  const [quantity, setQuantity] = useState('1');
  const [price, setPrice] = useState('');
  const [channelId, setChannelId] = useState('');
  const [soldAt, setSoldAt] = useState(nowLocal);
  const [notes, setNotes] = useState('');

  const save = useMutation({
    mutationFn: (data: SaleIn) => businessApi.createSale(data),
    onSuccess: () => {
      showToast(t('common.saved'), 'success');
      onSaved();
      onClose();
    },
    onError: (e: Error) => showToast(t('common.error', { message: e.message }), 'error'),
  });

  const product = products.data?.find((p) => String(p.id) === productId);
  const currentPrice = product?.cost.price?.price ?? null;
  const priceValue = parseDecimalInput(price);
  const activeChannels = channels.data?.filter((c) => c.active) ?? [];
  const valid =
    product !== undefined &&
    /^\d+$/.test(quantity) &&
    Number(quantity) >= 1 &&
    priceValue !== undefined &&
    (priceValue !== null || currentPrice !== null) &&
    !Number.isNaN(new Date(soldAt).getTime());

  const submit = () => {
    if (!valid) return;
    save.mutate({
      product_id: product.id,
      quantity: Number(quantity),
      unit_price: priceValue,
      channel_id: channelId ? Number(channelId) : null,
      sold_at: new Date(soldAt).toISOString(),
      notes: notes.trim() || null,
    });
  };

  return (
    <Dialog
      title={t('sales.new')}
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            {t('common.cancel')}
          </Button>
          <Button onClick={submit} disabled={!valid || save.isPending}>
            {t('common.save')}
          </Button>
        </>
      }
    >
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label={t('sales.product')} className="sm:col-span-2">
          <select className={inputClass} value={productId} onChange={(e) => setProductId(e.target.value)}>
            <option value="">{t('allocation.choose')}</option>
            {products.data?.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </Field>
        <Field
          label={t('sales.quantity')}
          help={product && Number(quantity) > product.stock ? t('sales.stockWarning', { count: product.stock }) : undefined}
        >
          <IntInput value={quantity} onChange={setQuantity} />
        </Field>
        <Field
          label={t('sales.unitPrice')}
          help={product ? (currentPrice !== null ? t('sales.unitPriceHelp', { value: formatEur(currentPrice) }) : t('sales.noPrice')) : undefined}
        >
          <DecimalInput value={price} onChange={setPrice} />
        </Field>
        <Field label={t('sales.channel')}>
          <select
            className={inputClass}
            value={channelId || String(activeChannels[0]?.id ?? '')}
            onChange={(e) => setChannelId(e.target.value)}
          >
            {activeChannels.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
        </Field>
        <Field label={t('sales.soldAt')}>
          <input type="datetime-local" className={inputClass} value={soldAt} onChange={(e) => setSoldAt(e.target.value)} />
        </Field>
      </div>
      <Field label={t('sales.notes')}>
        <textarea className={inputClass} rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />
      </Field>
    </Dialog>
  );
}
