import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Plus, Trash2 } from 'lucide-react';
import { Button } from '../../components/Button';
import { Card } from '../../components/Card';
import { ConfirmModal } from '../../components/ConfirmModal';
import { useToast } from '../../contexts/ToastContext';
import { businessApi, type Sale } from '../api';
import { Row } from '../components/fields';
import { formatDateTime, formatEur, formatPct } from '../format';
import { BUSINESS_NS } from '../i18n/register';
import { SaleDialog } from './SaleDialog';

/** Sales, newest first. Each keeps the price, cost and fee it was recorded with. */
export function SalesTab() {
  const { t } = useTranslation(BUSINESS_NS);
  const { showToast } = useToast();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [deleting, setDeleting] = useState<Sale | null>(null);
  const sales = useQuery({ queryKey: ['business', 'sales'], queryFn: businessApi.getSales });
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ['business'] });
  const remove = useMutation({
    mutationFn: (id: number) => businessApi.deleteSale(id),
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
        {t('sales.new')}
      </Button>
      {sales.isLoading && <p className="text-bambu-gray">{t('common.loading')}</p>}
      {sales.data?.length === 0 && <p className="text-bambu-gray">{t('sales.empty')}</p>}
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {sales.data?.map((sale) => (
          <Card key={sale.id} className="p-4 space-y-2">
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <div className="font-medium text-white truncate">{sale.product_name}</div>
                <div className="text-xs text-bambu-gray">
                  {formatDateTime(sale.sold_at)} · {sale.channel_name}
                </div>
              </div>
              <Button variant="ghost" size="sm" aria-label={t('common.delete')} onClick={() => setDeleting(sale)}>
                <Trash2 className="w-4 h-4" />
              </Button>
            </div>
            <div className="text-sm">
              <Row
                label={t('sales.line', { quantity: sale.quantity, price: formatEur(sale.unit_price) })}
                value={formatEur(sale.revenue)}
                strong
              />
              {Number(sale.fee) > 0 && <Row label={t('sales.fee')} value={`−${formatEur(sale.fee)}`} />}
              <Row label={t('sales.cost')} value={sale.cost === null ? t('sales.unknownCost') : `−${formatEur(sale.cost)}`} />
              {sale.profit !== null && (
                <Row label={t('sales.profit')} value={`${formatEur(sale.profit)} · ${formatPct(sale.margin_pct)}`} strong />
              )}
            </div>
            {sale.notes && <p className="text-xs text-bambu-gray">{sale.notes}</p>}
          </Card>
        ))}
      </div>
      {open && <SaleDialog onClose={() => setOpen(false)} onSaved={refresh} />}
      {deleting && (
        <ConfirmModal
          title={deleting.product_name}
          message={t('sales.deleteConfirm')}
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
