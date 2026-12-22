// The small pieces the Agents pages share, on top of the app's Panel and DataTable.
import type { ComponentType, ReactNode } from 'react';
import DataTableJsx from '../components/patient/DataTable';
import PanelJsx, { linkButton } from '../components/patient/Panel';
import { explain, type Tone } from './format';

export const Panel = PanelJsx as ComponentType<{
  id: string; title: string; action?: ReactNode; children: ReactNode; className?: string; heading?: 'h2' | 'h3' | 'h4';
}>;
export const DataTable = DataTableJsx as ComponentType<{ caption: string; columns: string[]; children: ReactNode }>;

const TONES: Record<Tone, string> = {
  good: 'border-green-300 bg-green-50 text-green-900',
  bad: 'border-red-300 bg-red-50 text-red-900',
  warn: 'border-amber-300 bg-amber-50 text-amber-900',
  info: 'border-blue-300 bg-blue-50 text-blue-900',
  plain: 'border-gray-300 bg-gray-50 text-gray-800',
};

/** A label in words, so that colour is never the only sign */
export function Badge({ tone = 'plain', children }: { tone?: Tone; children: ReactNode }) {
  return <span className={`inline-block rounded-md border px-2 py-0.5 text-sm font-medium ${TONES[tone]}`}>{children}</span>;
}

export function Notice({ tone = 'info', children, role }: { tone?: Tone; children: ReactNode; role?: 'status' | 'alert' }) {
  return <div role={role} className={`rounded-lg border px-4 py-3 text-sm ${TONES[tone]}`}>{children}</div>;
}

export function ErrorNote({ error, doing, onRetry }: { error: unknown; doing?: Parameters<typeof explain>[1]; onRetry?: () => void }) {
  return (
    <Notice tone="bad" role="alert">
      {explain(error, doing)}
      {onRetry && <> <button type="button" className={linkButton} onClick={onRetry}>Try again</button></>}
    </Notice>
  );
}

export function Loading({ what }: { what: string }) {
  return <p role="status" className="py-24 text-center text-gray-600">Loading {what}…</p>;
}

export function Back({ href, children }: { href: string; children: ReactNode }) {
  return <p><a className={linkButton} href={href}><span aria-hidden="true">← </span>{children}</a></p>;
}
