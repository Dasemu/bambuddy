import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { ImageOff, Plus } from 'lucide-react';
import { Button } from '../../components/Button';
import { Card } from '../../components/Card';
import { businessApi, type Product } from '../api';
import { usePhoto } from '../components/usePhoto';
import { formatEur, formatPct } from '../format';
import { BUSINESS_NS } from '../i18n/register';
import { ProductDialog } from './ProductDialog';

/** The catalogue: each product with its photo, cost per piece and price. */
export function ProductsTab() {
  const { t } = useTranslation(BUSINESS_NS);
  const queryClient = useQueryClient();
  const [showInactive, setShowInactive] = useState(false);
  const [open, setOpen] = useState<number | 'new' | null>(null);
  const products = useQuery({
    queryKey: ['business', 'products', showInactive],
    queryFn: () => businessApi.getProducts(showInactive),
  });
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ['business'] });

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <Button onClick={() => setOpen('new')}>
          <Plus className="w-4 h-4" />
          {t('products.new')}
        </Button>
        <label className="flex items-center gap-2 text-sm text-bambu-gray-light sm:ml-auto">
          <input type="checkbox" checked={showInactive} onChange={(e) => setShowInactive(e.target.checked)} />
          {t('products.showInactive')}
        </label>
      </div>
      {products.isLoading && <p className="text-bambu-gray">{t('common.loading')}</p>}
      {products.data?.length === 0 && <p className="text-bambu-gray">{t('products.empty')}</p>}
      <div className="grid gap-3 grid-cols-1 sm:grid-cols-2 xl:grid-cols-3">
        {products.data?.map((p) => <ProductCard key={p.id} product={p} onOpen={() => setOpen(p.id)} />)}
      </div>
      {open !== null && <ProductDialog productId={open === 'new' ? null : open} onClose={() => setOpen(null)} onSaved={refresh} />}
    </div>
  );
}

function ProductCard({ product, onOpen }: { product: Product; onOpen: () => void }) {
  const { t } = useTranslation(BUSINESS_NS);
  const photo = usePhoto(product.id, product.has_photo);
  const price = product.cost.price;
  return (
    <Card className="flex gap-3 p-3" onClick={onOpen}>
      <div className="w-20 h-20 shrink-0 rounded-lg bg-bambu-dark flex items-center justify-center overflow-hidden">
        {photo ? <img src={photo} alt={product.name} className="w-full h-full object-cover" /> : <ImageOff className="w-6 h-6 text-bambu-gray" />}
      </div>
      <div className="min-w-0 flex-1 text-sm">
        <div className="flex items-start justify-between gap-2">
          <div className="font-medium text-white truncate">{product.name}</div>
          {!product.active && <span className="text-xs text-bambu-gray">{t('products.inactive')}</span>}
        </div>
        <div className="text-xs text-bambu-gray">
          {[product.sku, `${t('products.stockLabel')}: ${product.stock}`].filter(Boolean).join(' · ')}
        </div>
        {product.cost.cost_per_piece === null ? (
          <div className="text-bambu-gray mt-1">{t('products.noCost')}</div>
        ) : (
          <div className="mt-1 space-y-0.5">
            <div className="flex justify-between text-bambu-gray-light">
              <span>{t('products.cost')}</span>
              <span className="tabular-nums">{formatEur(product.cost.cost_per_piece)}</span>
            </div>
            {price && (
              <>
                <div className="flex justify-between text-white font-semibold">
                  <span>{t('products.price')}</span>
                  <span className="tabular-nums">{formatEur(price.price)}</span>
                </div>
                <div className="flex justify-between text-bambu-gray-light">
                  <span>{t('products.margin')}</span>
                  <span className={`tabular-nums ${Number(price.margin) < 0 ? 'text-red-400' : ''}`}>
                    {formatEur(price.margin)} · {formatPct(price.margin_pct)}
                  </span>
                </div>
              </>
            )}
          </div>
        )}
      </div>
    </Card>
  );
}
