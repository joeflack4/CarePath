// Every page of the app, in tab order. To add one, add an entry: its address is /#<id>.
// An address can also carry one detail and a result: /#<id>/<param>?growth=<result>.
import ChatPage from './components/ChatPage';
import LabFeed from './components/LabFeed';
import PatientPage from './components/patient/PatientPage';

export const PAGES = [
  { id: 'patient', label: 'Patient', wide: true, render: ({ param, result, onAsk }) => (
    <PatientPage param={param} result={result} onAsk={onAsk} />
  ) },
  { id: 'chat', label: 'Chat', render: ({ chatMrn, ask, onAskDone }) => (
    <ChatPage role="admin" patient={{ mrn: chatMrn }} ask={ask} onAskDone={onAskDone} />
  ) },
  { id: 'feed', label: 'Lab Feed', wide: true, render: () => <LabFeed /> },
];

export const DEFAULT_PAGE = 'patient';
