import { useRef } from 'react';

/** Text with line numbers, one segment on each line. Long lines scroll sideways */
export default function Editor({ label, value, onChange, readOnly = false }: {
  label: string; value: string; onChange?: (value: string) => void; readOnly?: boolean;
}) {
  const numbers = useRef<HTMLPreElement>(null);
  const lines = value.split('\n').length;
  const rows = Math.min(Math.max(lines + 1, 4), 22);
  return (
    <div className={`flex min-w-0 overflow-hidden rounded-lg border border-gray-300 font-mono text-[13px] leading-6 focus-within:outline-3 focus-within:outline-blue-300 ${readOnly ? 'bg-gray-50' : 'bg-white'}`}>
      <pre
        ref={numbers}
        aria-hidden="true"
        className="m-0 shrink-0 overflow-hidden border-r border-gray-200 bg-gray-100 px-2 py-2 text-right font-mono text-gray-500 select-none"
        style={{ height: `${rows * 1.5 + 1}rem` }}
      >
        {Array.from({ length: lines }, (_, i) => i + 1).join('\n')}{'\n\n'}
      </pre>
      <textarea
        aria-label={label}
        value={value}
        readOnly={readOnly}
        rows={rows}
        wrap="off"
        spellCheck={false}
        autoCapitalize="off"
        autoCorrect="off"
        onChange={(event) => onChange?.(event.target.value)}
        onScroll={(event) => { if (numbers.current) numbers.current.scrollTop = event.currentTarget.scrollTop; }}
        className="min-w-0 flex-1 resize-none bg-transparent px-3 py-2 whitespace-pre text-gray-900 outline-none"
        style={{ height: `${rows * 1.5 + 1}rem` }}
      />
    </div>
  );
}
