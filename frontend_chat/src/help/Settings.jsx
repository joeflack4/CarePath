// The "Settings" button beside "Sign out", and the small panel it opens.
import { useEffect, useRef, useState } from 'react';
import { plainButton } from '../components/patient/Panel';

export default function Settings({ robot, onRobot }) {
  const [open, setOpen] = useState(false);
  const box = useRef(null);
  const button = useRef(null);

  useEffect(() => {
    if (!open) return undefined;
    const leave = (event) => {
      if (event.type === 'keydown') {
        if (event.key !== 'Escape') return;
        button.current.focus();
      } else if (box.current.contains(event.target)) return;
      setOpen(false);
    };
    document.addEventListener('keydown', leave);
    document.addEventListener('pointerdown', leave);
    return () => {
      document.removeEventListener('keydown', leave);
      document.removeEventListener('pointerdown', leave);
    };
  }, [open]);

  return (
    <div ref={box}>
      <button ref={button} type="button" className={plainButton} aria-expanded={open} aria-controls="settings" onClick={() => setOpen(!open)}>
        Settings
      </button>
      {open && (
        <div id="settings" role="group" aria-label="Settings" className="absolute right-0 z-20 mt-2 w-72 max-w-[calc(100vw-2rem)] rounded-xl border border-gray-200 bg-white p-4 text-left shadow-lg">
          <label className="flex cursor-pointer items-start justify-between gap-3">
            <span>
              <span className="block text-sm font-semibold text-gray-900">Help assistant</span>
              <span className="block text-sm text-gray-600">Show the robot at the bottom right</span>
            </span>
            <input type="checkbox" role="switch" aria-label="Help assistant: show the robot at the bottom right"
              checked={robot} onChange={(e) => onRobot(e.target.checked)} className="peer sr-only" />
            <span aria-hidden="true" className="relative mt-0.5 h-6 w-11 shrink-0 rounded-full bg-gray-400 transition-colors after:absolute after:top-0.5 after:left-0.5 after:h-5 after:w-5 after:rounded-full after:bg-white after:transition-transform peer-checked:bg-blue-600 peer-checked:after:translate-x-5 peer-focus-visible:outline-3 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-blue-300" />
          </label>
          <p className="mt-3 text-xs text-gray-500">Saved in this browser, for this account. The Help page is there either way.</p>
        </div>
      )}
    </div>
  );
}
