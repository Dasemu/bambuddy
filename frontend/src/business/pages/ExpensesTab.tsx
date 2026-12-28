import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import { Pencil, Plus, Trash2 } from 'lucide-react';
import { Button } from '../../components/Button';
import { Card } from '../../components/Card';
import { ConfirmModal } from '../../components/ConfirmModal';
import { useToast } from '../../contexts/ToastContext';
import { businessApi, EXPENSE_CATEGORIES, type Expense, type ExpenseCategory, type ExpenseIn } from '../api';
import { Dialog } from '../components/Dialog';
import { DecimalInput, Field, inputClass } from '../components/fields';
import { decimalToInput, formatEur, nowLocal, parseDecimalInput } from '../format';
import { BUSINESS_NS } from '../i18n/register';

/** "2026-12-28" as a local date; new Date() alone would read it as UTC. */
const formatDay = (day: string) => new Date(`${day}T00:00`).toLocaleDateString('es-ES');

/** What the business paid for, newest first. Spools come from the inventory. */
export function ExpensesTab() {
  const { t } = useTranslation(BUSINESS_NS);
  const { showToast } = useToast();
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState<Expense | 'new' | null>(null);
  const [deleting, setDeleting] = useState<Expense | null>(null);
  const expenses = useQuery({ queryKey: ['business', 'expenses'], queryFn: businessApi.getExpenses });
  const excluded = useQuery({ queryKey: ['business', 'expenses', 'excluded'], queryFn: businessApi.getExcludedSpools });
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ['business'] });
  const remove = useMutation({
    mutationFn: (id: number) => businessApi.deleteExpense(id),
    onSuccess: () => {
      setDeleting(null);
      refresh();
    },
    onError: (e: Error) => showToast(t('common.error', { message: e.message }), 'error'),
  });
  const restore = useMutation({
    mutationFn: (id: number) => businessApi.restoreExpense(id),
    onSuccess: refresh,
    onError: (e: Error) => showToast(t('common.error', { message: e.message }), 'error'),
  });

  return (
    <div className="space-y-4">
      <Button onClick={() => setEditing('new')}>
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
                  {[formatDay(expense.spent_on), t(`expenses.categories.${expense.category}`), expense.shop, expense.notes]
                    .filter(Boolean)
                    .join(' · ')}
                </div>
              </div>
              <span className="text-white tabular-nums whitespace-nowrap">{formatEur(expense.amount)}</span>
              <Button variant="ghost" size="sm" aria-label={t('common.edit')} onClick={() => setEditing(expense)}>
                <Pencil className="w-4 h-4" />
              </Button>
              <Button variant="ghost" size="sm" aria-label={t('common.delete')} onClick={() => setDeleting(expense)}>
                <Trash2 className="w-4 h-4" />
              </Button>
            </div>
          ))}
        </Card>
      )}
      {!!excluded.data?.length && (
        <Card className="p-4 space-y-2">
          <h3 className="font-semibold text-white">{t('expenses.excluded')}</h3>
          <p className="text-xs text-bambu-gray">{t('expenses.excludedHelp')}</p>
          {excluded.data.map((expense) => (
            <div key={expense.id} className="flex items-center justify-between gap-3 text-sm text-bambu-gray-light">
              <span className="truncate">{expense.name}</span>
              <Button variant="secondary" size="sm" disabled={restore.isPending} onClick={() => restore.mutate(expense.id)}>
                {t('expenses.restore')}
              </Button>
            </div>
          ))}
        </Card>
      )}
      {editing && <ExpenseDialog expense={editing === 'new' ? null : editing} onClose={() => setEditing(null)} onSaved={refresh} />}
      {deleting && (
        <ConfirmModal
          title={deleting.name}
          message={t(deleting.spool_ref === null ? 'expenses.deleteConfirm' : 'expenses.deleteSpoolConfirm')}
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

/** Record a cost or correct one. A spool's own data is changed in the inventory. */
function ExpenseDialog({ expense, onClose, onSaved }: { expense: Expense | null; onClose: () => void; onSaved: () => void }) {
  const { t } = useTranslation(BUSINESS_NS);
  const { showToast } = useToast();
  const isSpool = expense?.spool_ref != null;
  const [name, setName] = useState(expense?.name ?? '');
  const [amount, setAmount] = useState(decimalToInput(expense?.amount));
  const [day, setDay] = useState(() => expense?.spent_on ?? nowLocal().slice(0, 10));
  const [category, setCategory] = useState<ExpenseCategory>(!expense || expense.category === 'spool' ? 'part' : expense.category);
  const [shop, setShop] = useState(expense?.shop ?? '');
  const [notes, setNotes] = useState(expense?.notes ?? '');
  const save = useMutation({
    mutationFn: (data: ExpenseIn) => {
      if (!expense) return businessApi.createExpense(data);
      return businessApi.updateExpense(expense.id, isSpool ? { spent_on: data.spent_on, notes: data.notes } : data);
    },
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
    save.mutate({ name: name.trim(), amount: value, spent_on: day, category, shop: shop.trim() || null, notes: notes.trim() || null });
  };

  return (
    <Dialog
      title={expense?.name ?? t('expenses.new')}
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
      <p className="text-sm text-bambu-gray">
        {t(isSpool ? 'expenses.spoolEdit' : 'expenses.spoolHint')}{' '}
        <Link to="/inventory" className="text-bambu-green hover:underline">
          {t('expenses.openInventory')}
        </Link>
      </p>
      <div className="grid gap-4 sm:grid-cols-2">
        {!isSpool && (
          <>
            <Field label={t('expenses.name')} className="sm:col-span-2">
              <input className={inputClass} value={name} maxLength={200} onChange={(e) => setName(e.target.value)} />
            </Field>
            <Field label={t('expenses.category')}>
              <select className={inputClass} value={category} onChange={(e) => setCategory(e.target.value as ExpenseCategory)}>
                {EXPENSE_CATEGORIES.map((c) => (
                  <option key={c} value={c}>
                    {t(`expenses.categories.${c}`)}
                  </option>
                ))}
              </select>
            </Field>
            <Field label={t('expenses.amount')}>
              <DecimalInput value={amount} onChange={setAmount} />
            </Field>
            <Field label={t('expenses.shop')}>
              <input className={inputClass} value={shop} maxLength={200} onChange={(e) => setShop(e.target.value)} />
            </Field>
          </>
        )}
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
