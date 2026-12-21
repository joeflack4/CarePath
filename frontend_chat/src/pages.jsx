// Every page of the app, in tab order. To add one, add an entry: its address is /#<id>.
import Chat from './components/Chat';
import ChatHistory from './components/ChatHistory';

export const PAGES = [
  { id: 'history', label: 'Chat History', render: () => <ChatHistory /> },
  { id: 'chat', label: 'Chat', render: ({ chatState, onChatStateChange }) => (
    <Chat chatState={chatState} onStateChange={onChatStateChange} />
  ) },
];

export const DEFAULT_PAGE = 'chat';
