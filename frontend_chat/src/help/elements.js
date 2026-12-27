// The help assistant's parts are made by the agent service, as custom elements. The app's server passes their scripts on
// (features/help), so they come from this address and the page's security policy stays as it is.
import { featureUrl } from '../services/api';

export const helpBase = () => featureUrl('/help');

const CHAT_OWNER = 'carepath_help_chat'; // Whose chat the robot holds. Written only where there is a robot

/**
 * The robot keeps its chat in this tab, whoever is signed in. It's thrown away at sign-out and when another account signs in.
 * @param {string} account - Who is signed in now, or "" for nobody
 */
export function forgetOthersChat(account) {
  try {
    if (account && sessionStorage.getItem(CHAT_OWNER) === account) return; // A reload of the same account keeps it
    sessionStorage.removeItem(`multipaas-help:${helpBase()}`); // The name that widget.js keeps it under
    sessionStorage.removeItem(CHAT_OWNER);
  } catch { /* Storage is blocked, so the robot can't keep anything either */ }
}

/** This account gets the robot now */
export function claimChat(account) {
  try {
    sessionStorage.setItem(CHAT_OWNER, account);
  } catch { /* As above */ }
}

/** Add one of the service's scripts to the page, once */
export function loadScript(name) {
  const src = `${helpBase()}/static/${name}`;
  if (document.querySelector(`script[src="${src}"]`)) return;
  const script = document.createElement('script');
  script.type = 'module';
  script.src = src;
  script.onerror = () => script.remove(); // So that a later look tries again
  document.head.append(script);
}
