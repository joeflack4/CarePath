import { Badge } from '../agents/ui';
import type { Status } from './types';
import { STATUS } from './words';

/** A record's status, in words with a mark, so that colour is never the only sign */
export function StatusBadge({ status }: { status: Status }) {
  const { label, mark, tone } = STATUS[status] ?? { label: status, mark: '', tone: 'plain' as const };
  return <Badge tone={tone}><span aria-hidden="true">{mark} </span>{label}</Badge>;
}
