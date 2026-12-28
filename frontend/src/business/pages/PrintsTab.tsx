import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Download, Plus, Trash2, Split } from 'lucide-react';
import { Button } from '../../components/Button';
import { Card } from '../../components/Card';
import { ConfirmModal } from '../../components/ConfirmModal';
import { useToast } from '../../contexts/ToastContext';
import { businessApi, type Print, type PrintFilter, type SettlingPrint } from '../api';
import { Row } from '../components/fields';
import { PRINT_SYNC_KEY, usePrintSync } from '../components/usePrintSync';
import { formatDateTime, formatDecimal, formatDuration, formatEur, formatTime } from '../format';
import { BUSINESS_NS } from '../i18n/register';
import { AllocationDialog } from './AllocationDialog';
import { ManualPrintDialog } from './ManualPrintDialog';

type FilterKey = 'all' | 'unallocated' | 'expense';
const FILTERS: Record<FilterKey, PrintFilter> = {
  all: {},
  unallocated: { unallocated: true },
  expense: { expense: true },
};
const FILTER_LABELS: Record<FilterKey, string> = {
  all: 'prints.filterAll',
  unallocated: 'prints.filterUnallocated',
  expense: 'prints.filterExpense',
};

/** Prints copied from Bambuddy or entered by hand, and their split by product. */
export function PrintsTab() {
  const { t } = useTranslation(BUSINESS_NS);
  const { showToast } = useToast();
  const queryClient = useQueryClient();
  const [filter, setFilter] = useState<FilterKey>('all');
  const [manualOpen, setManualOpen] = useState(false);
  const [allocating, setAllocating] = useState<Print | null>(null);
  const [deleting, setDeleting] = useState<Print | null>(null);
  const prints = useQuery({ queryKey: ['business', 'prints', filter], queryFn: () => businessApi.getPrints(FILTERS[filter]) });

  const settling = usePrintSync().data?.settling ?? [];

  const refresh = () => void queryClient.invalidateQueries({ queryKey: ['business'] });
  const onError = (e: Error) => showToast(t('common.error', { message: e.message }), 'error');
  const importPrints = useMutation({
    mutationFn: businessApi.importPrints,
    onSuccess: (result) => {
      showToast(result.imported ? t('prints.imported', { count: result.imported }) : t('prints.importedNone'), 'success');
      refresh();
      void queryClient.invalidateQueries({ queryKey: PRINT_SYNC_KEY });
    },
    onError,
  });
  const remove = useMutation({
    mutationFn: (id: number) => businessApi.deletePrint(id),
    onSuccess: () => {
      setDeleting(null);
      refresh();
    },
    onError,
  });

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <Button onClick={() => importPrints.mutate()} disabled={importPrints.isPending}>
          <Download className="w-4 h-4" />
          {t('prints.import')}
        </Button>
        <Button variant="secondary" onClick={() => setManualOpen(true)}>
          <Plus className="w-4 h-4" />
          {t('prints.manual')}
        </Button>
        <div className="flex gap-1 sm:ml-auto overflow-x-auto">
          {(Object.keys(FILTERS) as FilterKey[]).map((key) => (
            <button
              key={key}
              type="button"
              onClick={() => setFilter(key)}
              className={`px-3 py-1.5 rounded-lg text-sm whitespace-nowrap ${
                filter === key ? 'bg-bambu-green text-white' : 'bg-bambu-dark-tertiary text-bambu-gray-light'
              }`}
            >
              {t(FILTER_LABELS[key])}
            </button>
          ))}
        </div>
      </div>

      {prints.isLoading && <p className="text-bambu-gray">{t('common.loading')}</p>}
      {prints.data?.length === 0 && !settling.length && <p className="text-bambu-gray">{t('prints.empty')}</p>}

      <div className="grid gap-3 md:grid-cols-2">
        {filter === 'all' && settling.map((print) => <SettlingCard key={print.print_log_entry_id} print={print} />)}
        {prints.data?.map((print) => (
          <PrintCard key={print.id} print={print} onAllocate={() => setAllocating(print)} onDelete={() => setDeleting(print)} />
        ))}
      </div>

      {manualOpen && <ManualPrintDialog onClose={() => setManualOpen(false)} onSaved={refresh} />}
      {allocating && <AllocationDialog print={allocating} onClose={() => setAllocating(null)} onSaved={refresh} />}
      {deleting && (
        <ConfirmModal
          title={deleting.name}
          message={t('prints.deleteConfirm')}
          confirmText={t('common.delete')}
          cancelText={t('common.cancel')}
          variant="danger"
          isLoading={remove.isPending}
          onConfirm={() => remove.mutate(deleting.id)}
          onCancel={() => setDeleting(null)}
        />
      )}
    </div>
  );
}

