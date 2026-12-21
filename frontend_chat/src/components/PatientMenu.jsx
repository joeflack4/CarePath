// A button that opens a list of patients in place. Choosing one acts at once; moving through the list doesn't.
import { useEffect, useRef, useState } from 'react';

const initials = (name) => name.split(' ').map((word) => word[0]).slice(0, 2).join('');

export default function PatientMenu({ patients, disabled, onChoose }) {
  const [open, setOpen] = useState(false);
  const box = useRef(null);
  const button = useRef(null);
  const list = useRef(null);
  const items = useRef([]);
  const start = useRef(0); // Which patient gets the focus when the list opens

  useEffect(() => {
    if (!open) return undefined;
    items.current.at(start.current)?.focus();
    list.current.scrollIntoView({ block: 'nearest' }); // It may open below the edge of a phone screen
    const outside = (event) => { if (!box.current.contains(event.target)) setOpen(false); };
    document.addEventListener('pointerdown', outside);
    return () => document.removeEventListener('pointerdown', outside);
  }, [open]);

  function openAt(index) {
    start.current = index;
    setOpen(true);
  }

  function onButtonKey(event) {
    if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
    event.preventDefault();
    openAt(event.key === 'ArrowDown' ? 0 : -1);
  }

  function onListKey(event) {
    const at = items.current.indexOf(document.activeElement);
    const count = patients.length;
    let next = { ArrowDown: (at + 1) % count, ArrowUp: (at - 1 + count) % count, Home: 0, End: count - 1 }[event.key];
    if (event.key === 'Escape') {
      setOpen(false);
      button.current.focus();
    } else if (event.key === 'Tab') {
      setOpen(false);
    } else if (/^\p{L}$/u.test(event.key) && !event.metaKey && !event.ctrlKey && !event.altKey) {
      const order = [...patients.keys()].map((i) => (at + 1 + i) % count);
      next = order.find((i) => patients[i].name.toLowerCase().startsWith(event.key.toLowerCase()));
    }
    if (next === undefined) return;
    event.preventDefault();
    items.current[next].focus();
  }

  return (
    <div ref={box} className="relative w-full">
      <button
        ref={button}
        type="button"
        id="patient-menu-button"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? 'patient-menu' : undefined}
        disabled={disabled || !patients?.length}
        onClick={() => (open ? setOpen(false) : openAt(0))}
        onKeyDown={onButtonKey}
        className="flex h-14 w-full items-center justify-center gap-2 rounded-xl bg-blue-600 px-5 text-base font-semibold text-white shadow-sm transition-colors hover:bg-blue-700 focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-blue-300 disabled:cursor-not-allowed disabled:opacity-60"
      >
        Sign in as a patient
        <svg aria-hidden="true" viewBox="0 0 20 20" className={`size-5 transition-transform ${open ? 'rotate-180' : ''}`} fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="m5.500 8 4.500 4.500L14.500 8" />
        </svg>
      </button>
      {open && (
        <ul
          ref={list}
          id="patient-menu"
          role="menu"
          aria-labelledby="patient-menu-button"
          onKeyDown={onListKey}
          className="absolute inset-x-0 top-full z-10 mt-2 max-h-96 scroll-my-4 overflow-y-auto rounded-xl border border-gray-200 bg-white p-1.5 text-left shadow-xl"
        >
          {patients.map((patient, i) => (
            <li key={patient.mrn} role="none">
              <button
                ref={(element) => { items.current[i] = element; }}
                type="button"
                role="menuitem"
                tabIndex={-1}
                onClick={() => {
                  setOpen(false);
                  onChoose(patient);
                }}
                className="flex w-full items-center gap-3 rounded-lg px-3 py-2 hover:bg-gray-50 focus:bg-blue-50 focus:outline-none focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-blue-400"
              >
                <span aria-hidden="true" className="flex size-9 shrink-0 items-center justify-center rounded-full bg-blue-100 text-sm font-semibold text-blue-800">
                  {initials(patient.name)}
                </span>
                <span className="text-left">
                  <span className="block font-medium text-gray-900">{patient.name}</span>
                  <span className="block text-sm text-gray-600">{patient.age} years old</span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
