import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Plus, Trash2 } from 'lucide-react';
import { Button } from '../../components/Button';
import { Card } from '../../components/Card';
import { ConfirmModal } from '../../components/ConfirmModal';
import { useToast } from '../../contexts/ToastContext';
import { businessApi, type Expense, type ExpenseIn } from '../api';
import { Dialog } from '../components/Dialog';
import { DecimalInput, Field, inputClass } from '../components/fields';
import { formatEur, nowLocal, parseDecimalInput } from '../format';
import { BUSINESS_NS } from '../i18n/register';

/** "2026-12-28" as a local date; new Date() alone would read it as UTC. */
const formatDay = (day: string) => new Date(`${day}T00:00`).toLocaleDateString('es-ES');

/** Spare parts and other purchases, newest first. */
export function ExpensesTab() {
  const { t } = useTranslation(BUSINESS_NS);
  const { showToast } = useToast();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [deleting, setDeleting] = useState<Expense | null>(null);
  const expenses = useQuery({ queryKey: ['business', 'expenses'], queryFn: businessApi.getExpenses });
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ['business'] });
  const remove = useMutation({
    mutationFn: (id: number) => businessApi.deleteExpense(id),
    onSuccess: () => {
      setDeleting(null);
      refresh();
    },
    onError: (e: Error) => showToast(t('common.error', { message: e.message }), 'error'),
  });

  return (
    <div className="space-y-4">
      <Button onClick={() => setOpen(true)}>
        <Plus className="w-4 h-4" />
        {t('expenses.new')}
      </Button>
      <p className="text-sm text-bambu-gray">{t('expenses.help')}</p>
      {expenses.isLoading && <p className="text-bambu-gray">{t('common.loading')}</p>}
      {expenses.data?.length === 0 && <p className="text-bambu-gray">{t('expenses.empty')}</p>}
      {!!expenses.data?.length && (
        <Card className="divide-y divide-bambu-dark-tertiary">
          {expenses.data.map((expense) => (
            <div key={expense.id} className="flex items-center gap-3 px-4 py-2">
              <div className="min-w-0 flex-1">
                <div className="text-white truncate">{expense.name}</div>
                <div className="text-xs text-bambu-gray">
                  {formatDay(expense.spent_on)}
                  {expense.notes && ` · ${expense.notes}`}
                </div>
              </div>
              <span className="text-white tabular-nums whitespace-nowrap">{formatEur(expense.amount)}</span>
              <Button variant="ghost" size="sm" aria-label={t('common.delete')} onClick={() => setDeleting(expense)}>
                <Trash2 className="w-4 h-4" />
              </Button>
            </div>
          ))}
        </Card>
      )}
      {open && <ExpenseDialog onClose={() => setOpen(false)} onSaved={refresh} />}
      {deleting && (
        <ConfirmModal
          title={deleting.name}
          message={t('expenses.deleteConfirm')}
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

function ExpenseDialog({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const { t } = useTranslation(BUSINESS_NS);
  const { showToast } = useToast();
  const [name, setName] = useState('');
  const [amount, setAmount] = useState('');
  const [day, setDay] = useState(() => nowLocal().slice(0, 10));
  const [notes, setNotes] = useState('');
  const save = useMutation({
    mutationFn: (data: ExpenseIn) => businessApi.createExpense(data),
    onSuccess: () => {
      showToast(t('common.saved'), 'success');
      onSaved();
      onClose();
    },
    onError: (e: Error) => showToast(t('common.error', { message: e.message }), 'error'),
  });

  const value = parseDecimalInput(amount);
  const valid = name.trim() !== '' && typeof value === 'string' && Number(value) > 0 && day !== '';
  const submit = () => {
    if (!valid) return;
    save.mutate({ name: name.trim(), amount: value, spent_on: day, notes: notes.trim() || null });
  };

  return (
    <Dialog
      title={t('expenses.new')}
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
        <Field label={t('expenses.name')} className="sm:col-span-2">
          <input className={inputClass} value={name} maxLength={200} onChange={(e) => setName(e.target.value)} />
        </Field>
        <Field label={t('expenses.amount')}>
          <DecimalInput value={amount} onChange={setAmount} />
        </Field>
        <Field label={t('expenses.date')}>
          <input type="date" className={inputClass} value={day} onChange={(e) => setDay(e.target.value)} />
        </Field>
      </div>
      <Field label={t('expenses.notes')}>
        <textarea className={inputClass} rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />
      </Field>
    </Dialog>
  );
}
