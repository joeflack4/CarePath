// The Charts page: the growth chart, and the ways into it that show how a SMART app gets access.
import { featureUrl, SAME_ADDRESS } from '../services/api';
import { OUTSIDE } from '../services/navigate';
import GrowthPanel from './patient/GrowthPanel';
import { linkButton } from './patient/Panel';

export default function ChartsPage({ patient, firstName, outside, result, onAsk }) {
  const mrn = outside ? OUTSIDE : patient.mrn;
  return (
    <div className="space-y-6">
      <header>
        <h2 className="text-2xl font-bold text-gray-900">Charts</h2>
        {outside && (
          <p className="mt-1 max-w-prose text-gray-700">
            A synthetic patient from the public SMART sandbox. This app shows the chart but keeps nothing.{' '}
            <a className={linkButton} href="#charts">Back to {firstName}&apos;s chart</a>
          </p>
        )}
      </header>
      <GrowthPanel
        key={mrn}
        mrn={mrn}
        firstName={firstName}
        adult={patient.age >= 20}
        result={result}
        onAsk={onAsk}
        heading="h3"
        large
      />
      {SAME_ADDRESS && (
        <p className="text-sm text-gray-600">
          The growth chart is a SMART on FHIR app.{' '}
          {!outside && (
            <><a className={linkButton} href={featureUrl('/fhir/auth/open', { patient: patient.mrn })}>See its access page</a> or{' '}</>
          )}
          <a className={linkButton} href={featureUrl('/growth-chart/launch')}>
            {outside ? 'Open another outside record' : 'use an outside record'}
          </a>{' '}
          from the public SMART sandbox (launch.smarthealthit.org).
        </p>
      )}
    </div>
  );
}
