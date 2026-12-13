import { describe, expect, it } from 'vitest';
import {
  formatCompactNumber,
  formatCurrency,
  formatDateTime,
  formatInteger,
  formatShortDate,
  parseAmount,
} from './format.ts';

describe('format utilities', () => {
  it('formats decimal currency strings with default USD fallback', () => {
    expect(formatCurrency('1234.5', 'USD')).toBe('$1,234.50');
    expect(formatCurrency('99.9', null)).toBe('$99.90');
    expect(formatCurrency(0, 'EUR')).toBe('€0.00');
    expect(formatCurrency('5847.00', 'VND')).toBe('₫5,847');
    expect(formatCurrency('1000.00', 'JPY')).toBe('¥1,000');
  });

  it('handles non-numeric currency strings safely', () => {
    expect(formatCurrency('not-a-number', 'USD')).toBe('$0.00');
  });

  it('parses decimal string amounts safely', () => {
    expect(parseAmount('425.75')).toBe(425.75);
    expect(parseAmount('invalid')).toBe(0);
  });

  it('formats integers and compact numbers', () => {
    expect(formatInteger(12450)).toBe('12,450');
    expect(formatCompactNumber(1250)).toBe('1.3K');
    expect(formatCompactNumber(42)).toBe('42');
  });

  it('formats YYYY-MM-DD dates in UTC without timezone drift', () => {
    expect(formatShortDate('2026-12-01')).toBe('Dec 1');
  });

  it('formats nullable timestamps cleanly', () => {
    expect(formatDateTime(null)).toBe('—');
    expect(formatDateTime('2026-12-01T14:30:00.000Z')).toContain('2026');
  });
});
