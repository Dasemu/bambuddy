import type { ReactNode } from 'react';
import { parseDecimalInput } from '../format';

export const inputClass =
  'w-full px-3 py-2 bg-bambu-dark border border-bambu-dark-tertiary rounded-lg text-white focus:border-bambu-green focus:outline-none disabled:opacity-60';

interface FieldProps {
  label: string;
  help?: string;
  children: ReactNode;
  className?: string;
}

/** A labelled form row. */
export function Field({ label, help, children, className = '' }: FieldProps) {
  return (
    <label className={`block ${className}`}>
      <span className="block text-sm text-bambu-gray-light mb-1">{label}</span>
      {children}
      {help && <span className="block text-xs text-bambu-gray mt-1">{help}</span>}
    </label>
  );
}

interface DecimalInputProps {
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  ariaLabel?: string;
  disabled?: boolean;
}

/** Text field for a decimal amount. It keeps what was typed (a comma works as
 *  the decimal separator) and marks itself invalid when it is not a number. */
export function DecimalInput({ value, onChange, placeholder, ariaLabel, disabled }: DecimalInputProps) {
  const invalid = parseDecimalInput(value) === undefined;
  return (
    <input
      type="text"
      inputMode="decimal"
      className={`${inputClass} ${invalid ? 'border-red-500' : ''}`}
      value={value}
      placeholder={placeholder}
      disabled={disabled}
      aria-label={ariaLabel}
      aria-invalid={invalid}
      onChange={(e) => onChange(e.target.value)}
    />
  );
}

interface IntInputProps {
  value: string;
  onChange: (value: string) => void;
  ariaLabel?: string;
}

export function IntInput({ value, onChange, ariaLabel }: IntInputProps) {
  const invalid = value.trim() !== '' && !/^\d+$/.test(value.trim());
  return (
    <input
      type="text"
      inputMode="numeric"
      className={`${inputClass} ${invalid ? 'border-red-500' : ''}`}
      value={value}
      aria-label={ariaLabel}
      aria-invalid={invalid}
      onChange={(e) => onChange(e.target.value)}
    />
  );
}

/** A label and a value on one line, for cost breakdowns. */
export function Row({ label, value, strong = false }: { label: string; value: string; strong?: boolean }) {
  return (
    <div className={`flex justify-between gap-4 py-1 ${strong ? 'font-semibold text-white' : 'text-bambu-gray-light'}`}>
      <span>{label}</span>
      <span className="tabular-nums text-right">{value}</span>
    </div>
  );
}
