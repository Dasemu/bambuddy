import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Plus, Trash2 } from 'lucide-react';
import { Button } from '../../components/Button';
import { useToast } from '../../contexts/ToastContext';
import { businessApi, PRINT_STATUSES, type ManualPrintIn, type PrintStatus, type Spool } from '../api';
import { Dialog } from '../components/Dialog';
import { DecimalInput, Field, IntInput, inputClass } from '../components/fields';
import { SpoolSelect } from '../components/SpoolSelect';
import { decimalToInput, nowLocal, parseDecimalInput } from '../format';
import { BUSINESS_NS } from '../i18n/register';

interface FilamentDraft {
  grams: string;
  material: string;
  kgPrice: string;
  spool: Spool | null; // gives the material and the price
}

const EMPTY_LINE: FilamentDraft = { grams: '', material: 'PLA', kgPrice: '', spool: null };

/** A print Bambuddy did not record, entered by hand. */
export function ManualPrintDialog({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const { t } = useTranslation(BUSINESS_NS);
  const { showToast } = useToast();
  const [name, setName] = useState('');
  const [status, setStatus] = useState<PrintStatus>('completed');
  const [startedAt, setStartedAt] = useState(nowLocal);
  const [minutes, setMinutes] = useState('');
  const [energy, setEnergy] = useState('');
  const [notes, setNotes] = useState('');
  const [filaments, setFilaments] = useState<FilamentDraft[]>([EMPTY_LINE]);

  const save = useMutation({
    mutationFn: (data: ManualPrintIn) => businessApi.createPrint(data),
    onSuccess: () => {
      onSaved();
      onClose();
    },
    onError: (e: Error) => showToast(t('common.error', { message: e.message }), 'error'),
  });

  const lines = filaments.map((f) => ({ grams: parseDecimalInput(f.grams), kg: parseDecimalInput(f.kgPrice), material: f.material, spool: f.spool }));
  const energyValue = parseDecimalInput(energy);
  const valid =
    name.trim() !== '' &&
    /^\d+$/.test(minutes) &&
    !Number.isNaN(new Date(startedAt).getTime()) &&
    energyValue !== undefined &&
    lines.length > 0 &&
    lines.every((l) => typeof l.grams === 'string' && l.kg !== undefined);

  const submit = () => {
    if (!valid) return;
    save.mutate({
      name: name.trim(),
      status,
      started_at: new Date(startedAt).toISOString(),
      duration_minutes: Number(minutes),
      energy_kwh: energyValue,
      notes: notes.trim() || null,
      filaments: lines.map((l) =>
        l.spool
          ? { grams: l.grams as string, material: l.spool.material, color: l.spool.color_name, spool_id: l.spool.spool_id }
          : { grams: l.grams as string, material: l.material.trim() || null, eur_per_kg: l.kg ?? null },
      ),
    });
  };

  const setLine = (i: number, patch: Partial<FilamentDraft>) =>
    setFilaments(filaments.map((f, j) => (j === i ? { ...f, ...patch } : f)));

  return (
    <Dialog
      title={t('prints.manual')}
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
        <Field label={t('prints.name')} className="sm:col-span-2">
          <input className={inputClass} value={name} maxLength={255} onChange={(e) => setName(e.target.value)} />
        </Field>
        <Field label={t('prints.status')}>
          <select className={inputClass} value={status} onChange={(e) => setStatus(e.target.value as PrintStatus)}>
            {PRINT_STATUSES.map((s) => (
              <option key={s} value={s}>
                {t(`status.${s}`)}
              </option>
            ))}
          </select>
        </Field>
        <Field label={t('prints.startedAt')}>
          <input type="datetime-local" className={inputClass} value={startedAt} onChange={(e) => setStartedAt(e.target.value)} />
        </Field>
        <Field label={t('prints.durationMinutes')}>
          <IntInput value={minutes} onChange={setMinutes} />
        </Field>
        <Field label={t('prints.energyKwh')} help={t('prints.energyHelp')}>
          <DecimalInput value={energy} onChange={setEnergy} />
        </Field>
      </div>
      <div className="space-y-2">
        <div className="text-sm text-bambu-gray-light">{t('prints.filaments')}</div>
        {filaments.map((f, i) => (
          <div key={i} className="grid grid-cols-[1fr_1fr_1fr_auto] gap-2 items-end">
            <Field label={t('spools.label')} className="col-span-full">
              <SpoolSelect value={f.spool?.spool_id ?? null} onChange={(spool) => setLine(i, { spool })} />
            </Field>
            <Field label={t('prints.filamentGrams')}>
              <DecimalInput value={f.grams} onChange={(v) => setLine(i, { grams: v })} />
            </Field>
            <Field label={t('prints.filamentMaterial')}>
              <input className={inputClass} value={f.spool ? (f.spool.material ?? '') : f.material} disabled={!!f.spool} maxLength={50} onChange={(e) => setLine(i, { material: e.target.value })} />
            </Field>
            <Field label={t('prints.filamentKgPrice')}>
              <DecimalInput value={f.spool ? decimalToInput(f.spool.eur_per_kg) : f.kgPrice} disabled={!!f.spool} onChange={(v) => setLine(i, { kgPrice: v })} />
            </Field>
            <Button
              variant="ghost"
              size="sm"
              aria-label={t('common.delete')}
              disabled={filaments.length === 1}
              onClick={() => setFilaments(filaments.filter((_, j) => j !== i))}
            >
              <Trash2 className="w-4 h-4" />
            </Button>
          </div>
        ))}
        <p className="text-xs text-bambu-gray">{t('prints.filamentKgHelp')}</p>
        <Button
          variant="ghost"
          size="sm"
          disabled={filaments.length >= 16}
          onClick={() => setFilaments([...filaments, EMPTY_LINE])}
        >
          <Plus className="w-4 h-4" />
          {t('prints.addFilament')}
        </Button>
      </div>
      <Field label={t('prints.notes')}>
        <textarea className={inputClass} rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />
      </Field>
    </Dialog>
  );
}
