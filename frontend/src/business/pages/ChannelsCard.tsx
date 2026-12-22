import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Plus } from 'lucide-react';
import { Button } from '../../components/Button';
import { Card } from '../../components/Card';
import { useToast } from '../../contexts/ToastContext';
import { businessApi, type Channel, type ChannelIn } from '../api';
import { DecimalInput, Field, inputClass } from '../components/fields';
import { decimalToInput, parseDecimalInput } from '../format';
import { BUSINESS_NS } from '../i18n/register';

interface Draft {
  name: string;
  feePct: string;
  feeFixed: string;
  active: boolean;
}

const toDraft = (c: Channel): Draft => ({
  name: c.name,
  feePct: decimalToInput(c.fee_pct),
  feeFixed: decimalToInput(c.fee_fixed),
  active: c.active,
});

function toBody(d: Draft): ChannelIn | null {
  const pct = parseDecimalInput(d.feePct);
  const fixed = parseDecimalInput(d.feeFixed);
  if (!d.name.trim() || pct === undefined || fixed === undefined || Number(pct ?? 0) > 100) return null;
  return { name: d.name.trim(), fee_pct: pct ?? '0', fee_fixed: fixed ?? '0', active: d.active };
}

/** Sales channels and their fees, edited in the rates tab. */
export function ChannelsCard() {
  const { t } = useTranslation(BUSINESS_NS);
  const channels = useQuery({ queryKey: ['business', 'channels'], queryFn: businessApi.getChannels });
  const [adding, setAdding] = useState(false);
  return (
    <Card className="p-4 space-y-3 lg:col-span-2">
      <div>
        <h3 className="font-semibold text-white">{t('channels.title')}</h3>
        <p className="text-sm text-bambu-gray">{t('channels.help')}</p>
      </div>
      {channels.data?.map((c) => <ChannelRow key={c.id} channel={c} />)}
      {adding ? (
        <ChannelRow onDone={() => setAdding(false)} />
      ) : (
        <Button variant="ghost" size="sm" onClick={() => setAdding(true)}>
          <Plus className="w-4 h-4" />
          {t('channels.add')}
        </Button>
      )}
    </Card>
  );
}

function ChannelRow({ channel, onDone }: { channel?: Channel; onDone?: () => void }) {
  const { t } = useTranslation(BUSINESS_NS);
  const { showToast } = useToast();
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState<Draft>(
    channel ? toDraft(channel) : { name: '', feePct: '0', feeFixed: '0', active: true },
  );
  const body = toBody(draft);
  const save = useMutation({
    mutationFn: (data: ChannelIn) => (channel ? businessApi.updateChannel(channel.id, data) : businessApi.createChannel(data)),
    onSuccess: () => {
      showToast(t('common.saved'), 'success');
      void queryClient.invalidateQueries({ queryKey: ['business', 'channels'] });
      onDone?.();
    },
    onError: (e: Error) => showToast(t('common.error', { message: e.message }), 'error'),
  });
  return (
    <div className="grid gap-2 grid-cols-2 sm:grid-cols-[2fr_1fr_1fr_auto_auto] items-end border-b border-bambu-dark-tertiary pb-3">
      <Field label={t('channels.name')} className="col-span-2 sm:col-span-1">
        <input className={inputClass} value={draft.name} maxLength={100} onChange={(e) => setDraft({ ...draft, name: e.target.value })} />
      </Field>
      <Field label={t('channels.feePct')}>
        <DecimalInput value={draft.feePct} onChange={(v) => setDraft({ ...draft, feePct: v })} />
      </Field>
      <Field label={t('channels.feeFixed')}>
        <DecimalInput value={draft.feeFixed} onChange={(v) => setDraft({ ...draft, feeFixed: v })} />
      </Field>
      <label className="flex items-center gap-2 text-sm text-bambu-gray-light pb-2">
        <input type="checkbox" checked={draft.active} onChange={(e) => setDraft({ ...draft, active: e.target.checked })} />
        {t('channels.active')}
      </label>
      <Button size="sm" onClick={() => body && save.mutate(body)} disabled={!body || save.isPending}>
        {t('common.save')}
      </Button>
    </div>
  );
}
