// The quiet line under an answer: pass the question on to the clinic's staff.
import { useEffect, useRef } from 'react';
import { plainButton } from '../components/patient/Panel';

interface Props {
  offer: string; // The button's words, from the server
  state: 'sending' | 'done' | 'failed' | null;
  onPass: () => void;
}

export default function PassOn({ offer, state, onPass }: Props) {
  const done = useRef<HTMLParagraphElement>(null);
  const before = useRef(state);

  // The button goes away, so take the keyboard to what replaced it
  useEffect(() => {
    if (before.current !== 'done' && state === 'done') done.current?.focus();
    before.current = state;
  }, [state]);

  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-2 text-sm text-gray-700">
      {state !== 'done' && (
        <button type="button" className={plainButton} disabled={state === 'sending'} onClick={onPass}>{offer}</button>
      )}
      <p ref={done} tabIndex={-1} role="status" className="outline-none">
        {state === 'done' && 'Passed on. The clinic’s staff will see it in their queue.'}
        {state === 'failed' && 'That didn’t go through. Please try again.'}
      </p>
    </div>
  );
}
