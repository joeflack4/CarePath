// Jev's second opinion: in one case, and how well it does. It can hold back a new lab result, and nothing else.
import { fetchTrial } from './api';
import { count, day, milliseconds, money } from './format';
import type { SecondOpinion as Opinion, SecondOpinionTrial } from './types';
import { Badge, DataTable, ErrorNote, Panel } from './ui';
import useLoad from './useLoad';

/** `about` ends the sentence "It sees a chance of 78% that …". `effect` says what the answer changes */
export function SecondOpinion({ opinion, about, effect }: { opinion: Opinion; about: string; effect: string }) {
  const differs = opinion.needs_person !== opinion.rules;
  return (
    <div className="space-y-1 text-sm text-gray-800">
      <p className="flex flex-wrap items-center gap-2">
        <span className="font-semibold text-gray-900">Second opinion</span>
        <Badge tone={opinion.needs_person ? 'warn' : 'plain'}>{opinion.needs_person ? 'A person should look closely' : 'Nothing stands out'}</Badge>
        {differs && <Badge tone="info">The fixed rules disagree</Badge>}
      </p>
      <p>
        Jev, a small decision model, sees a chance of {Math.round(opinion.sure * 100)}% that {about}. {effect}
      </p>
      <p className="break-words text-gray-600">{opinion.model}, {milliseconds(opinion.seconds * 1000)}, cost {money(opinion.cost_usd)}.</p>
    </div>
  );
}

const KINDS = {
  matches: { title: 'Is it the same test?', caption: 'Code matches: mistakes by each way of deciding' },
  app: { title: 'The same, for matches in this app’s cases that pass the fixed rules', caption: 'Matches in the app’s own cases that pass the rules: mistakes by each way of deciding' },
  healthy: { title: 'Ordinary results of healthy children, which should go to the family', caption: 'Ordinary results: mistakes by each way of deciding' },
  feed: { title: 'Ordinary results after this app’s sample histories, which jump about far more than real ones', caption: 'Ordinary results after sample histories: mistakes by each way of deciding' },
  results: { title: 'Should a person see the result first?', caption: 'New lab results: mistakes by each way of deciding' },
};
const WAYS = { rules: 'Fixed rules', jev: 'Jev', 'language model': 'The agents’ language model', 'rules + jev': 'Rules, and Jev may add a person' };

function Live({ live }: Pick<SecondOpinionTrial, 'live'>) {
  const total = live.match.asked + live.result.asked;
  if (total === 0) return <p className="text-sm text-gray-700">Nobody has caused a second opinion yet.</p>;
  return (
    <DataTable caption="Second opinions in the app, by all visitors" columns={['Answers', 'Code matches', 'New results']}>
      {([['Asked', 'asked'], ['Both want a person', 'both'], ['Neither does', 'neither'], ['Only Jev does', 'only_jev'],
        ['Only the rules do', 'only_rules'], ['Jev didn’t answer', 'no_answer']] as const).map(([name, key]) => (
        <tr key={key}>
          <th scope="row" className="py-2 pr-4 text-left align-top font-normal text-gray-700">{name}</th>
          <td className="tabular-nums">{live.match[key]}</td>
          <td className="tabular-nums">{live.result[key]}</td>
        </tr>
      ))}
    </DataTable>
  );
}

export function Trial() {
  const { data, error, reload } = useLoad('second-opinion', fetchTrial);
  if (!data) return error ? <ErrorNote error={error} onRetry={reload} /> : null;
  const { compared, live, on } = data;
  return (
    <Panel heading="h3" id="second-opinion" title="A second opinion">
      <p className="mb-4 max-w-prose text-sm text-gray-700">
        Fixed rules decide when a person must look. Jev, a small decision model, answers the same question beside them. For a new lab
        result that the rules call routine, it can ask for a person. For a code match it’s on trial, and changes nothing.
      </p>
      {compared && (
        <div className="space-y-5">
          {compared.kinds.map(({ kind, needed, fine, ways }) => (
            <div key={kind}>
              <h4 className="mb-1 text-sm font-semibold text-gray-900">{KINDS[kind].title}</h4>
              <DataTable caption={KINDS[kind].caption} columns={['Who decides', ...(needed ? [`Missed, of ${needed}`] : []), `Needless, of ${fine}`]}>
                {ways.map((w) => (
                  <tr key={w.way}>
                    <th scope="row" className="py-2 pr-4 text-left align-top font-normal text-gray-700">{WAYS[w.way]}</th>
                    {needed > 0 && <td className={`tabular-nums ${w.missed ? 'font-semibold text-red-800' : 'text-gray-900'}`}>{w.missed}</td>}
                    <td className="tabular-nums">{w.needless}</td>
                  </tr>
                ))}
              </DataTable>
            </div>
          ))}
          <p className="max-w-prose text-sm text-gray-700">
            Missed: it found nothing wrong with something that needs a person. Needless: it doubted something that is fine. A person
            approves every code match anyway, so there a miss means that they get no warning. These are{' '}
            {count(compared.kinds.reduce((n, k) => n + k.needed + k.fine, 0), 'made-up item')}, judged on {day(compared.run_at)} after
            Jev’s limits were set on others. A model wrote and labelled the first ones, and code made the ordinary results. No clinician
            has checked them.
          </p>
        </div>
      )}
      <h4 className="mt-5 mb-1 text-sm font-semibold text-gray-900">In the app so far</h4>
      <Live live={live} />
      {!on && <p className="mt-2 text-sm text-gray-700">This copy of the app doesn’t ask Jev.</p>}
    </Panel>
  );
}
