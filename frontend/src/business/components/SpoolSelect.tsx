import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { businessApi, type Spool } from '../api';
import { formatEur } from '../format';
import { BUSINESS_NS } from '../i18n/register';
import { inputClass } from './fields';

/** Pick a spool of Bambuddy's inventory, shown with the €/kg it is costed at. */
export function SpoolSelect({ value, onChange }: { value: number | null; onChange: (spool: Spool | null) => void }) {
  const { t } = useTranslation(BUSINESS_NS);
  const spools = useQuery({ queryKey: ['business', 'spools'], queryFn: businessApi.getSpools, refetchOnMount: 'always' });
  return (
    <select
      className={inputClass}
      value={value ?? ''}
      onChange={(e) => onChange(spools.data?.find((s) => String(s.spool_id) === e.target.value) ?? null)}
    >
      <option value="">{t('spools.none')}</option>
      {spools.data?.map((s) => (
        <option key={s.spool_id} value={s.spool_id}>
          {`#${s.spool_id} ${[s.brand, s.material, s.color_name].filter(Boolean).join(' · ')} (${formatEur(s.eur_per_kg)}/kg)`}
        </option>
      ))}
    </select>
  );
}
