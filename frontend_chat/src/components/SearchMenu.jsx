// A button that opens a searchable list, so the open list is styled like the rest of the app (a native select can't be).
import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';

const LIST_HEIGHT = 288; // The list's tallest, where the window has room

/**
 * `options` are {value, text, detail?}. `label` names the menu and its list. `buttonText` replaces the chosen option's
 * text on the button. The list opens below the button, or above it where there is more room.
 */
export default function SearchMenu({
  label, searchLabel, noMatch, options: all, value, onChoose, buttonText, disabled, className = '', panelClassName,
}) {
  const chosen = all.find((o) => o.value === value) || all[0];
  const [isOpen, setOpen] = useState(false);
  const open = isOpen && !disabled;
  const [query, setQuery] = useState('');
  const [active, setActive] = useState(0);
  const id = useId();
  const box = useRef(null);
  const button = useRef(null);
  const panel = useRef(null);
  const search = useRef(null);
  const list = useRef(null);
  const words = query.trim().toLowerCase();
  const options = all.filter((o) => `${o.text} ${o.value}`.toLowerCase().includes(words));
  const at = Math.min(active, options.length - 1);

  // Before it is painted: pick the side with room, and keep the list inside the window
  useLayoutEffect(() => {
    if (!open) return;
    const { top, bottom } = button.current.getBoundingClientRect();
    const below = window.innerHeight - bottom - 16;
    const above = top - 16;
    const up = panel.current.offsetHeight > below && above > below;
    const rest = panel.current.offsetHeight - list.current.offsetHeight; // The search box and the padding
    list.current.style.maxHeight = `${Math.max(96, Math.min(LIST_HEIGHT, (up ? above : below) - rest))}px`;
    panel.current.toggleAttribute('data-up', up);
    // A button near the right edge would push the list off the screen
    const over = panel.current.getBoundingClientRect().right - (document.documentElement.clientWidth - 16);
    if (over > 0) panel.current.style.marginLeft = `${-over}px`;
  }, [open]);

  useEffect(() => {
    if (!open) return undefined;
    search.current.focus();
    const outside = (event) => { if (!box.current.contains(event.target)) setOpen(false); };
    document.addEventListener('pointerdown', outside);
    return () => document.removeEventListener('pointerdown', outside);
  }, [open]);

  useEffect(() => {
    if (open) document.getElementById(`${id}-option-${at}`)?.scrollIntoView({ block: 'nearest' });
  }, [open, at, id]);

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
    if (option.value !== value) onChoose(option.value);
  }

  function onKeyDown(event) {
    const moves = { ArrowDown: Math.min(at + 1, options.length - 1), ArrowUp: Math.max(at - 1, 0) };
    if (event.key in moves) {
      event.preventDefault();
      setActive(moves[event.key]);
    } else if (event.key === 'Enter') {
      event.preventDefault();
      if (options[at]) choose(options[at]);
    } else if (event.key === 'Escape') {
      event.preventDefault();
      close(true);
    } else if (event.key === 'Tab') {
      close(true); // Tab then moves on from the button
    }
  }

  return (
    <div ref={box} className={`relative ${className}`}>
      <button
        ref={button}
        type="button"
        aria-label={`${label}: ${chosen.text}`}
        aria-haspopup="listbox"
        aria-expanded={open}
        disabled={disabled}
        onClick={() => (open ? close(false) : show())}
        onKeyDown={(event) => {
          if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
            event.preventDefault();
            show();
          }
        }}
        className="flex w-full items-center justify-between gap-3 rounded-lg border border-gray-300 bg-white py-1.5 pr-3.5 pl-3 text-sm text-gray-900 shadow-sm transition-colors hover:bg-gray-50 focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-blue-300 disabled:cursor-not-allowed disabled:opacity-50"
      >
        <span className="truncate">{buttonText || chosen.text}</span>
        <svg aria-hidden="true" viewBox="0 0 20 20" className={`size-4 shrink-0 text-gray-500 transition-transform ${open ? 'rotate-180' : ''}`} fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="m5.500 8 4.500 4.500L14.500 8" />
        </svg>
      </button>
      {open && (
        <div ref={panel} className={`absolute top-full z-10 mt-2 max-w-[calc(100vw-2rem)] rounded-xl border border-gray-200 bg-white p-1.5 text-left shadow-xl data-up:top-auto data-up:bottom-full data-up:mt-0 data-up:mb-2 ${panelClassName}`}>
          <input
            ref={search}
            type="text"
            role="combobox"
            aria-label={searchLabel}
            aria-expanded="true"
            aria-controls={`${id}-options`}
            aria-activedescendant={options[at] ? `${id}-option-${at}` : undefined}
            autoComplete="off"
            placeholder={searchLabel}
            value={query}
            onChange={(event) => { setQuery(event.target.value); setActive(0); }}
            onKeyDown={onKeyDown}
            className="mb-1.5 w-full rounded-lg border border-gray-300 px-3 py-2 text-sm text-gray-900 placeholder:text-gray-500 focus:border-blue-500 focus:outline-2 focus:outline-blue-300"
          />
          <ul ref={list} id={`${id}-options`} role="listbox" aria-label={label} className="max-h-72 overflow-y-auto">
            {options.map((option, i) => (
              <li
                key={option.value}
                id={`${id}-option-${i}`}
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
            {options.length === 0 && <li role="presentation" className="px-3 py-2 text-sm text-gray-600">{noMatch}</li>}
          </ul>
        </div>
      )}
    </div>
  );
}
