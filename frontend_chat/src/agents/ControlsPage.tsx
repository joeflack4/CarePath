// The person's own switches: which tools the agent may use, which need approval, and a pause.
import { useState } from 'react';
import { plainButton, primaryButton } from '../components/patient/Panel';
import { fetchControls, saveControls } from './api';
import { toolName, words } from './format';
import type { Controls, ControlsChange, Setting, ToolControl } from './types';
import { Badge, ErrorNote, Loading, Panel } from './ui';
import useLoad from './useLoad';

const SETTINGS: Record<Setting, { label: string; means: string }> = {
  on: { label: 'On', means: 'It may use it.' },
  ask: { label: 'Ask', means: 'It waits for your approval.' },
  off: { label: 'Off', means: 'It is refused, and hands the case to a person.' },
};

const RISKS: Record<ToolControl['risk'], string> = {
  read: 'Reads only', low: 'Low risk', medium: 'Medium risk', high: 'High risk',
};

function Tool({ tool, disabled, onSet }: { tool: ToolControl; disabled: boolean; onSet: (setting: Setting) => void }) {
  return (
    <li className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 py-4">
      <div className="min-w-0 flex-1 basis-56">
        <p className="font-medium text-gray-900">{tool.what}</p>
        <p className="mt-1 flex flex-wrap items-center gap-2 text-sm text-gray-600">
          <Badge tone={tool.risk === 'high' ? 'bad' : tool.risk === 'medium' ? 'warn' : 'plain'}>{RISKS[tool.risk] ?? words(tool.risk)}</Badge>
          Normally {SETTINGS[tool.normal].label.toLowerCase()}
        </p>
      </div>
      {tool.name === 'finish' ? <p className="text-sm font-medium text-gray-800">Always on</p> : (
        <fieldset disabled={disabled}>
          <legend className="sr-only">{tool.what}</legend>
          <div className="flex overflow-hidden rounded-lg border border-gray-400">
            {(Object.keys(SETTINGS) as Setting[]).map((setting) => (
              <label
                key={setting}
                className="cursor-pointer border-l border-gray-400 bg-white px-4 py-2 text-sm font-medium text-gray-800 first:border-l-0 has-checked:bg-blue-600 has-checked:text-white has-focus-visible:underline has-focus-visible:underline-offset-4"
              >
                <input
                  type="radio"
                  name={`tool-${tool.name}`}
                  className="sr-only"
                  checked={tool.setting === setting}
                  onChange={() => onSet(setting)}
                />
                {SETTINGS[setting].label}
              </label>
            ))}
          </div>
        </fieldset>
      )}
    </li>
  );
}

export default function ControlsPage() {
  const loaded = useLoad('controls', fetchControls);
  const [saved, setSaved] = useState<Controls | null>(null);
  const [saving, setSaving] = useState(false);
  const [note, setNote] = useState('');
  const [error, setError] = useState<unknown>(null);
  const controls = saved ?? loaded.data;

  if (!controls) return loaded.error ? <ErrorNote error={loaded.error} onRetry={loaded.reload} /> : <Loading what="your controls" />;
  const { paused, tools } = controls;

  async function save(change: ControlsChange, done: string) {
    setSaving(true);
    setError(null);
    setNote('');
    try {
      setSaved(await saveControls(change));
      setNote(done);
    } catch (e) {
      setError(e);
    }
    setSaving(false);
  }

  const normal = !paused && tools.every((t) => t.setting === t.normal);
  const backToNormal = () => void save(
    { paused: false, tools: Object.fromEntries(tools.filter((t) => t.name !== 'finish').map((t) => [t.name, t.normal])) },
    'Everything is back to normal.',
  );

  return (
    <>
      <div>
        <h3 className="text-xl font-semibold text-gray-900">Controls</h3>
        <p className="mt-1 max-w-prose text-gray-700">
          These switches affect only your own cases, not other visitors’ and not the recorded runs. The server checks them every
          time the agent tries something, whatever the agent was told.
        </p>
      </div>
      <p role="status" className={note ? 'rounded-lg border border-blue-300 bg-blue-50 px-4 py-3 text-sm text-blue-900' : 'sr-only'}>{note}</p>
      {error !== null && <ErrorNote error={error} doing="save" />}

      <Panel heading="h4" id="pause" title="Pause">
        <p className="mb-3 text-sm text-gray-800">
          {paused ? 'Your cases are paused. Each one stops at its next step, and no new one can start.' : 'Stop every one of your cases at its next step.'}
        </p>
        {paused && <p className="mb-3"><Badge tone="warn">Paused</Badge></p>}
        <button type="button" className={paused ? primaryButton : plainButton} disabled={saving}
          onClick={() => void save({ paused: !paused }, paused ? 'The pause is off.' : 'Your cases are paused.')}>
          {paused ? 'Resume' : 'Pause my cases'}
        </button>
      </Panel>

      <Panel heading="h4" id="tools" title="What the agent may do" action={
        <button type="button" className={plainButton} disabled={saving || normal} onClick={backToNormal}>Back to normal</button>
      }>
        <ul className="text-sm text-gray-700">
          {(Object.keys(SETTINGS) as Setting[]).map((s) => <li key={s}><strong className="text-gray-900">{SETTINGS[s].label}:</strong> {SETTINGS[s].means}</li>)}
        </ul>
        <ul className="mt-2 divide-y divide-gray-100">
          {tools.map((tool) => (
            <Tool key={tool.name} tool={tool} disabled={saving}
              onSet={(setting) => void save({ tools: { [tool.name]: setting } }, `${toolName(tool.name)}: ${SETTINGS[setting].label.toLowerCase()}.`)} />
          ))}
        </ul>
      </Panel>
    </>
  );
}
