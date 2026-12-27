// Sending: the ready-made sample files, or a file from the computer.
import { useRef, useState, type DragEvent } from 'react';
import { Notice, Panel } from '../agents/ui';
import { linkButton, plainButton, primaryButton } from '../components/patient/Panel';
import { fetchSample, sendFile, sendSample, type What } from './api';
import type { Kind, Sent } from './types';
import { KIND, KINDS } from './words';

const MAX_BYTES = 200_000; // As HUB_MAX_FILE_BYTES in config.yaml, which the server holds to
const BUTTONS: { what: What; label: string }[] = [
  { what: 'good', label: 'Send a good file' },
  { what: 'mistakes', label: 'Send one with mistakes' },
  { what: 'repeat', label: 'Send the same file again' },
];

const counted = (sent: Sent) => `${sent.records.length} record${sent.records.length === 1 ? '' : 's'}`;

function save(name: string, text: string) {
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob([text], { type: 'text/plain' }));
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

export default function Send({ onSent }: { onSent: () => void }) {
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ text: string; bad?: boolean } | null>(null);
  const [over, setOver] = useState(false);
  const picker = useRef<HTMLInputElement>(null);

  async function run(doing: string, work: () => Promise<string>, sends = true) {
    if (busy) return;
    setBusy(true);
    setNote({ text: doing });
    try {
      setNote({ text: await work() });
      if (sends) onSent();
    } catch (error) {
      setNote({ text: (error as Error).message, bad: true });
    } finally {
      setBusy(false);
    }
  }

  const sample = (kind: Kind, what: What) => run('Sending…', async () => {
    const sent = await sendSample(kind, what);
    return `Sent ${KIND[kind].name.toLowerCase()}: ${counted(sent)}. Watch them move through the steps above and in the list below.`;
  });

  const download = (kind: Kind, what: What) => run('Getting the sample…', async () => {
    const file = await fetchSample(kind, what);
    save(file.name, file.text);
    return `Downloaded ${file.name}.`;
  }, false);

  function take(file: File | undefined) {
    if (!file) return;
    if (file.size > MAX_BYTES) {
      setNote({ text: `${file.name} is too big. The most is ${MAX_BYTES / 1000} kB.`, bad: true });
      return;
    }
    void run(`Sending ${file.name}…`, async () => {
      const sent = await sendFile(file.name, await file.text());
      return `${file.name} was recognised as ${KIND[sent.kind].name.toLowerCase()} (${KIND[sent.kind].format}): ${counted(sent)} received.`;
    });
  }

  function drop(event: DragEvent) {
    event.preventDefault();
    setOver(false);
    take(event.dataTransfer.files[0]);
  }

  return (
    <Panel id="hub-send" title="Send data in">
      <div className="grid gap-4 md:grid-cols-3">
        {KINDS.map((kind) => (
          <div key={kind} role="group" aria-label={`${KIND[kind].name} (${KIND[kind].format})`} className="flex flex-col gap-2 rounded-lg border border-gray-200 p-3">
            <h4 className="font-semibold text-gray-900">{KIND[kind].name} <span className="text-sm font-normal text-gray-600">{KIND[kind].format}</span></h4>
            {BUTTONS.map(({ what, label }) => (
              <button key={what} type="button" className={what === 'good' ? primaryButton : plainButton} onClick={() => void sample(kind, what)} aria-disabled={busy}>
                {label}
              </button>
            ))}
            <p className="text-sm text-gray-600">
              Download:{' '}
              <button type="button" className={linkButton} onClick={() => void download(kind, 'good')} aria-label={`Download the good ${KIND[kind].name.toLowerCase()} sample`}>good sample</button>
              {' · '}
              <button type="button" className={linkButton} onClick={() => void download(kind, 'mistakes')} aria-label={`Download the ${KIND[kind].name.toLowerCase()} sample with mistakes`}>with mistakes</button>
            </p>
          </div>
        ))}
      </div>
      <div
        onDragOver={(event) => { event.preventDefault(); setOver(true); }}
        onDragLeave={() => setOver(false)}
        onDrop={drop}
        className={`mt-4 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-lg border-2 border-dashed p-4 ${over ? 'border-blue-500 bg-blue-50' : 'border-gray-300'}`}
      >
        <button type="button" className={plainButton} onClick={() => picker.current?.click()} aria-disabled={busy}>Choose a file</button>
        <p className="text-sm text-gray-700">or drop one here: HL7 v2, eligibility CSV or claims, up to {MAX_BYTES / 1000} kB. Made-up data only.</p>
        <input
          ref={picker}
          type="file"
          aria-label="File to send"
          className="hidden"
          onChange={(event) => { take(event.target.files?.[0]); event.target.value = ''; }}
        />
      </div>
      <div role="status" className={note ? 'mt-3' : 'sr-only'}>
        {note && <Notice tone={note.bad ? 'bad' : 'info'}>{note.text}</Notice>}
      </div>
    </Panel>
  );
}
