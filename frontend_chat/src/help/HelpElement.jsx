// One of the service's elements. It's made and given its attributes here, because React would set properties instead.
import { useEffect, useRef } from 'react';
import { claimChat, helpBase, loadScript } from './elements';

/** `account`: for the robot, which keeps a chat */
export default function HelpElement({ tag, script, attributes, account, onHide }) {
  const holder = useRef(null);
  const element = useRef(null);
  const hide = useRef(onHide);

  useEffect(() => {
    hide.current = onHide;
  }, [onHide]);

  useEffect(() => {
    if (account) claimChat(account);
    const made = document.createElement(tag);
    made.setAttribute('base', helpBase());
    made.setAttribute('theme', 'light'); // The app has no dark colors
    made.setAttribute('accent', '#2563eb');
    made.addEventListener('help-hide', () => hide.current?.());
    element.current = made;
    holder.current.append(made);
    loadScript(script);
    return () => made.remove();
  }, [tag, script, account]);

  // After the effect above, which makes the element
  useEffect(() => {
    for (const [name, value] of Object.entries(attributes || {})) {
      if (value) element.current.setAttribute(name, value);
      else element.current.removeAttribute(name);
    }
  });

  return <div ref={holder} />;
}
