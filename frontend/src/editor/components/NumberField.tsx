import { useEffect, useState } from 'react';

interface NumberFieldProps {
  label: string;
  value: number;
  onCommit: (value: number) => void;
  min?: number;
  max?: number;
  className?: string;
}

const show = (value: number) => String(Math.round(value * 100) / 100);

/** A number that is applied on Enter or on leaving the field, not on every
 *  key: half-typed sizes would squash the model. Takes "12,5" as well. */
export function NumberField({ label, value, onCommit, min = -Infinity, max = Infinity, className = '' }: NumberFieldProps) {
  const [text, setText] = useState(show(value));
  useEffect(() => setText(show(value)), [value]);
  const commit = () => {
    const typed = Number(text.trim().replace(',', '.'));
    if (text.trim() === '' || !Number.isFinite(typed) || typed < min || typed > max) setText(show(value));
    else if (show(typed) !== show(value)) onCommit(typed);
  };
  return (
    <label className={`flex items-center gap-1.5 min-w-0 text-sm text-bambu-gray ${className}`}>
      <span className="shrink-0">{label}</span>
      <input
        type="text"
        inputMode="decimal"
        value={text}
        onChange={(e) => setText(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === 'Enter') commit();
          // The page's shortcuts (Delete, Ctrl+Z) are not for a text field.
          e.stopPropagation();
        }}
        className="w-full min-w-0 px-2 py-1 bg-bambu-dark border border-bambu-dark-tertiary rounded text-white text-sm focus:border-bambu-green focus:outline-none"
      />
    </label>
  );
}
