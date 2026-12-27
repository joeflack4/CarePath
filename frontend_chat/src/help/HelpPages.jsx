// The Help page, the user guide, and the admin's Help desk. Both are drawn by the service's elements (docs/help-assistant.md).
import HelpElement from './HelpElement';

/** `path` is what follows "#help/": an article, and perhaps a heading in it, such as "chat/ask-a-question" */
export function HelpPage({ path }) {
  const [article, anchor] = (path || '').split('/');
  return (
    <div className="space-y-4">
      <h2 className="text-2xl font-bold text-gray-900">Help</h2>
      <HelpElement tag="multipaas-help-pages" script="pages.js" attributes={{ article, anchor }} />
    </div>
  );
}

export function HelpDeskPage() {
  // It has a heading of its own
  return <HelpElement tag="multipaas-help-desk" script="desk.js" attributes={{ staff: 'admin' }} />;
}
