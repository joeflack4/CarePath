// How dates, amounts and lab flags are written on the pages.

export function formatDay(value) {
  // A plain date has no time zone, so read it as local instead of UTC
  const date = new Date(value.length === 10 ? `${value}T00:00` : value);
  return date.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
}

export function formatTime(value) {
  const date = new Date(value);
  const year = date.getFullYear() === new Date().getFullYear() ? {} : { year: 'numeric' };
  return date.toLocaleString('en-US', { month: 'short', day: 'numeric', ...year, hour: 'numeric', minute: '2-digit' });
}

export function formatSeconds(seconds) {
  if (seconds === null) return 'None';
  return seconds < 120 ? `${seconds} s` : `${(seconds / 60).toFixed(1)} min`;
}

const UNITS = { 'kg/m2': 'kg/m²', '10*3/uL': '×10³/µL' };

export function formatUnit(unit) {
  return UNITS[unit] || unit || '';
}

export function ordinal(number) {
  const n = Math.floor(number);
  const suffix = n % 100 >= 11 && n % 100 <= 13 ? 'th' : { 1: 'st', 2: 'nd', 3: 'rd' }[n % 10] || 'th';
  return `${n}${suffix}`;
}

export function formatPercentile(value) {
  if (value == null) return null;
  if (value < 1) return 'below 1st percentile';
  if (value > 99) return 'above 99th percentile';
  return `${ordinal(value)} percentile`;
}

export function resultValue(result) {
  return result.value == null ? result.text : `${result.value} ${formatUnit(result.unit)}`.trim();
}

// A mark for each flag, so that colour is never the only sign
export function flagMark(result) {
  if (!result.abnormal) return '';
  if (result.flag.startsWith('H')) return '▲';
  if (result.flag.startsWith('L')) return '▼';
  return '◆';
}
