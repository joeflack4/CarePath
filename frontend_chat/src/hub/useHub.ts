import { useEffect, useState } from 'react';
import { featureUrl, request } from '../services/api';

/** Whether there is a data hub: null until the server has answered. Only the admin asks */
export default function useHubAvailable(admin: boolean): boolean | null {
  const [available, setAvailable] = useState<boolean | null>(null);
  useEffect(() => {
    if (!admin) return undefined;
    let active = true;
    (request(featureUrl('/data-hub/status')) as Promise<{ available: boolean }>)
      .then((answer) => active && setAvailable(answer.available))
      .catch(() => active && setAvailable(false));
    return () => { active = false; };
  }, [admin]);
  return admin ? available : false;
}
