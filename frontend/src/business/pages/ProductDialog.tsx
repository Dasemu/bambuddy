import { useEffect, useRef, useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { ImagePlus, Plus, Trash2 } from 'lucide-react';
import { Button } from '../../components/Button';
import { ConfirmModal } from '../../components/ConfirmModal';
import { useToast } from '../../contexts/ToastContext';
import { businessApi, ROUNDING_RULES, type ProductDetail, type ProductIn, type RoundingRule } from '../api';
import { Dialog } from '../components/Dialog';
import { DecimalInput, Field, Row, inputClass } from '../components/fields';
import { usePhoto } from '../components/usePhoto';
import { decimalToInput, formatDateTime, formatEur, formatPct, parseDecimalInput } from '../format';
import { BUSINESS_NS } from '../i18n/register';

interface Form {
  name: string;
  sku: string;
  description: string;
  referenceGrams: string;
  labourMinutes: string;
  multiplier: string;
  rounding: RoundingRule | '';
  manualPrice: string;
  active: boolean;
  extras: { name: string; cost: string }[];
}

const EMPTY: Form = {
  name: '',
  sku: '',
  description: '',
  referenceGrams: '',
  labourMinutes: '0',
  multiplier: '',
  rounding: '',
  manualPrice: '',
  active: true,
  extras: [],
};

function toForm(p: ProductDetail): Form {
  return {
    name: p.name,
    sku: p.sku ?? '',
    description: p.description ?? '',
    referenceGrams: decimalToInput(p.reference_grams),
    labourMinutes: decimalToInput(p.labour_minutes),
    multiplier: decimalToInput(p.multiplier),
    rounding: p.rounding_rule ?? '',
    manualPrice: decimalToInput(p.manual_price),
    active: p.active,
    extras: p.extras.map((e) => ({ name: e.name, cost: decimalToInput(e.unit_cost) })),
  };
}

/** Create or edit a product; for an existing one also its cost breakdown,
 *  photo and print history. */
export function ProductDialog({ productId, onClose, onSaved }: { productId: number | null; onClose: () => void; onSaved: () => void }) {
  const { t } = useTranslation(BUSINESS_NS);
  const { showToast } = useToast();
  const [id, setId] = useState(productId);
  const [form, setForm] = useState<Form>(EMPTY);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [photoVersion, setPhotoVersion] = useState(0);
  const fileRef = useRef<HTMLInputElement>(null);
  const rates = useQuery({ queryKey: ['business', 'rates'], queryFn: businessApi.getRates });
  const detail = useQuery({
    queryKey: ['business', 'product', id],
    queryFn: () => businessApi.getProduct(id as number),
    enabled: id !== null,
  });
  const product = detail.data;
  const photo = usePhoto(id ?? 0, !!product?.has_photo, photoVersion);

  useEffect(() => {
    if (product) setForm(toForm(product));
  }, [product]);

  const onError = (e: Error) => showToast(t('common.error', { message: e.message }), 'error');
  const afterChange = () => {
    onSaved();
    void detail.refetch();
  };

  const save = useMutation({
    mutationFn: (data: ProductIn) => (id === null ? businessApi.createProduct(data) : businessApi.updateProduct(id, data)),
    onSuccess: (saved) => {
      showToast(id === null ? t('products.created') : t('common.saved'), 'success');
      setId(saved.id);
      afterChange();
    },
    onError,
  });
  const remove = useMutation({
    mutationFn: () => businessApi.deleteProduct(id as number),
    onSuccess: () => {
      onSaved();
      onClose();
    },
    onError,
  });
  const upload = useMutation({
    mutationFn: (file: File) => businessApi.uploadPhoto(id as number, file),
    onSuccess: () => {
      setPhotoVersion((v) => v + 1);
      afterChange();
    },
    onError,
  });
  const removePhoto = useMutation({
    mutationFn: () => businessApi.deletePhoto(id as number),
    onSuccess: afterChange,
    onError,
  });

  const grams = parseDecimalInput(form.referenceGrams);
  const labour = parseDecimalInput(form.labourMinutes);
  const multiplier = parseDecimalInput(form.multiplier);
  const manualPrice = parseDecimalInput(form.manualPrice);
  const extras = form.extras.map((e) => ({ name: e.name.trim(), unit_cost: parseDecimalInput(e.cost) }));
  const valid =
    form.name.trim() !== '' &&
    grams !== undefined &&
    typeof labour === 'string' &&
    multiplier !== undefined &&
    (multiplier === null || Number(multiplier) > 0) &&
    manualPrice !== undefined &&
    extras.every((e) => e.name !== '' && typeof e.unit_cost === 'string');

  const submit = () => {
    if (!valid) return;
    save.mutate({
      name: form.name.trim(),
      sku: form.sku.trim() || null,
      description: form.description.trim() || null,
      reference_grams: grams,
      labour_minutes: labour,
      multiplier,
      rounding_rule: form.rounding || null,
      manual_price: manualPrice,
      active: form.active,
      extras: extras.map((e) => ({ name: e.name, unit_cost: e.unit_cost as string })),
    });
  };

  const setExtra = (i: number, patch: Partial<Form['extras'][number]>) =>
    setForm({ ...form, extras: form.extras.map((e, j) => (j === i ? { ...e, ...patch } : e)) });

  const cost = product?.cost;
  const price = cost?.price;

  return (
    <Dialog
      title={id === null ? t('products.new') : form.name || t('products.name')}
      onClose={onClose}
      footer={
        <>
          {id !== null && (
            <Button variant="danger" className="mr-auto" onClick={() => setConfirmDelete(true)}>
              {t('common.delete')}
            </Button>
          )}
          <Button variant="secondary" onClick={onClose}>
            {t('common.close')}
          </Button>
          <Button onClick={submit} disabled={!valid || save.isPending}>
            {t('common.save')}
          </Button>
        </>
      }
    >
      {id !== null && (
        <div className="flex gap-4 items-start">
          <div className="w-28 h-28 shrink-0 rounded-lg bg-bambu-dark overflow-hidden flex items-center justify-center">
            {photo ? <img src={photo} alt={form.name} className="w-full h-full object-cover" /> : <ImagePlus className="w-8 h-8 text-bambu-gray" />}
          </div>
          <div className="flex flex-col gap-2">
            <input
              ref={fileRef}
              type="file"
              accept="image/*"
              className="hidden"
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) upload.mutate(file);
                e.target.value = '';
              }}
            />
            <Button variant="secondary" size="sm" onClick={() => fileRef.current?.click()} disabled={upload.isPending}>
              {t('products.uploadPhoto')}
            </Button>
            {product?.has_photo && (
              <Button variant="ghost" size="sm" onClick={() => removePhoto.mutate()} disabled={removePhoto.isPending}>
                {t('products.removePhoto')}
              </Button>
            )}
          </div>
        </div>
      )}

      {cost && (
        <div className="rounded-lg bg-bambu-dark p-3 text-sm">
          <div className="text-bambu-gray-light mb-1">{t('products.breakdown')}</div>
          {cost.cost_per_piece === null ? (
            <p className="text-bambu-gray">{t('products.noCost')}</p>
          ) : (
            <>
              <Row label={t('products.production')} value={formatEur(cost.production_per_piece, true)} />
              <Row label={t('products.labour')} value={formatEur(cost.labour_per_piece, true)} />
              <Row label={t('products.extrasLine')} value={formatEur(cost.extras_per_piece, true)} />
              <Row label={t('products.cost')} value={formatEur(cost.cost_per_piece, true)} strong />
              {price && (
                <>
                  <Row label={t('products.price')} value={formatEur(price.price)} strong />
                  {price.is_override && <Row label={t('products.manualPrice')} value={t('products.suggested', { value: formatEur(price.suggested) })} />}
                  <Row label={t('products.margin')} value={`${formatEur(price.margin)} · ${formatPct(price.margin_pct)}`} />
                </>
              )}
              <p className="text-xs text-bambu-gray mt-1">
                {t('products.pieces', { good: cost.good_pieces, rejected: cost.rejected_pieces })}
              </p>
            </>
          )}
        </div>
      )}

      <div className="grid gap-4 sm:grid-cols-2">
        <Field label={t('products.name')}>
          <input className={inputClass} value={form.name} maxLength={200} onChange={(e) => setForm({ ...form, name: e.target.value })} />
        </Field>
        <Field label={t('products.sku')}>
          <input className={inputClass} value={form.sku} maxLength={64} onChange={(e) => setForm({ ...form, sku: e.target.value })} />
        </Field>
        <Field label={t('products.referenceGrams')} help={t('products.referenceGramsHelp')}>
          <DecimalInput value={form.referenceGrams} onChange={(v) => setForm({ ...form, referenceGrams: v })} />
        </Field>
        <Field label={t('products.labourMinutes')}>
          <DecimalInput value={form.labourMinutes} onChange={(v) => setForm({ ...form, labourMinutes: v })} />
        </Field>
        <Field
          label={t('products.multiplier')}
          help={rates.data ? t('products.multiplierHelp', { value: decimalToInput(rates.data.price_multiplier) }) : undefined}
        >
          <DecimalInput value={form.multiplier} onChange={(v) => setForm({ ...form, multiplier: v })} />
        </Field>
        <Field label={t('products.roundingRule')}>
          <select
            className={inputClass}
            value={form.rounding}
            onChange={(e) => setForm({ ...form, rounding: e.target.value as RoundingRule | '' })}
          >
            <option value="">{t('products.roundingDefault')}</option>
            {ROUNDING_RULES.map((rule) => (
              <option key={rule} value={rule}>
                {t(`rounding.${rule}`)}
              </option>
            ))}
          </select>
        </Field>
        <Field label={t('products.manualPrice')} help={t('products.manualPriceHelp')}>
          <DecimalInput value={form.manualPrice} onChange={(v) => setForm({ ...form, manualPrice: v })} />
        </Field>
        <label className="flex items-center gap-2 text-sm text-bambu-gray-light self-end pb-2">
          <input type="checkbox" checked={form.active} onChange={(e) => setForm({ ...form, active: e.target.checked })} />
          {t('products.active')}
        </label>
      </div>
      <Field label={t('products.description')}>
        <textarea className={inputClass} rows={2} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} />
      </Field>

      <div className="space-y-2">
        <div className="text-sm text-bambu-gray-light">{t('products.extras')}</div>
        {form.extras.map((extra, i) => (
          <div key={i} className="grid grid-cols-[2fr_1fr_auto] gap-2 items-end">
            <Field label={t('products.extraName')}>
              <input className={inputClass} value={extra.name} maxLength={100} onChange={(e) => setExtra(i, { name: e.target.value })} />
            </Field>
            <Field label={t('products.extraCost')}>
              <DecimalInput value={extra.cost} onChange={(v) => setExtra(i, { cost: v })} />
            </Field>
            <Button
              variant="ghost"
              size="sm"
              aria-label={t('common.delete')}
              onClick={() => setForm({ ...form, extras: form.extras.filter((_, j) => j !== i) })}
            >
              <Trash2 className="w-4 h-4" />
            </Button>
          </div>
        ))}
        <Button
          variant="ghost"
          size="sm"
          disabled={form.extras.length >= 20}
          onClick={() => setForm({ ...form, extras: [...form.extras, { name: '', cost: '' }] })}
        >
          <Plus className="w-4 h-4" />
          {t('products.addExtra')}
        </Button>
      </div>

      {product && (
        <div className="space-y-2">
          <div className="text-sm text-bambu-gray-light">{t('products.history')}</div>
          {product.history.length === 0 ? (
            <p className="text-sm text-bambu-gray">{t('products.historyEmpty')}</p>
          ) : (
            <ul className="text-sm divide-y divide-bambu-dark-tertiary">
              {product.history.map((h) => (
                <li key={h.print_id} className="py-2 flex justify-between gap-2">
                  <div className="min-w-0">
                    <div className="text-white truncate">{h.print_name}</div>
                    <div className="text-xs text-bambu-gray">
                      {formatDateTime(h.started_at)} · {t('products.pieces', { good: h.good, rejected: h.rejected })}
                    </div>
                  </div>
                  <div className="text-right tabular-nums text-bambu-gray-light">
                    <div>{formatEur(h.cost_share)}</div>
                    <div className="text-xs">{formatEur(h.unit_cost, true)}</div>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {confirmDelete && (
        <ConfirmModal
          title={form.name}
          message={t('products.deleteConfirm')}
          confirmText={t('common.delete')}
          cancelText={t('common.cancel')}
          variant="danger"
          isLoading={remove.isPending}
          onConfirm={() => remove.mutate()}
          onCancel={() => setConfirmDelete(false)}
        />
      )}
    </Dialog>
  );
}
