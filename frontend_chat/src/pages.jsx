// Every page of the app, in tab order. To add one, add an entry: its address is /#<id>.
// An address can also carry one detail and a result: /#<id>/<param>?growth=<result>.
import Chat from './components/Chat';
import ChatHistory from './components/ChatHistory';
import LabFeed from './components/LabFeed';
import PatientPage from './components/patient/PatientPage';

export const PAGES = [
  { id: 'patient', label: 'Patient', wide: true, render: ({ param, result, onAsk }) => (
    <PatientPage param={param} result={result} onAsk={onAsk} />
  ) },
  { id: 'chat', label: 'Chat', render: ({ chatState, onChatStateChange }) => (
    <Chat chatState={chatState} onStateChange={onChatStateChange} />
  ) },
  { id: 'history', label: 'Chat History', render: () => <ChatHistory /> },
  { id: 'feed', label: 'Lab Feed', wide: true, render: () => <LabFeed /> },
];

export const DEFAULT_PAGE = 'patient';
