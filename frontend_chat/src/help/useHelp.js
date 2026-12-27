import { useCallback, useEffect, useState } from 'react';
import { featureUrl, request, SAME_ADDRESS } from '../services/api';

/**
 * Whether there is a help assistant: null until the server has said. The service's page parts ask with the session cookie, so
 * there is none where the page and the API have different addresses (AWS).
 */
export function useHelpAvailable() {
  const [available, setAvailable] = useState(SAME_ADDRESS ? null : false);
  useEffect(() => {
    if (!SAME_ADDRESS) return undefined;
    let active = true;
    request(featureUrl('/help/config'))
      .then((config) => active && setAvailable(!!config.enabled))
      .catch(() => active && setAvailable(false));
    return () => { active = false; };
  }, []);
  return available;
}

const read = (key) => {
  try {
    return localStorage.getItem(key) !== 'off';
  } catch {
    return true; // Storage is blocked. The choice then lasts until the page is closed
  }
};

/** Whether this account wants the robot, kept in this browser. On until it's switched off */
export function useRobotSetting(account) {
  const key = `carepath_help_robot:${account}`;
  const [shown, setShown] = useState(() => read(key));
  const change = useCallback((on) => {
    setShown(on);
    try {
      if (on) localStorage.removeItem(key);
      else localStorage.setItem(key, 'off');
    } catch { /* As above */ }
  }, [key]);
  return [shown, change];
}
