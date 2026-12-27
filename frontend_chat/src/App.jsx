// Shows the sign-in page, or the app for whoever is signed in. What they may see is decided by the server.
import { useCallback, useEffect, useRef, useState } from 'react';
import { APP_NAME } from './brand';
import ChatPage from './components/ChatPage';
import PatientSelect from './components/PatientSelect';
import SignIn from './components/SignIn';
import TabNav from './components/TabNav';
import { linkButton, plainButton, primaryButton } from './components/patient/Panel';
import HelpElement from './help/HelpElement';
import Settings from './help/Settings';
import { useHelpAvailable, useRobotSetting } from './help/useHelp';
import useGuidelinesAvailable from './guidelines/useGuidelines';
import useHubAvailable from './hub/useHub';
import useUnread from './inbox/useUnread';
import { PAGES } from './pages';
import { fetchPatients } from './services/api';
import { goTo, readAddress, writeAddress } from './services/navigate';
import useSession, { identity } from './services/useSession';

export default function App() {
  const { me, note, failed, check, enter, leave } = useSession();
  const [entered, setEntered] = useState(false); // By signing in just now, not by loading the page

  if (!me) return <Starting failed={failed} onRetry={check} />;
  if (!me.signed_in) {
    return (
      <SignIn
        note={note}
        onSignIn={async (who) => {
          await enter(who);
          setEntered(true);
        }}
      />
    );
  }
  // The key gives each person a page of their own, so nothing of the last one stays in memory
  return <SignedIn key={identity(me)} me={me} takeFocus={entered} onSignOut={leave} />;
}

function Starting({ failed, onRetry }) {
  return (
    <main className="flex min-h-screen flex-col items-center justify-center gap-5 px-5 text-center">
      <img src="/logo.svg" alt="" width="64" height="64" />
      {failed ? (
        <>
          <p role="alert" className="text-gray-800">The app could not reach its server.</p>
          <button type="button" className={primaryButton} onClick={onRetry}>Try again</button>
        </>
      ) : <p className="sr-only">Loading…</p>}
    </main>
  );
}

/** The current address as typed, made to fit the person: a patient's is always about themselves.
 *  An admin's may name no patient yet, which the caller fills in. */
function useAddress(me) {
  const [wanted, setWanted] = useState(() => readAddress(window.location.hash));
  const [lastMrn, setLastMrn] = useState(wanted.mrn);
  const admin = me.role === 'admin';
  const readRef = useRef(window.location.hash); // The address that `wanted` belongs to

  useEffect(() => {
    const update = () => {
      readRef.current = window.location.hash;
      const next = readAddress(window.location.hash);
      setWanted(next);
      if (next.mrn) setLastMrn(next.mrn);
    };
    window.addEventListener('hashchange', update);
    return () => window.removeEventListener('hashchange', update);
  }, []);

  const address = admin
    ? { ...wanted, mrn: wanted.mrn || lastMrn }
    : { ...wanted, page: PAGES.find((p) => p.id === wanted.page)?.adminOnly ? 'home' : wanted.page, mrn: me.patient.mrn, everyone: false, outside: false };
  return [address, wanted, readRef];
}

/** The admin's list. It's loaded again for an unknown patient, who may be new. */
function usePatients(admin, mrn) {
  const [state, setState] = useState({ patients: [], failed: false, round: 0 });
  const known = mrn ? state.patients.some((p) => p.mrn === mrn) : state.patients.length > 0;
  useEffect(() => {
    if (!admin || known) return undefined;
    let active = true;
    fetchPatients()
      .then((patients) => active && setState((old) => ({ ...old, patients, failed: false })))
      .catch(() => active && setState((old) => ({ ...old, failed: true })));
    return () => { active = false; };
  }, [admin, known, mrn, state.round]);
  return { ...state, retry: () => setState((old) => ({ ...old, failed: false, round: old.round + 1 })) };
}

