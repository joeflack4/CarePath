// A patient's messages from the clinic. The admin can read them too, without marking any as read.
import { useEffect, useRef, useState } from 'react';
import { time } from '../agents/format';
import type { InboxMessage } from '../agents/types';
import { Badge, ErrorNote, Loading } from '../agents/ui';
import useLoad from '../agents/useLoad';
import { fetchInbox, markRead } from './api';

const WRITERS: Record<InboxMessage['written_by'], string> = {
  standard: 'Standard wording',
  model: 'Written by an AI model and approved by a person',
  person: 'Written by a person at the clinic',
};

function Message({ message, unread, onOpen }: { message: InboxMessage; unread: boolean; onOpen: () => void }) {
  const [open, setOpen] = useState(false);
  const id = `message-${message.id}`;

  function toggle() {
    if (!open) onOpen();
    setOpen(!open);
  }

  return (
    <li className={`border-l-4 ${unread ? 'border-l-blue-600 bg-blue-50/50' : 'border-l-transparent'}`}>
      <h3>
        <button
          type="button"
          aria-expanded={open}
          aria-controls={id}
          onClick={toggle}
          className="flex w-full items-start gap-3 px-4 py-3 text-left hover:bg-gray-50 focus-visible:outline-3 focus-visible:-outline-offset-3 focus-visible:outline-blue-300"
        >
          <span aria-hidden="true" className="w-3 shrink-0 text-gray-500">{open ? '▾' : '▸'}</span>
          <span className="min-w-0 flex-1">
            <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
              {unread && <Badge tone="info">Unread</Badge>}
              <span className={`break-words text-gray-900 ${unread ? 'font-bold' : 'font-medium'}`}>{message.title}</span>
            </span>
            <span className="mt-1 block text-sm font-normal text-gray-600">{time(message.at)}. {WRITERS[message.written_by]}.</span>
          </span>
        </button>
      </h3>
      <p id={id} hidden={!open} className="pr-4 pb-4 pl-10 break-words whitespace-pre-wrap text-gray-900">{message.text}</p>
    </li>
  );
}

interface Props {
  admin: boolean;
  mrn: string;
  name?: string;
  unread: number; // The count on the tab. A change means there may be a new message
  onRead: () => void;
}

export default function InboxPage({ admin, mrn, name, unread, onRead }: Props) {
  const { data, error, reload } = useLoad(`inbox/${mrn}`, () => fetchInbox(admin ? mrn : undefined));
  const [opened, setOpened] = useState<ReadonlySet<string>>(new Set()); // Read here, before the list says so
  const count = useRef(unread);

  useEffect(() => {
    if (count.current === unread) return;
    count.current = unread;
    reload();
  }, [unread, reload]);

  async function open(message: InboxMessage) {
    if (admin || message.read || opened.has(message.id)) return;
    setOpened((old) => new Set(old).add(message.id));
    try {
      await markRead(message.id);
      onRead();
    } catch {
      setOpened((old) => new Set([...old].filter((id) => id !== message.id)));
    }
  }

  return (
    <div className="space-y-4">
      <header>
        <h2 className="text-2xl font-bold text-gray-900">Inbox</h2>
        <p className="mt-1 max-w-prose text-gray-700">
          {admin
            ? `The messages ${name || 'this patient'} has received. You can read them here, and they stay unread for the patient.`
            : 'Messages from the clinic. They stay in this app.'}
        </p>
      </header>

      {error && <ErrorNote error={error} onRetry={reload} />}
      {!data && !error && <Loading what="the messages" />}
      {data && data.items.length === 0 && (
        <p className="rounded-xl border border-gray-200 bg-white p-5 text-gray-800">
          No messages yet. Notes about new lab results will show up here. Nothing is ever sent outside this app: no email
          and no text message.
        </p>
      )}
      {data && data.items.length > 0 && (
        <ul aria-label="Messages" className="divide-y divide-gray-200 overflow-hidden rounded-xl border border-gray-200 bg-white">
          {data.items.map((message) => (
            <Message key={message.id} message={message} unread={!message.read && !opened.has(message.id)}
              onOpen={() => void open(message)} />
          ))}
        </ul>
      )}
    </div>
  );
}
