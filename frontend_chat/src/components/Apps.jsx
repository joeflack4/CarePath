// Apps page: CarePath as the health record system that other apps are opened from
import { useEffect, useState } from 'react';
import { appUrl, fetchAppsStatus } from '../services/api';

const REFRESH_MS = 5000;
const CARD = 'bg-white border border-gray-200 rounded-lg p-6 flex flex-col gap-4';
const BUTTON = 'bg-blue-600 hover:bg-blue-700 text-white px-6 py-2 rounded-lg font-medium transition-colors text-center focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600';

function age(birthDate) {
  return Math.floor((Date.now() - new Date(birthDate)) / (365.2425 * 24 * 3600 * 1000));
}

// A SMART EHR launch: open the app's launch address with this record system's FHIR server and a launch value.
// The app then asks that server to sign it in, and gets the patient from it.
function launchUrl(iss, patientId) {
  return `${appUrl('/growth-chart/launch')}?${new URLSearchParams({ iss, launch: patientId })}`;
}

export default function Apps() {
  const [status, setStatus] = useState(null);
  const [selectedId, setSelectedId] = useState(null);

  useEffect(() => {
    let active = true;
    const load = () => fetchAppsStatus()
      .catch(() => ({ available: false }))
      .then((result) => { if (active) setStatus(result); });
    load();
    const timer = setInterval(load, REFRESH_MS);
    return () => { active = false; clearInterval(timer); };
  }, []);

  if (!status) return <p className="text-gray-600">Loading apps...</p>;

  if (!status.available) {
    return (
      <div role="status" className="bg-yellow-50 border border-yellow-200 text-yellow-900 px-4 py-3 rounded-lg">
        The apps aren&apos;t running right now. They restart by themselves, and this page keeps checking.
        The rest of CarePath still works.
      </div>
    );
  }

  const { growthChart, labFeed } = status;
  const patient = growthChart.patients.find(({ id }) => id === selectedId) || growthChart.patients[0];

  return (
    <div className="space-y-6">
      <p className="text-sm text-gray-600">
        Separate apps that open from CarePath, each with its own look. All patients are synthetic.
      </p>
      <div className="grid gap-6 md:grid-cols-2">
        <section aria-labelledby="growth-chart" className={CARD}>
          <div>
            <h2 id="growth-chart" className="text-lg font-semibold">Growth chart</h2>
            <p className="mt-1 text-sm text-gray-600">
              A child&apos;s height, weight and BMI on the CDC growth curves, with a summary for parents.
            </p>
          </div>
          <fieldset className="space-y-2">
            <legend className="text-sm font-medium text-gray-700 mb-1">Patient</legend>
            {growthChart.patients.map(({ id, name, gender, birthDate }) => (
              <label key={id} className="flex items-center gap-3 px-4 py-2 border border-gray-300 rounded-lg cursor-pointer has-checked:border-blue-500 has-checked:bg-blue-50">
                <input type="radio" name="patient" value={id} checked={id === patient.id} onChange={() => setSelectedId(id)} />
                <span>
                  <span className="block font-medium">{name}</span>
                  <span className="block text-sm text-gray-500">{gender}, {age(birthDate)} years</span>
                </span>
              </label>
            ))}
          </fieldset>
          <a href={launchUrl(growthChart.iss, patient.id)} className={`${BUTTON} mt-auto`}>
            Launch for {patient.name}
          </a>
          <p className="text-xs text-gray-500">
            Signs in with SMART on FHIR.{' '}
            <a href={appUrl('/growth-chart/')} className="text-blue-600 underline">Open without a patient</a>{' '}
            to try the public SMART sandbox or see sign-in errors.
          </p>
        </section>

        <section aria-labelledby="lab-feed" className={CARD}>
          <div>
            <h2 id="lab-feed" className="text-lg font-semibold">Lab feed</h2>
            <p className="mt-1 text-sm text-gray-600">
              Lab results arriving as HL7 v2 messages: the health of the feed, and each patient&apos;s trends.
            </p>
          </div>
          <dl className="grid grid-cols-3 gap-2 text-center">
            {[['Processed', labFeed.processed], ['Rejected', labFeed.rejected], ['Duplicate', labFeed.duplicate]].map(([label, count]) => (
              <div key={label} className="flex flex-col-reverse bg-gray-50 rounded-lg py-3">
                <dt className="text-xs text-gray-500">{label}</dt>
                <dd className="text-xl font-semibold">{count}</dd>
              </div>
            ))}
          </dl>
          <a href={appUrl('/lab-feed/')} className={`${BUTTON} mt-auto`}>Open lab feed</a>
          <p className="text-xs text-gray-500">The feed covers all patients, so there is nobody to pick.</p>
        </section>
      </div>
    </div>
  );
}
