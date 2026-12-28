/** Display helpers. Values arrive as decimal strings and are only formatted
 *  here, never used in arithmetic. */

import { parseUTCDate } from '../utils/date';

const LOCALE = 'es-ES';

const eur = new Intl.NumberFormat(LOCALE, { style: 'currency', currency: 'EUR' });
const eurPrecise = new Intl.NumberFormat(LOCALE, {
  style: 'currency',
  currency: 'EUR',
  minimumFractionDigits: 2,
  maximumFractionDigits: 4,
});

function toNumber(value: string | null | undefined): number | null {
  if (value === null || value === undefined || value === '') return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

/** "12.3456" -> "12,35 €"; null -> "—". */
export function formatEur(value: string | null | undefined, precise = false): string {
  const n = toNumber(value);
  if (n === null) return '—';
  return (precise ? eurPrecise : eur).format(n);
}

/** "85.5000" -> "85,5". */
export function formatDecimal(value: string | null | undefined, maxDigits = 2): string {
  const n = toNumber(value);
  if (n === null) return '—';
  return new Intl.NumberFormat(LOCALE, { maximumFractionDigits: maxDigits }).format(n);
}

export function formatPct(value: string | null | undefined): string {
  const n = toNumber(value);
  if (n === null) return '—';
  return `${new Intl.NumberFormat(LOCALE, { maximumFractionDigits: 1 }).format(n)} %`;
}

export function formatDuration(seconds: number): string {
  const minutes = Math.round(seconds / 60);
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return h ? `${h} h ${String(m).padStart(2, '0')} min` : `${m} min`;
}

/** The API sends UTC with no zone mark; shown in the local time. */
export function formatDateTime(iso: string): string {
  const d = parseUTCDate(iso);
  if (!d || Number.isNaN(d.getTime())) return iso;
  return new Intl.DateTimeFormat(LOCALE, { dateStyle: 'medium', timeStyle: 'short' }).format(d);
}

/** Only the time of the day: "23:54". */
export function formatTime(iso: string): string {
  const d = parseUTCDate(iso);
  if (!d || Number.isNaN(d.getTime())) return iso;
  return new Intl.DateTimeFormat(LOCALE, { timeStyle: 'short' }).format(d);
}

/** What the person typed, as a decimal string the API accepts: "1,5" -> "1.5",
 *  "" -> null. Returns undefined when the text is not a number. */
export function parseDecimalInput(text: string): string | null | undefined {
  const t = text.trim().replace(/\s/g, '').replace(',', '.');
  if (t === '') return null;
  return /^\d+(\.\d+)?$/.test(t) ? t : undefined;
}

/** A decimal string from the API shown in a form field: "12.5000" -> "12,5". */
export function decimalToInput(value: string | null | undefined): string {
  if (value === null || value === undefined) return '';
  const [int, frac = ''] = value.split('.');
  const trimmed = frac.replace(/0+$/, '');
  return trimmed ? `${int},${trimmed}` : int;
}

/** Local "now" as the value of a datetime-local field. */
export function nowLocal(): string {
  const d = new Date();
  d.setMinutes(d.getMinutes() - d.getTimezoneOffset());
  return d.toISOString().slice(0, 16);
}

/** "2026-12" -> "dic 2026". */
export function formatMonth(month: string): string {
  const [y, m] = month.split('-').map(Number);
  return new Intl.DateTimeFormat(LOCALE, { month: 'short', year: 'numeric' }).format(new Date(y, m - 1, 1));
}

/** The YYYY-MM months from n−1 months before the current one up to it. */
export function monthsBack(n: number, today = new Date()): { first: string; last: string } {
  const key = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
  const start = new Date(today.getFullYear(), today.getMonth() - (n - 1), 1);
  return { first: key(start), last: key(today) };
}
