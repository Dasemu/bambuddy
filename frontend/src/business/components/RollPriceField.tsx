import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { decimalToInput, parseDecimalInput } from '../format';
import { BUSINESS_NS } from '../i18n/register';
import { DecimalInput, Field } from './fields';

interface Props {
  costPerKg: number | null;
  labelWeight: number;
  onChange: (costPerKg: number | null) => void;
}

/** In Bambuddy's spool form: what the roll cost, as another way to type its
 *  cost per kg. Only the cost per kg is stored. */
export function RollPriceField({ costPerKg, labelWeight, onChange }: Props) {
  const { t } = useTranslation(BUSINESS_NS);
  const [typed, setTyped] = useState<string | null>(null); // while the field has the focus
  if (!(labelWeight > 0)) return null;
  const shown = costPerKg === null ? '' : decimalToInput(((costPerKg * labelWeight) / 1000).toFixed(2));

  return (
    <div onBlur={() => setTyped(null)}>
      <Field label={t('spools.rollPrice')} help={t('spools.rollPriceHelp', { grams: labelWeight })}>
        <DecimalInput
          value={typed ?? shown}
          onChange={(text) => {
            setTyped(text);
            const price = parseDecimalInput(text);
            if (price === undefined) return;
            onChange(price === null ? null : Number(((Number(price) / labelWeight) * 1000).toFixed(4)));
          }}
        />
      </Field>
    </div>
  );
}
