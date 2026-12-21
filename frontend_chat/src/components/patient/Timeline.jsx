// Everything that happened to a patient, newest first.
import { useState } from 'react';
import { formatDay, formatTime } from '../../services/format';
import Panel, { linkButton } from './Panel';

const SHORT = 9;

export default function Timeline({ events, fresh }) {
  const [all, setAll] = useState(false);
  const shown = all ? events : events.slice(0, SHORT);
  return (
    <Panel id="timeline" title="Timeline">
      {events.length === 0 && <p className="text-sm text-gray-700">Nothing has been recorded yet.</p>}
      <ol className="space-y-4">
        {shown.map((event) => (
          <li key={event.id} className={`rounded-lg ${fresh.has(event.id) ? '-mx-2 bg-blue-50 p-2' : ''}`}>
            <p className="text-sm text-gray-600">
              {event.kind === 'lab' ? formatTime(event.at) : formatDay(event.at)}
              {fresh.has(event.id) && <span className="ml-2 rounded bg-blue-600 px-1.5 py-0.5 text-xs font-medium text-white">New</span>}
            </p>
            <p className="font-medium text-gray-900">{event.title}</p>
            {event.detail && <p className="text-sm text-gray-700">{event.detail}</p>}
            {event.items.length > 0 && (
              <ul className="mt-1 text-sm text-gray-800">
                {event.items.map((item) => <li key={item}>{item.replace('10*3/uL', '×10³/µL')}</li>)}
              </ul>
            )}
          </li>
        ))}
      </ol>
      {events.length > SHORT && (
        <button type="button" className={`mt-5 ${linkButton}`} onClick={() => setAll(!all)}>
          {all ? 'Show less' : `Show all ${events.length}`}
        </button>
      )}
    </Panel>
  );
}
