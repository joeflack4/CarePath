// The calls to /inbox. Every one goes through request(), which adds the session.
import type { InboxMessage, Route } from '../agents/types';
import { featureUrl, request } from '../services/api';

/** A patient gets their own. The admin says whose */
export const fetchInbox = async (patient?: string) =>
  (await request(featureUrl('/inbox', { patient }))) as { items: InboxMessage[]; unread: number };

export const markRead = async (id: string) => {
  await request(featureUrl(`/inbox/${encodeURIComponent(id)}/read`), { method: 'POST' });
};

export const routeQuestion = async (text: string) =>
  (await request(featureUrl('/inbox/route'), { method: 'POST', json: { text } })) as Route;

export const passOn = async (to: 'clinic' | 'person', test: string | null) => {
  await request(featureUrl('/inbox/requests'), { method: 'POST', json: { to, test } });
};
