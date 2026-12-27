// Ask a question, and get a short answer whose sentences name their passages.
import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react';
import { Notice } from '../agents/ui';
import { plainButton, primaryButton } from '../components/patient/Panel';
import { askQuestion } from './api';
import { fieldClass, PassageCard } from './bits';
import Trace from './Trace';
import type { Answer } from './types';
import { unmarked } from './words';

const EXAMPLES = [
  'Does Medicare cover a CPAP machine, and for how long at first?',
  'At what age should colorectal cancer screening start, and who pays for it?',
  'What does Medicare require before it pays for home oxygen?',
  'What does Medicare pay for a CPAP machine in dollars?',
];

const card = (n: number) => `guide-passage-${n}`;

export default function Ask() {
  const [question, setQuestion] = useState('');
  const [waiting, setWaiting] = useState(false);
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [chosen, setChosen] = useState<number | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const cards = useRef(new Map<number, HTMLLIElement>());

  async function send(text: string) {
    const asked = text.trim();
    if (waiting || asked.length < 3) return;
    setWaiting(true);
    setError(null);
    setAnswer(null);
    setChosen(null);
    try {
      setAnswer(await askQuestion(asked));
    } catch (caught) {
      setError((caught as Error).message);
    }
    setWaiting(false);
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    void send(question);
  }

  // Enter asks, and Shift+Enter starts a new line
  function onKey(event: KeyboardEvent) {
    if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) return;
    event.preventDefault();
    void send(question);
  }

  // Take the reader to the answer, unless they have gone to another sub-page
  useEffect(() => {
    if (answer && heading.current?.offsetParent) heading.current.focus();
  }, [answer]);

  function choose(n: number) {
    setChosen(n);
    const found = cards.current.get(n);
    if (!found) return;
    found.focus({ preventScroll: true });
    const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    found.scrollIntoView({ behavior: still ? 'auto' : 'smooth', block: 'nearest' });
  }

  const status = waiting
    ? 'Looking through the documents. This can take up to half a minute if the service was asleep.'
    : !answer ? '' : answer.answered ? 'The answer is ready.' : 'The documents don’t answer this.';

  return (
    <div className="space-y-5">
      <form onSubmit={submit} className="space-y-3 rounded-xl border border-gray-200 bg-white p-4 sm:p-5">
        <label htmlFor="guide-question" className="block font-semibold text-gray-900">Your question</label>
        <textarea
          id="guide-question"
          className={fieldClass}
          rows={2}
          minLength={3}
          maxLength={500}
          required
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
          onKeyDown={onKey}
        />
        <button type="submit" className={primaryButton} disabled={waiting}>{waiting ? 'Asking…' : 'Ask'}</button>
        <div>
          <p id="guide-examples" className="text-sm font-medium text-gray-700">Or try one of these</p>
          <ul aria-labelledby="guide-examples" className="mt-2 grid gap-2 sm:grid-cols-2">
            {EXAMPLES.map((example) => (
              <li key={example} className="flex">
                <button
                  type="button"
                  className={`${plainButton} w-full justify-start! text-left font-normal!`}
                  disabled={waiting}
                  onClick={() => { setQuestion(example); void send(example); }}
                >
                  {example}
                </button>
              </li>
            ))}
          </ul>
        </div>
      </form>

      <div role="status" className={waiting ? '' : 'sr-only'}>{waiting ? <Notice>{status}</Notice> : status}</div>
      {error && <Notice tone="bad" role="alert">{error}</Notice>}

      {answer && (
        <section aria-labelledby="guide-answer" className="space-y-4">
          <div className="rounded-xl border border-gray-200 bg-white p-4 wrap-break-word sm:p-5">
            <h3 id="guide-answer" ref={heading} tabIndex={-1} className="scroll-mt-4 text-lg font-semibold text-gray-900 outline-none">
              {answer.answered ? 'Answer' : 'The documents don’t answer this'}
            </h3>
            <p className="mt-1 text-sm text-gray-600">You asked: {answer.question}</p>
            {answer.answered ? (
              <p className="mt-3 max-w-prose leading-8 text-gray-900">
                {answer.sentences.map((sentence, index) => (
                  <span key={index}>
                    {unmarked(sentence.text)}
                    {sentence.passages.map((n) => (
                      <button
                        key={n}
                        type="button"
                        aria-label={`Show passage ${n}`}
                        aria-pressed={chosen === n}
                        onClick={() => choose(n)}
                        className={`ml-1 inline-flex min-w-6 items-center justify-center rounded-md border px-1 align-text-top text-xs leading-5 font-semibold focus-visible:outline-3 focus-visible:outline-blue-300 ${
                          chosen === n ? 'border-blue-600 bg-blue-600 text-white' : 'border-blue-300 bg-blue-50 text-blue-800 hover:bg-blue-100'
                        }`}
                      >
                        {n}
                      </button>
                    ))}{' '}
                  </span>
                ))}
              </p>
            ) : (
              <p className="mt-3 max-w-prose rounded-lg border border-blue-200 bg-blue-50 px-4 py-3 text-blue-900">
                {answer.reason || 'Nothing in the documents says it.'}
              </p>
            )}
          </div>

          {answer.passages.length > 0 && (
            <>
              <h3 className="text-lg font-semibold text-gray-900">Passages</h3>
              <ol className="space-y-3">
                {answer.passages.map((p) => (
                  <PassageCard
                    key={`${answer.id}-${p.n}`}
                    passage={p}
                    id={card(p.n)}
                    chosen={chosen === p.n}
                    cardRef={(node) => {
                      if (node) cards.current.set(p.n, node);
                      return () => { cards.current.delete(p.n); };
                    }}
                  />
                ))}
              </ol>
            </>
          )}
          <Trace answer={answer} />
        </section>
      )}
    </div>
  );
}
