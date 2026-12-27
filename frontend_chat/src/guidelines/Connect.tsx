// A personal key for the service's MCP server, so that an assistant such as Claude Code can search the documents too.
import { useState } from 'react';
import { Notice } from '../agents/ui';
import { plainButton, primaryButton } from '../components/patient/Panel';
import { formatTime } from '../services/format';
import { makeKey } from './api';
import { fieldClass } from './bits';
import type { Key } from './types';

const TOOLS = [
  ['search_guidelines', 'Searches the USPSTF and CDC passages by meaning and by words.'],
  ['search_coverage', 'Searches Medicare’s coverage decisions the same way.'],
  ['find_document', 'Finds documents by number or title, with their headings.'],
  ['read_section', 'Reads the whole section around a passage, with its conditions and exceptions.'],
  ['ask_guidelines', 'Answers a question with passages. It uses a language model, so each call counts toward the daily limit.'],
];

const command = ({ url, key }: Key) =>
  `claude mcp add --transport http carepath-guidelines ${url} --header "Authorization: Bearer ${key}"`;

function Copy({ text, what }: { text: string; what: string }) {
  const [said, setSaid] = useState('');
  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setSaid('Copied');
    } catch {
      setSaid('Could not copy. Select the text and copy it yourself.');
    }
  }
  return (
    <span className="flex flex-wrap items-center gap-3">
      <button type="button" className={plainButton} onClick={() => void copy()}>Copy {what}</button>
      <span role="status" className="text-sm text-gray-700">{said}</span>
    </span>
  );
}

export default function Connect() {
  const [made, setMade] = useState<Key | null>(null);
  const [waiting, setWaiting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function make() {
    setWaiting(true);
    setError(null);
    setMade(null);
    try {
      setMade(await makeKey());
    } catch (caught) {
      setError((caught as Error).message);
    }
    setWaiting(false);
  }

  return (
    <div className="space-y-4">
      <section aria-labelledby="guide-connect" className="space-y-3 rounded-xl border border-gray-200 bg-white p-4 wrap-break-word sm:p-5">
        <h3 id="guide-connect" className="text-lg font-semibold text-gray-900">Connect your assistant</h3>
        <p className="max-w-prose text-sm text-gray-800">
          The search is also an MCP server. Make a personal key, and Claude Code or another MCP client can use these documents.
          The key is shown only once and ends after a few days. Keep it to yourself.
        </p>
        <button type="button" className={primaryButton} disabled={waiting} onClick={() => void make()}>
          {waiting ? 'Making a key…' : made ? 'Make another key' : 'Make a key'}
        </button>
        <p role="status" className="text-sm text-gray-700 empty:sr-only">
          {waiting ? 'This can take up to half a minute if the service was asleep.' : made ? 'Your key is ready. Copy it now.' : ''}
        </p>
        {error && <Notice tone="bad" role="alert">{error}</Notice>}
        {made && (
          <div className="space-y-4">
            <div className="space-y-2">
              <label htmlFor="guide-key" className="block text-sm font-semibold text-gray-900">Your key</label>
              <input id="guide-key" readOnly className={`${fieldClass} font-mono text-sm!`} value={made.key} onFocus={(event) => event.target.select()} />
              <p className="text-sm text-gray-700">
                Ends on <time dateTime={made.expires_at}>{formatTime(made.expires_at)}</time>.
              </p>
              <Copy key={made.key} text={made.key} what="the key" />
            </div>
            <div className="space-y-2">
              <h4 className="text-sm font-semibold text-gray-900">For Claude Code, run this</h4>
              <pre aria-label="The command" tabIndex={0} className="rounded-lg bg-gray-900 p-3 text-xs break-all whitespace-pre-wrap text-gray-100 focus-visible:outline-3 focus-visible:outline-blue-300">{command(made)}</pre>
              <Copy key={made.key} text={command(made)} what="the command" />
            </div>
          </div>
        )}
      </section>
      <section aria-labelledby="guide-tools" className="rounded-xl border border-gray-200 bg-white p-4 wrap-break-word sm:p-5">
        <h3 id="guide-tools" className="text-lg font-semibold text-gray-900">The tools it gets</h3>
        <dl className="mt-3 space-y-3 text-sm">
          {TOOLS.map(([name, does]) => (
            <div key={name}>
              <dt className="font-mono font-semibold text-gray-900">{name}</dt>
              <dd className="text-gray-800">{does}</dd>
            </div>
          ))}
        </dl>
      </section>
    </div>
  );
}
