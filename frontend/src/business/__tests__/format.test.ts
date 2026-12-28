import { describe, expect, it } from 'vitest';
import { decimalToInput, formatDateTime, formatDuration, formatEur, formatMonth, formatPct, formatTime, monthsBack, parseDecimalInput } from '../format';

const nbsp = (s: string) => s.replace(/\u00a0|\u202f/g, ' ');

describe('business format', () => {
  it('formats euros in Spanish', () => {
    expect(nbsp(formatEur('12.3456'))).toBe('12,35 €');
    expect(nbsp(formatEur('1234.5'))).toMatch(/^1\.?234,50 €$/);
    expect(nbsp(formatEur('0.0312', true))).toBe('0,0312 €');
    expect(formatEur(null)).toBe('—');
  });

  it('formats percentages and durations', () => {
    expect(nbsp(formatPct('59.8'))).toBe('59,8 %');
    expect(formatPct(null)).toBe('—');
    expect(formatDuration(7260)).toBe('2 h 01 min');
    expect(formatDuration(1800)).toBe('30 min');
  });

  it('reads API times, which have no zone mark, as UTC', () => {
    const local = (iso: string) => new Intl.DateTimeFormat('es-ES', { timeStyle: 'short' }).format(new Date(iso));
    expect(formatTime('2026-12-28T22:39:25.451660')).toBe(local('2026-12-28T22:39:25Z'));
    expect(formatDateTime('2026-12-28T22:39:25')).toBe(formatDateTime('2026-12-28T22:39:25Z'));
  });

  it('parses typed decimals, comma or dot', () => {
    expect(parseDecimalInput('1,5')).toBe('1.5');
    expect(parseDecimalInput(' 22.90 ')).toBe('22.90');
    expect(parseDecimalInput('')).toBeNull();
    expect(parseDecimalInput('1,2,3')).toBeUndefined();
    expect(parseDecimalInput('-1')).toBeUndefined();
    expect(parseDecimalInput('abc')).toBeUndefined();
  });

  it('shows API decimals in a field without trailing zeros', () => {
    expect(decimalToInput('12.5000')).toBe('12,5');
    expect(decimalToInput('3.0000')).toBe('3');
    expect(decimalToInput('0.0312')).toBe('0,0312');
    expect(decimalToInput(null)).toBe('');
  });

  it('names months and periods', () => {
    expect(formatMonth('2026-12')).toMatch(/dic.*2026/);
    expect(monthsBack(12, new Date(2026, 11, 22))).toEqual({ first: '2026-01', last: '2026-12' });
    expect(monthsBack(3, new Date(2027, 0, 5))).toEqual({ first: '2026-11', last: '2027-01' });
    expect(monthsBack(1, new Date(2026, 4, 31))).toEqual({ first: '2026-05', last: '2026-05' });
  });
});
