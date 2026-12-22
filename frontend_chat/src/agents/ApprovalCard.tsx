// The one exact change a waiting case asks a person to allow.
import { useEffect, useRef } from 'react';
import { plainButton, primaryButton } from '../components/patient/Panel';
import { Arguments, EvidenceList } from './CaseView';
import { toolName } from './format';
import { SecondOpinion } from './SecondOpinion';
import type { PendingAction } from './types';

export default function ApprovalCard({ action, onDecide }: { action: PendingAction; onDecide: (approve: boolean) => void }) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    heading.current?.focus();
  }, [action.id]);

  return (
    <section aria-labelledby="approval-title" className="min-w-0 space-y-4 rounded-xl border-2 border-amber-500 bg-white p-5">
      <div>
        <h4 ref={heading} tabIndex={-1} id="approval-title" className="text-lg font-semibold text-gray-900 outline-none">Your approval is needed</h4>
        <p className="mt-1 text-gray-800">{toolName(action.tool)}</p>
      </div>
      <div>
        <h5 className="mb-1 text-sm font-semibold text-gray-900">The exact change</h5>
        <Arguments args={action.args} />
      </div>
      {action.evidence.length > 0 && (
        <div>
          <h5 className="mb-2 text-sm font-semibold text-gray-900">What the server checked</h5>
          <EvidenceList evidence={action.evidence} />
        </div>
      )}
      {action.second_opinion && <SecondOpinion opinion={action.second_opinion} about="these aren’t the same test" effect="It’s on trial here, so this changes nothing." />}
      <div>
        <h5 className="mb-1 text-sm font-semibold text-gray-900">If you approve</h5>
        <p className="text-sm text-gray-800">{action.risk}</p>
      </div>
      <div className="flex flex-wrap gap-3">
        <button type="button" className={primaryButton} onClick={() => onDecide(true)}>Approve</button>
        <button type="button" className={plainButton} onClick={() => onDecide(false)}>Refuse</button>
      </div>
    </section>
  );
}
