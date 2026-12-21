// Lets the admin choose whose record the pages show. Not rendered for a patient.
import { goTo, writeAddress } from '../services/navigate';

const EVERYONE = '*';
const MAX_CHIPS = 12;

const chip = 'block rounded-full border px-4 py-1.5 text-sm font-medium focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-blue-300';
const label = (p) => `${p.name}, ${p.age}`;

/** `address` is the current one. `canShowEveryone` adds a choice for all patients together. */
export default function PatientPicker({ patients, address, canShowEveryone }) {
  const known = patients.some((p) => p.mrn === address.mrn);
  const chosen = address.everyone ? EVERYONE : address.mrn;
  const choices = [
    ...(canShowEveryone ? [{ value: EVERYONE, text: 'Everyone' }] : []),
    ...patients.map((p) => ({ value: p.mrn, text: label(p) })),
  ];
  const to = (value) => writeAddress(
    value === EVERYONE ? { page: address.page, mrn: address.mrn, everyone: true } : { page: address.page, mrn: value },
    'admin',
  );
  const chips = choices.length <= MAX_CHIPS;

  return (
    <nav aria-label="Patients">
      <label className={`block text-sm font-medium text-gray-700 ${chips ? 'sm:hidden' : 'sm:max-w-xs'}`}>
        Patient
        <select
          value={chosen}
          onChange={(e) => goTo(to(e.target.value))}
          className="mt-1 block w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-base"
        >
          {!known && <option value={address.mrn}>{address.mrn}</option>}
          {choices.map(({ value, text }) => <option key={value} value={value}>{text}</option>)}
        </select>
      </label>
      {chips && (
        <ul className="hidden flex-wrap gap-2 sm:flex">
          {choices.map(({ value, text }) => (
            <li key={value}>
              <a
                href={`#${to(value)}`}
                aria-current={value === chosen ? 'true' : undefined}
                className={`${chip} ${value === chosen ? 'border-blue-600 bg-blue-600 text-white' : 'border-gray-300 bg-white text-gray-800 hover:bg-gray-50'}`}
              >
                {text}
              </a>
            </li>
          ))}
        </ul>
      )}
    </nav>
  );
}
