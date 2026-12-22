// Lets the admin choose whose record the pages show, at the right end of the tab bar. Not rendered for a patient.
// A button that opens a searchable list, so the open list is styled like the rest of the app (a native select can't be).
import { useEffect, useRef, useState } from 'react';
import { goTo, writeAddress } from '../services/navigate';

const EVERYONE = '*';
const caret = 'size-4 shrink-0 text-gray-500';

/** `address` is the current one. `canShowEveryone` adds a choice for all patients together. */
export default function PatientSelect({ patients, address, canShowEveryone }) {
  const known = patients.some((p) => p.mrn === address.mrn);
  const value = address.everyone ? EVERYONE : address.mrn;
  const all = [
    ...(canShowEveryone ? [{ value: EVERYONE, text: 'Everyone', detail: 'All patients together' }] : []),
    ...(known ? [] : [{ value: address.mrn, text: address.mrn }]),
    ...patients.map((p) => ({ value: p.mrn, text: p.name, detail: `${p.age} years old`, age: p.age })),
  ];
  const chosen = all.find((o) => o.value === value) || all[0];
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [active, setActive] = useState(0);
  const box = useRef(null);
  const button = useRef(null);
  const search = useRef(null);
  const words = query.trim().toLowerCase();
  const options = all.filter((o) => `${o.text} ${o.value}`.toLowerCase().includes(words));
  const at = Math.min(active, options.length - 1);

  useEffect(() => {
    if (!open) return undefined;
    search.current.focus();
    const outside = (event) => { if (!box.current.contains(event.target)) setOpen(false); };
    document.addEventListener('pointerdown', outside);
    return () => document.removeEventListener('pointerdown', outside);
  }, [open]);

  useEffect(() => {
    if (open) document.getElementById(`patient-option-${at}`)?.scrollIntoView({ block: 'nearest' });
  }, [open, at]);

  function show() {
    setQuery('');
    setActive(Math.max(0, all.indexOf(chosen)));
    setOpen(true);
  }

  function close(refocus) {
    setOpen(false);
    if (refocus) button.current.focus();
  }

  function choose(option) {
    close(true);
    if (option.value === value) return;
    goTo(writeAddress(
      option.value === EVERYONE
        ? { page: address.page, mrn: address.mrn, everyone: true }
        : { page: address.page, mrn: option.value },
      'admin',
    ));
  }

  function onKeyDown(event) {
    const last = options.length - 1;
    const moves = { ArrowDown: Math.min(at + 1, last), ArrowUp: Math.max(at - 1, 0), Home: 0, End: last };
    if (event.key in moves && !(event.key === 'Home' || event.key === 'End')) {
      event.preventDefault();
      setActive(moves[event.key]);
    } else if (event.key === 'Enter') {
      event.preventDefault();
      if (options[at]) choose(options[at]);
    } else if (event.key === 'Escape') {
      event.preventDefault();
      close(true);
    } else if (event.key === 'Tab') {
      close(false);
    }
  }

  return (
    <div ref={box} className="relative my-1 ml-auto w-56 max-w-full">
      <button
        ref={button}
        type="button"
        aria-label={`Patient: ${chosen.text}`}
        aria-haspopup="listbox"
        aria-expanded={open}
        onClick={() => (open ? close(false) : show())}
        onKeyDown={(event) => {
          if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
            event.preventDefault();
            show();
          }
        }}
        className="flex w-full items-center justify-between gap-3 rounded-lg border border-gray-300 bg-white py-1.5 pr-3.5 pl-3 text-sm text-gray-900 shadow-sm transition-colors hover:bg-gray-50 focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-blue-300"
      >
        <span className="truncate">{chosen.text}{chosen.age ? `, ${chosen.age}` : ''}</span>
        <svg aria-hidden="true" viewBox="0 0 20 20" className={`${caret} transition-transform ${open ? 'rotate-180' : ''}`} fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="m5.500 8 4.500 4.500L14.500 8" />
        </svg>
      </button>
      {open && (
        <div className="absolute right-0 z-10 mt-2 w-72 max-w-[calc(100vw-2rem)] rounded-xl border border-gray-200 bg-white p-1.5 text-left shadow-xl">
          <input
            ref={search}
            type="text"
            role="combobox"
            aria-label="Search patients"
            aria-expanded="true"
            aria-controls="patient-options"
            aria-activedescendant={options[at] ? `patient-option-${at}` : undefined}
            autoComplete="off"
            placeholder="Search patients"
            value={query}
            onChange={(event) => { setQuery(event.target.value); setActive(0); }}
            onKeyDown={onKeyDown}
            className="mb-1.5 w-full rounded-lg border border-gray-300 px-3 py-2 text-sm text-gray-900 placeholder:text-gray-500 focus:border-blue-500 focus:outline-2 focus:outline-blue-300"
          />
          <ul id="patient-options" role="listbox" aria-label="Patient" className="max-h-72 overflow-y-auto">
            {options.map((option, i) => (
              <li
                key={option.value}
                id={`patient-option-${i}`}
                role="option"
                aria-selected={option.value === value}
                onPointerEnter={() => setActive(i)}
                onClick={() => choose(option)}
                className={`flex cursor-pointer items-center justify-between gap-3 rounded-lg px-3 py-2 ${i === at ? 'bg-blue-50' : ''}`}
              >
                <span>
                  <span className="block font-medium text-gray-900">{option.text}</span>
                  {option.detail && <span className="block text-sm text-gray-600">{option.detail}</span>}
                </span>
                {option.value === value && (
                  <svg aria-hidden="true" viewBox="0 0 20 20" className="size-4 shrink-0 text-blue-600" fill="none" stroke="currentColor" strokeWidth="2.500" strokeLinecap="round" strokeLinejoin="round">
                    <path d="m4.500 10.500 3.500 3.500 7.500-8" />
                  </svg>
                )}
              </li>
            ))}
            {options.length === 0 && <li role="presentation" className="px-3 py-2 text-sm text-gray-600">No patient matches.</li>}
          </ul>
        </div>
      )}
    </div>
  );
}