const STATUS_STYLE: Record<string, string> = {
  completed: 'bg-bambu-green/20 text-bambu-green',
  failed: 'bg-red-500/20 text-red-400',
  cancelled: 'bg-yellow-500/20 text-yellow-400',
};

/** A print that just ended, until its cost is final and it is copied. */
function SettlingCard({ print }: { print: SettlingPrint }) {
  const { t } = useTranslation(BUSINESS_NS);
  return (
    <Card className="p-4 space-y-2">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="font-medium text-white truncate">{print.name}</div>
          <div className="text-xs text-bambu-gray">
            {formatDateTime(print.started_at)} · {formatDuration(print.duration_seconds)} ·{' '}
            {t('common.grams', { value: formatDecimal(print.total_grams, 1) })}
          </div>
        </div>
        <span className={`shrink-0 px-2 py-0.5 rounded text-xs ${STATUS_STYLE[print.status] ?? ''}`}>{t(`status.${print.status}`)}</span>
      </div>
      <p className="text-sm text-yellow-400">{t('prints.settling')}</p>
      <p className="text-xs text-bambu-gray">{t('prints.settlingHelp', { time: formatTime(print.ready_at) })}</p>
    </Card>
  );
}

function PrintCard({ print, onAllocate, onDelete }: { print: Print; onAllocate: () => void; onDelete: () => void }) {
  const { t } = useTranslation(BUSINESS_NS);
  return (
    <Card className="p-4 space-y-2">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="font-medium text-white truncate">{print.name}</div>
          <div className="text-xs text-bambu-gray">
            {formatDateTime(print.started_at)} · {formatDuration(print.duration_seconds)} ·{' '}
            {t('common.grams', { value: formatDecimal(print.total_grams, 1) })}
            {print.source === 'manual' && ` · ${t('prints.manualSource')}`}
          </div>
        </div>
        <span className={`shrink-0 px-2 py-0.5 rounded text-xs ${STATUS_STYLE[print.status] ?? ''}`}>{t(`status.${print.status}`)}</span>
      </div>
      <div className="text-sm">
        <Row label={t('prints.filament')} value={formatEur(print.filament_cost, true)} />
        <Row
          label={`${t('prints.energy')} (${print.energy_measured ? t('prints.measured') : t('prints.estimated')})`}
          value={formatEur(print.energy_cost, true)}
        />
        {Number(print.machine_cost) > 0 && <Row label={t('prints.machine')} value={formatEur(print.machine_cost, true)} />}
        <Row label={t('prints.total')} value={formatEur(print.total_cost, true)} strong />
      </div>
      {print.is_expense && !print.unallocated && <p className="text-xs text-yellow-400">{t('prints.expense')}</p>}
      {!print.unallocated ? (
        <ul className="text-sm text-bambu-gray-light">
          {print.allocations.map((a) => (
            <li key={a.product_id} className="flex justify-between gap-2">
              <span className="truncate">
                {a.product_name} · {t('products.pieces', { good: a.good, rejected: a.rejected })}
              </span>
              <span className="tabular-nums">{formatEur(a.cost_share)}</span>
            </li>
          ))}
          {Number(print.personal_grams) > 0 && (
            <li className="flex justify-between gap-2 text-bambu-gray">
              <span>
                {t('prints.personalPart')} · {t('common.grams', { value: formatDecimal(print.personal_grams, 1) })}
              </span>
              <span className="tabular-nums">{formatEur(print.personal_cost)}</span>
            </li>
          )}
        </ul>
      ) : (
        <p className="text-xs text-bambu-gray">{t('prints.unallocated')}</p>
      )}
      <div className="flex justify-end gap-2 pt-1">
        <Button variant="ghost" size="sm" onClick={onDelete} aria-label={t('common.delete')}>
          <Trash2 className="w-4 h-4" />
        </Button>
        <Button variant="secondary" size="sm" onClick={onAllocate}>
          <Split className="w-4 h-4" />
          {t('prints.assign')}
        </Button>
      </div>
    </Card>
  );
}
