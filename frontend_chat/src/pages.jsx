// Every page of the app, in tab order. To add one, add an entry here and its id in services/navigate.js.
// Each gets `patient` ({mrn, name, age}: the signed-in patient, or the one the admin chose) and the address's options.
// `adminOnly` hides a page from patients. `noPatient` is for a page that isn't about one patient.
// `needsHelp` is for a page of the help assistant, which is there only where the assistant is.
// `needsHub` is for the data hub's page, which is there only where there is a hub, and `needsGuidelines` the same for the
// guideline search.
import AgentsPage from './agents/AgentsPage';
import LabFeed from './components/LabFeed';
import { HelpDeskPage, HelpPage } from './help/HelpPages';
import GuidelinesPage from './guidelines/GuidelinesPage';
import HubPage from './hub/HubPage';
import InboxPage from './inbox/InboxPage';
import LimitsPage from './limits/LimitsPage';
import ChartsPage from './components/ChartsPage';
import PatientPage from './components/patient/PatientPage';

export const PAGES = [
  { id: 'home', label: 'Home', render: ({ patient, onAsk }) => (
    <PatientPage key={patient.mrn} mrn={patient.mrn} onAsk={onAsk} />
  ) },
  // The chat keeps its place while other tabs are open, so App.jsx renders it
  { id: 'chat', label: 'Chat' },
  { id: 'labs', label: 'Labs', render: ({ patient, everyone }) => (
    <div className="space-y-6">
      <h2 className="text-2xl font-bold text-gray-900">Labs</h2>
      <LabFeed
        key={everyone ? 'everyone' : patient.mrn}
        mrn={everyone ? null : patient.mrn}
        firstName={firstName(patient)}
      />
    </div>
  ) },
  { id: 'charts', label: 'Charts', render: ({ admin, patient, outside, growth, onAsk }) => (
    <ChartsPage admin={admin} patient={patient} firstName={firstName(patient)} outside={outside} result={growth} onAsk={onAsk} />
  ) },
  { id: 'inbox', label: 'Inbox', render: ({ admin, patient, unread, onRead }) => (
    <InboxPage key={patient.mrn} admin={admin} mrn={patient.mrn} name={patient.name} unread={unread} onRead={onRead} />
  ) },
  { id: 'agents', label: 'Agents', adminOnly: true, noPatient: true, render: ({ sub }) => <AgentsPage path={sub} /> },
  { id: 'hub', label: 'Data hub', adminOnly: true, noPatient: true, needsHub: true, render: ({ sub }) => <HubPage path={sub} /> },
  { id: 'guidelines', label: 'Guidelines', adminOnly: true, noPatient: true, needsGuidelines: true, render: ({ sub }) => <GuidelinesPage path={sub} /> },
  { id: 'limits', label: 'Limits', adminOnly: true, noPatient: true, render: () => <LimitsPage /> },
  { id: 'help', label: 'Help', needsHelp: true, noPatient: true, render: ({ sub }) => <HelpPage path={sub} /> },
  { id: 'helpdesk', label: 'Help desk', needsHelp: true, adminOnly: true, noPatient: true, render: () => <HelpDeskPage /> },
];

const firstName = (patient) => patient.name?.split(' ')[0] || 'this patient';
