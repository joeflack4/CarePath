// Every page of the app, in tab order. To add one, add an entry: its address is /#<id>.
import Chat from './components/Chat';
import ChatHistory from './components/ChatHistory';
import GrowthChart from './components/GrowthChart';
import LabFeed from './components/LabFeed';

export const PAGES = [
  { id: 'history', label: 'Chat History', render: () => <ChatHistory /> },
  { id: 'chat', label: 'Chat', render: ({ chatState, onChatStateChange }) => (
    <Chat chatState={chatState} onStateChange={onChatStateChange} />
  ) },
  { id: 'growth-chart', label: 'Growth Chart', render: () => <GrowthChart /> },
  { id: 'lab-feed', label: 'Lab Feed', render: () => <LabFeed /> },
];

export const DEFAULT_PAGE = 'chat';
