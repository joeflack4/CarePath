// The admin's calls to /limits. Every one goes through request(), which adds the session.
import { featureUrl, request } from '../services/api';

export interface StoppedAccount {
  id: string;
  visitor: string; // A short code for the address it asks from. The address itself is never sent
  account: { role: 'patient' | 'admin'; mrn: string | null; name: string | null };
  reason: string;
  since: string;
  state: 'blocked' | 'paused';
  offense: number;
  blocked_until: string | null;
  blocked_for: number | null; // Seconds left when the list was sent. Null while paused
}

export const fetchStopped = async () =>
  ((await request(featureUrl('/limits/accounts'))) as { items: StoppedAccount[] }).items;

export const unblock = async (id: string) => {
  await request(featureUrl(`/limits/accounts/${encodeURIComponent(id)}/unblock`), { method: 'POST' });
};
