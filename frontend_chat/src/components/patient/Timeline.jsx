// What is booked for a patient, soonest first, and everything that happened, newest first.
import { useState } from 'react';
import { formatDay, formatTime } from '../../services/format';
import Panel, { linkButton } from './Panel';

const SHORT = 9;

export default function Timeline({ events, appointments, fresh }) {
  const [all, setAll] = useState(false);
  const shown = all ? events : events.slice(0, SHORT);
  return (
    <Panel id="timeline" title="Timeline">
      <h3 id="upcoming-title" className="mb-2 text-sm font-semibold text-gray-900">Upcoming</h3>
      {appointments.length === 0 ? <p className="text-sm text-gray-700">Nothing is booked.</p> : (
        <ul aria-labelledby="upcoming-title" className="space-y-3">
          {appointments.map((a) => (
            <li key={a.at} className="rounded-lg border border-gray-200 bg-gray-50 p-3">
              <p className="text-sm text-gray-600">{formatTime(a.at)}</p>
              <p className="font-medium text-gray-900">{a.reason}</p>
              <p className="text-sm text-gray-700">{a.doctor}, {a.place}</p>
            </li>
          ))}
        </ul>
      )}
      <h3 className="mb-2 mt-5 text-sm font-semibold text-gray-900">Past</h3>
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
