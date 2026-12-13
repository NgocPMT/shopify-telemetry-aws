/** Parse a numeric or decimal string into a finite number (fallback 0). */
export function parseAmount(amount: string | number): number {
  if (typeof amount === 'number') {
    return Number.isFinite(amount) ? amount : 0;
  }
  const parsed = Number.parseFloat(amount);
  return Number.isFinite(parsed) ? parsed : 0;
}

/** Format a decimal string or number as currency, defaulting to USD. */
export function formatCurrency(
  amount: string | number,
  currency?: string | null,
): string {
  const value = parseAmount(amount);
  return new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: currency || 'USD',
  }).format(value);
}

/** Format an integer with thousands separators. */
export function formatInteger(value: number): string {
  return new Intl.NumberFormat('en-US').format(value);
}

/** Format a number using compact notation (e.g. 1.3K). */
export function formatCompactNumber(value: number): string {
  return new Intl.NumberFormat('en-US', {
    notation: 'compact',
    maximumFractionDigits: 1,
  }).format(value);
}

/** Format a YYYY-MM-DD or ISO date string as a short UTC label (e.g. Dec 1). */
export function formatShortDate(isoDate: string): string {
  const dateOnlyMatch = /^(\d{4})-(\d{2})-(\d{2})$/.exec(isoDate);
  const date = dateOnlyMatch
    ? new Date(
        Date.UTC(
          Number(dateOnlyMatch[1]),
          Number(dateOnlyMatch[2]) - 1,
          Number(dateOnlyMatch[3]),
        ),
      )
    : new Date(isoDate);

  if (Number.isNaN(date.getTime())) {
    return isoDate;
  }

  return new Intl.DateTimeFormat('en-US', {
    month: 'short',
    day: 'numeric',
    timeZone: 'UTC',
  }).format(date);
}

/** Format an ISO timestamp for display, or return an em dash when null. */
export function formatDateTime(isoDate: string | null): string {
  if (!isoDate) {
    return '—';
  }
  const date = new Date(isoDate);
  if (Number.isNaN(date.getTime())) {
    return isoDate;
  }
  return new Intl.DateTimeFormat('en-US', {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  }).format(date);
}
