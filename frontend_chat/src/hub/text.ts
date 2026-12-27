// HL7 and X12 are shown with one segment on each line, and sent back with their own separators.

export interface Shown {
  text: string;
  /** What was typed, as it's sent: an unchanged text comes back exactly as it was */
  back: (text: string) => string;
}

export function asLines(raw: string, kind: string): Shown {
  const found = kind === 'claim' ? /~(\r\n|\r|\n)?/.exec(raw) : /\r\n|\r|\n/.exec(raw);
  const separator = found?.[0] ?? (kind === 'claim' ? '~' : kind === 'hl7' ? '\r' : '\n');
  // The end after the last segment isn't an empty line of its own
  const tail = raw.endsWith(separator) ? separator : kind === 'claim' && raw.endsWith('~') ? '~' : '';
  const lines = raw.slice(0, raw.length - tail.length).split(separator);
  return {
    text: lines.join('\n').replace(/\r\n?/g, '\n'),
    back: (text) => {
      const typed = text.split('\n');
      // A "~" typed at the end of a claim's line is the separator itself
      return (kind === 'claim' ? typed.map((line) => line.replace(/~$/, '')) : typed).join(separator) + tail;
    },
  };
}

export interface Change { mark: ' ' | '-' | '+'; line: string }

/** The two texts, line by line: what stayed, what went and what came */
export function compare(before: string, after: string): Change[] {
  const a = before.split('\n');
  const b = after.split('\n');
  if (a.length * b.length > 250_000) return [...a.map((line) => ({ mark: '-' as const, line })), ...b.map((line) => ({ mark: '+' as const, line }))];
  // The longest run of lines in common, from each pair of places on
  const same = Array.from({ length: a.length + 1 }, () => new Array<number>(b.length + 1).fill(0));
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) same[i][j] = a[i] === b[j] ? same[i + 1][j + 1] + 1 : Math.max(same[i + 1][j], same[i][j + 1]);
  }
  const changes: Change[] = [];
  let i = 0;
  let j = 0;
  while (i < a.length || j < b.length) {
    if (i < a.length && j < b.length && a[i] === b[j]) { changes.push({ mark: ' ', line: a[i] }); i++; j++; }
    else if (j >= b.length || (i < a.length && same[i + 1][j] >= same[i][j + 1])) changes.push({ mark: '-', line: a[i++] });
    else changes.push({ mark: '+', line: b[j++] });
  }
  return changes;
}