function SignedIn({ me, takeFocus, onSignOut }) {
  const admin = me.role === 'admin';
  const [wantedAddress, wanted, readRef] = useAddress(me);
  const help = useHelpAvailable();
  const [robot, setRobot] = useRobotSetting(identity(me));
  const [hidNow, setHidNow] = useState(false); // With the robot's own button, just now
  const hub = useHubAvailable(admin);
  const guidelines = useGuidelinesAvailable(admin);
  // Where there is no help assistant, data hub or guideline search, their pages lead home
  const wantedPage = PAGES.find((p) => p.id === wantedAddress.page);
  const typed = (help === false && wantedPage?.needsHelp) || (hub === false && wantedPage?.needsHub)
    || (guidelines === false && wantedPage?.needsGuidelines) ? { ...wantedAddress, page: 'home' } : wantedAddress;
  // Whether a page is there, which for some is only known once the server has answered
  const there = (p) => (help || !p.needsHelp) && (hub || !p.needsHub) && (guidelines || !p.needsGuidelines);
  const { patients, failed, retry } = usePatients(admin, typed.mrn);
  // With no patient in the address, the admin starts on the first one in the list
  const address = { ...typed, mrn: typed.mrn || patients[0]?.mrn || null };
  const text = address.mrn || !admin ? writeAddress(address, me.role) : null;
  const [everyone, setEveryone] = useState(address.everyone); // The admin's last choice on the Labs page
  const [ask, setAsk] = useState(null);
  const [chatOpened, setChatOpened] = useState(false);
  const [problem, setProblem] = useState(null);
  const [leaving, setLeaving] = useState(false);
  const main = useRef(null);

  if (address.page === 'labs' && address.everyone !== everyone) setEveryone(address.everyone);
  if (address.page === 'chat' && !chatOpened) setChatOpened(true);

  useEffect(() => {
    // Doesn't add a step for the back button, or tell the listener in useAddress
    // An address changes a moment before the listener hears of it. Back pressed just as the patient list arrives
    // must not be undone by writing the old address over the new one
    if (window.location.hash !== readRef.current) return;
    if (text !== null && window.location.hash !== `#${text}`) {
      window.history.replaceState(null, '', `#${text}`);
      readRef.current = window.location.hash;
    }
  }, [text, wanted, readRef]);

  useEffect(() => {
    if (takeFocus) main.current.focus();
  }, [takeFocus]);

  const patient = admin ? patients.find((p) => p.mrn === address.mrn) || null : me.patient;
  const page = PAGES.find((p) => p.id === address.page);
  const { unread, refresh } = useUnread(!admin, page.id);
  const tabs = (admin ? PAGES : PAGES.filter((p) => !p.adminOnly))
    .filter(there)
    .map((p) => (p.id === 'inbox' && unread > 0 ? { ...p, count: unread, countWords: `${unread} unread` } : p));

  function openTab(id) {
    goTo(writeAddress({ page: id, mrn: address.mrn, everyone: id === 'labs' && everyone }, me.role));
  }

  // "Ask about this": open the chat with the patient and a question filled in
  function handleAsk(question) {
    setAsk({ mrn: address.mrn, question });
    openTab('chat');
    window.scrollTo(0, 0);
  }
  const handleAskDone = useCallback(() => setAsk(null), []);

  async function signOut() {
    setLeaving(true);
    setProblem(null);
    try {
      await onSignOut();
      window.history.replaceState(null, '', window.location.pathname);
    } catch (error) {
      setProblem(`You are still signed in: ${error.message}.`);
      setLeaving(false);
    }
  }

  return (
    <div className="flex min-h-screen flex-col bg-gray-50">
      <header className="bg-white shadow-sm">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-x-6 gap-y-3 px-4 py-4 sm:px-6">
          <div className="flex items-center gap-3">
            <img src="/logo.svg" alt="" width="40" height="40" />
            <div>
              <h1 className="text-lg leading-tight font-bold text-gray-900 sm:text-xl">{APP_NAME}</h1>
              <p className="text-sm text-gray-600">Demo with synthetic data. Not for clinical use.</p>
            </div>
          </div>
          <div className="flex w-full items-center justify-between gap-4 sm:w-auto">
            <p className="text-sm text-gray-700">
              Signed in as <strong className="font-semibold text-gray-900">{admin ? 'admin' : me.patient.name}</strong>
            </p>
            <div className="relative flex shrink-0 gap-2">{/* The settings panel hangs from the right of both */}
              {help && <Settings robot={robot} onRobot={(on) => { setRobot(on); setHidNow(false); }} />}
              <button type="button" className={plainButton} onClick={signOut} disabled={leaving}>Sign out</button>
            </div>
          </div>
        </div>
      </header>

      <main ref={main} tabIndex={-1} className="mx-auto w-full max-w-6xl flex-1 px-4 py-6 outline-none sm:px-6">
        {problem && <p role="alert" className="mb-4 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">{problem}</p>}
        {help && hidNow && (
          <p role="status" className="mb-4 flex flex-wrap items-center justify-between gap-x-4 rounded-lg border border-blue-200 bg-blue-50 px-4 py-3 text-sm text-blue-900">
            The help assistant is off. Turn it on again under Settings, at the top.
            <button type="button" className={linkButton} onClick={() => setHidNow(false)}>OK</button>
          </p>
        )}
        <TabNav tabs={tabs} activeTab={page.id} onTabChange={openTab}>
          {admin && patients.length > 0 && !page.noPatient && (
            <PatientSelect patients={patients} address={address} canShowEveryone={page.id === 'labs'} />
          )}
        </TabNav>

        <div className="mt-6 space-y-5">
          {admin && failed && (
            <p role="alert" className="text-sm text-red-800">
              The patient list could not be loaded. <button type="button" className={linkButton} onClick={retry}>Try again</button>
            </p>
          )}
          {(address.mrn || page.noPatient) && there(page) && page.render?.({ ...address, admin, patient: patient || { mrn: address.mrn }, onAsk: handleAsk, unread, onRead: refresh })}
          {/* Hidden, not removed, so an answer under way survives a look at another tab */}
          {chatOpened && (
            <div hidden={page.id !== 'chat'}>
              <ChatPage role={me.role} patient={patient} patients={patients} ask={ask} onAskDone={handleAskDone} />
            </div>
          )}
        </div>
      </main>

      {/* With the robot there, room below so that it never stays on top of the last thing on a page */}
      <footer className={`px-4 pt-6 text-center text-sm text-gray-600 ${help && robot ? 'pb-24' : 'pb-6'}`}>
        {APP_NAME} &middot; Demo &copy; {new Date().getFullYear()} &middot; All patients are synthetic
      </footer>
      {help && robot && (
        <HelpElement tag="multipaas-help" script="widget.js" account={identity(me)} onHide={() => { setRobot(false); setHidNow(true); }} />
      )}
    </div>
  );
}
