// The first page: come in as the admin, or as one of the synthetic patients.
import { useEffect, useRef, useState } from 'react';
import { APP_NAME } from '../brand';
import { fetchSignInPatients } from '../services/api';
import PatientMenu from './PatientMenu';
import { linkButton } from './patient/Panel';

export default function SignIn({ note, onSignIn }) {
  const [patients, setPatients] = useState(null);
  const [round, setRound] = useState(0);
  const [entering, setEntering] = useState(null); // Name of whoever is being signed in
  const [problem, setProblem] = useState(null);
  const alive = useRef(false);

  useEffect(() => {
    alive.current = true;
    return () => { alive.current = false; };
  }, []);

  useEffect(() => {
    let active = true;
    fetchSignInPatients()
      .then((found) => active && setPatients(found))
      .catch(() => active && setPatients([]));
    return () => { active = false; };
  }, [round]);

  async function enter(who, name) {
    setEntering(name);
    setProblem(null);
    try {
      await onSignIn(who);
    } catch (error) {
      if (!alive.current) return;
      setProblem(`${error.message.replace(/\.$/, '')}. Please try again.`);
      setEntering(null);
    }
  }

  return (
    <div className="flex min-h-screen flex-col bg-gradient-to-b from-blue-50 to-gray-50">
      <main className="mx-auto flex w-full max-w-2xl flex-1 flex-col items-center px-5 pt-[12vh] pb-24 text-center">
        <img src="/logo.svg" alt="" width="88" height="88" className="rounded-3xl shadow-lg shadow-blue-600/20" />
        <h1 className="mt-7 text-3xl font-bold tracking-tight text-balance text-gray-900 sm:text-4xl">{APP_NAME}</h1>
        <p className="mt-3 max-w-md text-lg text-balance text-gray-600">
          Visits, labs, growth and an AI assistant, all in one health record.
        </p>

        {note && !problem && !entering && (
          <p role="alert" className="mt-8 rounded-lg border border-blue-200 bg-blue-50 px-4 py-3 text-sm text-blue-900">{note}</p>
        )}
        {problem && (
          <p role="alert" className="mt-8 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">{problem}</p>
        )}

        <div className="mt-10 grid w-full max-w-xs items-start gap-4 sm:max-w-none sm:grid-cols-[1fr_auto_1fr] sm:gap-5">
          <button
            type="button"
            disabled={entering !== null}
            onClick={() => enter({ role: 'admin' }, 'the admin')}
            className="flex h-14 w-full items-center justify-center rounded-xl border border-gray-300 bg-white px-5 text-base font-semibold text-gray-900 shadow-sm transition-colors hover:bg-gray-50 focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-blue-300 disabled:cursor-not-allowed disabled:opacity-60"
          >
            Sign in as admin
          </button>
          <span className="text-gray-600 sm:self-center">or</span>
          <PatientMenu
            patients={patients}
            disabled={entering !== null}
            onChoose={(patient) => enter({ role: 'patient', mrn: patient.mrn }, patient.name)}
          />
        </div>
        {patients?.length === 0 && (
          <p role="alert" className="mt-4 text-sm text-red-800">
            The patients could not be loaded.{' '}
            <button type="button" className={linkButton} onClick={() => { setPatients(null); setRound((n) => n + 1); }}>Try again</button>
          </p>
        )}
        <p role="status" className="mt-5 min-h-6 text-sm text-gray-700">{entering && `Signing in as ${entering}…`}</p>

        <p className="mt-8 max-w-md text-sm text-balance text-gray-600">
          This is a demo. Every patient is synthetic and there are no passwords, so anyone can look around as any of them.
          Please don&apos;t enter real health information.
        </p>
      </main>
    </div>
  );
}
